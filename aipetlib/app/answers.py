"""Answering the AI from the pet: handing your click to the waiting hook, letting go of a prompt, timed auto
approve, whitelisting a prompt, clearing a stale one, and whether the pet answers Claude Code / Codex at all."""
import json
import os
import re
import time
import tkinter as tk

from .. import permissions as permission_rules
from ..prompt_navigation import PromptNavigation
from ..text import session_name
from ..runtime import diagnostics
from ..runtime import paths
from ..runtime import settings as runtime_settings
from ..ui import theme


class Answers:
    """Writes the answers the hooks wait for (<pet dir>/answers/<session>.json) and the flags they read
    (no-claude-answers, codex-answers). Owns presentation-only selection of queued prompts.

    Needs from the app: root, cfg, _last_items, focus_key(), sync_bubbles(), and its menu's claude_answer_var /
    codex_answer_var.
    """

    def __init__(self, app):
        self.app = app
        self.navigation = PromptNavigation()
        self._timed_dialogs = {}
        self.rules_changed = None
        self.ssh_rules_editor = None

    def read_again(self):
        """The hook (or the session file) is about to change: have the background reader look now."""
        reader = getattr(self.app, "reader", None)
        if reader:
            reader.wake()

    def open_ssh_approval_options(self, item):
        if not permission_rules.ssh_permission_prompt(item):
            return
        if not permission_rules.supports_session_approvals(item):
            self.app.show_ssh_settings(connection=item["ssh_connection"])
        elif self.ssh_rules_editor:
            self.ssh_rules_editor(item)

    def send(self, key, behavior, answers=None, permissions=None, auto_approved=False):
        """Hand the user's click to the waiting PermissionRequest hook. Returns True if it was written.
        answers: for a question, {question text: label, or [labels] for multi-select}.
        permissions: Claude Code's own suggestions to apply with the allow (its "don't ask again" choices)."""
        app = self.app
        item = next((i for i in app._last_items if i["key"] == key), None)
        req = (item or {}).get("request") or {}
        if not self.enabled(item) or not permission_rules.hook_waiting(item) or behavior not in ("allow", "deny", "release"):
            return False
        data = {"behavior": behavior, **({"answers": answers} if answers else {}),
                **({"auto_approved": True} if auto_approved else {}),
                **({"permissions": permissions} if permissions else {})}
        if item.get("ssh_connection"):
            return not auto_approved and app.ssh_connections.answer(item, data)
        name = permission_rules.answer_name(item)
        try:
            os.makedirs(permission_rules.answers_dir(), exist_ok=True)
            path = os.path.join(permission_rules.answers_dir(), name + ".json")
            with open(path + ".tmp", "w", encoding="utf-8") as f:
                json.dump(dict(data, t=time.time()), f)
            os.replace(path + ".tmp", path)
            self.read_again()
            return True
        except OSError:
            return False

    def go_to_prompt(self, key):
        """Go to window for a session that is asking: Codex shows its own prompt only once AIPet's hook lets go of
        it, so let go first (its own prompt has choices the pet doesn't, like always allowing a tool). Claude Code
        shows its prompt alongside anyway, so the pet's buttons stay."""
        app = self.app
        item = next((i for i in app._last_items if i["key"] == key), None)
        if item and item.get("agent") == "codex" and item.get("state") == "needs_input":
            self.send(key, "release")
        app.focus_key(key)
        return self.step_prompt(key)

    def step_prompt(self, key, step=1):
        """Browse waiting prompts without answering or opening their session."""
        app = self.app
        item = next((i for i in app._last_items if i["key"] == key), None)
        if not item or not self.navigation.advance(item, step):
            return False
        # Update presentation immediately without starting a second poll loop.
        app._last_items = self.navigation.project(app._last_items)
        by_key = {i["key"]: i for i in app._last_items}
        if hasattr(app, "_agent_items"):
            app._agent_items = [by_key.get(i["key"], i) for i in app._agent_items]
        app.sync_bubbles(app._last_items)
        return True

    def timed_minutes(self):
        app = self.app
        try:
            return max(permission_rules.TIMED_MIN, min(permission_rules.TIMED_MAX, int(app.cfg.get("timed_approve_minutes", permission_rules.TIMED_DEFAULT))))
        except (TypeError, ValueError):
            return permission_rules.TIMED_DEFAULT

    def set_timed_minutes(self, minutes):
        app = self.app
        app.cfg["timed_approve_minutes"] = max(permission_rules.TIMED_MIN, min(permission_rules.TIMED_MAX, int(round(float(minutes)))))
        runtime_settings.save_setting("timed_approve_minutes", app.cfg["timed_approve_minutes"])

    def start_timed(self, item, minutes=None, parent=None, on_result=None):
        """Auto approve every permission prompt from this session for N minutes, after a safety confirmation.
        With on_result, return the window immediately and callback(True/False) after the choice.
        UI callers use that path; the synchronous form is retained for noninteractive callers."""
        app = self.app
        if not item or not item.get("session_id") or not permission_rules.supports_session_approvals(item):
            if on_result is not None:
                on_result(False)
            return False
        session_id = permission_rules.timed_grant_key(item)
        if on_result is not None:
            existing = self._timed_dialogs.get(session_id)
            try:
                if existing is not None and existing.winfo_exists():
                    existing.lift()
                    return existing
            except tk.TclError:
                pass
        minutes = minutes or self.timed_minutes()
        title = session_name(item)
        project = item.get("raw_title") or item.get("title")
        context = " · ".join(x for x in (project, item.get("where")) if x and x != title)
        name = f"{title} · {context}" if context else title
        from ..ui.approval_rules import RuleLists
        session_key = permission_rules.session_approval_key(item)
        key = session_key or permission_rules.auto_approve_key_for(item)
        scope = "this SSH session" if session_key else f"this install ({key})"
        shared = " and used only by this session" if session_key else " and shared with its other sessions"
        old_rules = permission_rules.approval_rules_for(item)
        controls = {}

        def build_lists(body):
            controls['editor'] = RuleLists(body, old_rules, compact=True)
            controls['error'] = tk.Label(body, fg=theme.themed_color('#b91c1c'), wraplength=640, height=3, justify='left',
                                         font=(theme.UI_FONT, 9))
            controls['error'].pack(fill='x', pady=(6, 0))
            controls['editor'].on_change = lambda: controls['error'].configure(text='')
            theme.theme_widget(controls['editor'].frame)

        def save_lists(_mode):
            try:
                edited = dict(old_rules, **controls['editor'].read())
                if edited != old_rules:
                    if not permission_rules.save_auto_approve(key, edited):
                        raise ValueError(permission_rules.approval_save_error() or "Couldn't save approval rules")
                    if self.rules_changed:
                        self.rules_changed()
                return True
            except (ValueError, OSError) as exc:
                controls['error'].configure(text=str(exc))
                controls['editor'].focus_error()
                return False

        completed = {'value': False}
        def resolve(mode):
            completed['value'] = True
            self._timed_dialogs.pop(session_id, None)
            accepted = bool(mode) and permission_rules.set_timed_grant(session_id, minutes, name,
                respect_blacklist=mode in ('blacklist', 'reject_blacklist'), reject_blacklist=mode == 'reject_blacklist')
            if accepted:
                self.read_again()
                if mode == 'blacklist':
                    self.dismiss_timed_prompts(session_id)
            if on_result is not None:
                on_result(accepted)
            return accepted

        result = theme.themed_dialog(
            parent if parent is not None else app.root, "AIPet", kind="warning", session_title=title,
            heading=f"Auto approve for {minutes} min?" + (f"  ·  {context}" if context else ""),
            text=(f"Choose a mode for the next {minutes} minutes. Approve all ignores both lists.\n"
                  "Pause on blacklist waits for you; Reject all in blacklist denies matching requests. "
                  "Both use the precedence switch below, even if normal auto approval is off or Allow all.\n"
                  f"Edit the complete lists for {scope}. Changes are saved when you choose a mode"
                  f"{shared}. The default blacklist .* matches everything.\n"
                  "The selected mode also applies to the prompt on screen. AI questions still wait; stop the timer in Live Management. "
                  "Quitting AIPet stops the grant."),
            buttons=(("Cancel", False, "secondary"), ("Pause on blacklist", "blacklist", "warning"),
                     ("Reject all in blacklist", "reject_blacklist", "danger"),
                     ("Approve all", True, "primary")),
            cancel=False, enter_confirms=False, content_builder=build_lists, validate=save_lists,
            **({'on_result': resolve} if on_result is not None else {}))
        if on_result is not None:
            if not completed['value']:
                self._timed_dialogs[session_id] = result
                if hasattr(result, 'bind'):
                    def forget(event):
                        if event.widget is result and self._timed_dialogs.get(session_id) is result:
                            self._timed_dialogs.pop(session_id, None)
                    result.bind('<Destroy>', forget, add='+')
            return result
        return resolve(result)

    def dismiss_timed_prompts(self, session_id):
        """Dismiss this session's visible cards; the hook still applies the timed pause policy."""
        details = getattr(self.app, 'details', {})
        for item in getattr(self.app, '_last_items', []):
            if permission_rules.timed_grant_key(item) == str(session_id):
                card = details.get(item.get('key'))
                if card is not None:
                    card.close()

    def stop_timed(self, session_id):
        permission_rules.stop_timed_grant(session_id)

    def clear_prompt(self, key, req_id):
        """Drop one permission prompt from a session that still shows it although nobody is asking anymore (its
        subagent died on an API error, say). A hook still waiting for it notices and lets go."""
        app = self.app
        item = next((i for i in app._last_items if i["key"] == key), None)
        path = (item or {}).get("path")
        if not path or not req_id:
            return False
        try:
            with open(path, encoding="utf-8") as f:
                rec = json.load(f)
            reqs = [r for r in (rec.get("requests") or ([rec["request"]] if rec.get("request") else []))
                    if isinstance(r, dict) and r.get("id") != req_id]
            now = time.time()
            rec.update(requests=reqs, request=reqs[0] if reqs else {}, updated=now)
            if not reqs and rec.get("state") == "needs_input":
                rec.update(state="working", message="", wait_agent="", changed=now)
            elif reqs:
                rec["message"] = f"Claude needs your permission to use {reqs[0].get('tool') or 'a tool'}"
            tmp = path + ".pet.tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(rec, f)
            os.replace(tmp, path)
            self.read_again()
            return True
        except (OSError, ValueError) as e:
            diagnostics.log_error(f"clear prompt: {e!r}")
            return False

    def whitelist(self, item):
        """Add the prompt on this session's card to its hook config's auto-approve whitelist, as an exact match:
        the whole command (or path, URL...), or the tool itself when it has no such argument (MCP tools). Returns a
        line for the card, or None if nothing was saved."""
        if not permission_rules.supports_session_approvals(item or {}):
            return None
        req = (item or {}).get("request") or {}
        tool = req.get("tool") or ""
        if not tool:
            return None
        subject = req.get("subject") if req.get("primary") else ""
        pattern = re.escape(subject) if subject else re.escape(tool)
        session_key = permission_rules.session_approval_key(item)
        key = session_key or permission_rules.auto_approve_key_for(item)
        rules = permission_rules.approval_rules_for(item)
        white = [x for x in rules.get("whitelist") or [] if str(x).strip()]
        if pattern not in white:
            white.append(pattern)
        black = rules.get("blacklist")
        if black == permission_rules.DEFAULT_BLACKLIST and len(white) == 1:
            # the default "ask for everything" would keep the whitelist from ever applying; with a fresh list of exact
            # matches only, nothing broader gets through
            black = []
        rules = dict(rules, enabled=True, whitelist=white, blacklist=black)
        if session_key:
            rules["allow_all"] = False
        if not permission_rules.save_auto_approve(key, rules):
            return None
        if self.rules_changed:
            self.rules_changed()
        blocked = permission_rules.lists_block(rules, [subject or tool, tool, f'{tool}({subject})'])
        what = "this exact command" if subject else f"every {tool} request"
        label = "this SSH session" if session_key else key
        return (f"Allowed, and {what} is now on the auto-approve whitelist ({label})."
                + (" Your blacklist still asks for it, though." if blocked else ""))

    def enabled(self, item):
        app = self.app
        agent = "codex" if (item or {}).get("agent") == "codex" else "claude"
        return bool(app.cfg.get(agent + "_answers", True))

    def set_claude_answers(self, on):
        """Choose whether Claude hooks wait for an answer from the pet."""
        app = self.app
        app.cfg["claude_answers"] = bool(on)
        runtime_settings.save_setting("claude_answers", app.cfg["claude_answers"])
        app.claude_answer_var.set(app.cfg["claude_answers"])
        self.write_claude_flag()
        app.sync_bubbles(app._last_items)

    def write_claude_flag(self):
        # An opt-out preserves Claude answering for existing installations.
        app = self.app
        flag = os.path.join(paths.HOME_DIR, "no-claude-answers")
        try:
            if not app.cfg.get("claude_answers", True):
                os.makedirs(paths.HOME_DIR, exist_ok=True)
                open(flag, "w").close()
            elif os.path.exists(flag):
                os.remove(flag)
        except OSError:
            pass

    def set_codex_answers(self, on):
        """Codex asks its hooks before showing its own prompt: with this on, the pet waits for your click first (up to
        the answer timeout), so Codex's prompt only appears if you don't answer on the pet."""
        app = self.app
        app.cfg["codex_answers"] = bool(on)
        runtime_settings.save_setting("codex_answers", app.cfg["codex_answers"])
        if app.codex_answer_var.get() != app.cfg["codex_answers"]:
            app.codex_answer_var.set(app.cfg["codex_answers"])
        self.write_codex_flag()
        app.sync_bubbles(app._last_items)

    def write_codex_flag(self):
        app = self.app
        flag = os.path.join(paths.HOME_DIR, "codex-answers")  # read by the hooks, including WSL ones (shared folder)
        try:
            if app.cfg.get("codex_answers"):
                os.makedirs(paths.HOME_DIR, exist_ok=True)
                open(flag, "w").close()
            elif os.path.exists(flag):
                os.remove(flag)
        except OSError:
            pass
