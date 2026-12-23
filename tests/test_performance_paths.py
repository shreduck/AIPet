import unittest
from unittest.mock import MagicMock, mock_open, patch
from types import SimpleNamespace

import support
import aipet
import aipet_usage
from aipetlib import sessions
from aipetlib.addin_messages import MessageStore
from aipetlib.agents import codex, tracker, tools
from aipetlib.ui.pet_canvas import PetCanvas


class PerformancePaths(unittest.TestCase):
    def test_record_replacement_invalidates_and_pending_prompts_are_never_reused(self):
        st = SimpleNamespace(st_dev=1, st_ino=1, st_size=100, st_mtime_ns=1)
        with patch.object(sessions, "_SESSION_CACHE", {}), patch.object(sessions.os, "stat", return_value=st), \
                patch("builtins.open", mock_open(read_data='{"state":"done"}')) as source:
            sessions._session_record("sample")
            sessions._session_record("sample")
            self.assertEqual(source.call_count, 1)
            st.st_ino += 1
            with patch("builtins.open", mock_open(read_data='{"state":"needs_input"}')) as prompt:
                self.assertEqual(sessions._session_record("sample")["state"], "needs_input")
                sessions._session_record("sample")
                self.assertEqual(prompt.call_count, 2)

    def test_usage_cache_rechecks_reset_time(self):
        st = SimpleNamespace(st_dev=1, st_ino=1, st_size=100, st_mtime_ns=1)
        self.addCleanup(aipet_usage._read_usage.cache_clear)
        payload = '{"updated":10,"rows":[{"resets_at":15}]}'
        with patch.object(aipet_usage.os, "stat", return_value=st), \
                patch("builtins.open", mock_open(read_data=payload)) as source, \
                patch.object(aipet_usage.time, "time", side_effect=[11, 16]):
            self.assertTrue(aipet_usage.load("test.json"))
            self.assertFalse(aipet_usage.load("test.json"))
            self.assertEqual(source.call_count, 1)

    def test_retained_canvas_updates_only_changed_properties(self):
        canvas = object.__new__(PetCanvas)
        canvas.coords, canvas.itemconfigure, canvas.delete = MagicMock(), MagicMock(), MagicMock()
        def draw(x, color):
            canvas.begin_frame()
            canvas.offset(3, -1)
            canvas.create_rectangle(x, 2, 4, 5, width=2, fill=color)
            canvas.present(1, 2)
        with patch("tkinter.Canvas._create", return_value=7) as create:
            draw(1, "red")
            draw(1, "red")
            create.assert_called_once_with("rectangle", (10, 2, 16, 8), {"width": 4, "fill": "red"})
            canvas.coords.assert_not_called()
            canvas.itemconfigure.assert_not_called()
            draw(2, "blue")
            canvas.coords.assert_called_once_with(7, 12, 2, 16, 8)
            canvas.itemconfigure.assert_called_once_with(7, width=4, fill="blue")
            canvas.begin_frame()
            canvas.present(0, 1)
            canvas.delete.assert_called_once_with(7)

    def test_unchanged_tool_output_reused_but_expiry_still_applies(self):
        call = dict(name="read", id="a", started_t=1, finished_t=2, output="contents")
        agent = dict(id="", name="main", state="done", path="", tool_calls=[call])
        first = tools.tool_nodes([agent], 3, 10)
        previous = dict(agents=[agent] + first)
        next_nodes = tools.tool_nodes([agent], 4, 10, previous=previous)
        self.assertIs(next_nodes[0]["lines"], first[0]["lines"])
        self.assertEqual(tools.tool_nodes([agent], 12, 10, previous=previous), [])
        changed = dict(agent, tool_calls=[dict(call, output="new")])
        self.assertIn("new", tools.tool_nodes([changed], 4, 10, previous=previous)[0]["lines"][0][2])

    def test_hidden_window_keeps_timer_but_skips_paint(self):
        app = MagicMock()
        app.root.winfo_ismapped.return_value = False
        aipet.PetApp.animate(app)
        app._draw_frame.assert_not_called()
        app.root.after.assert_called_once_with(50, app.animate)

    def test_unchanged_pump_skips_copy_and_acknowledgement_invalidates(self):
        store = MessageStore()
        store.apply(dict(kind="message", level="info", agent="claude"), "test")
        revision, rows = store.snapshot_since(None)
        self.assertEqual(store.snapshot_since(revision), (revision, None))
        store.acknowledge([rows[0]["messages"][0]["id"]])
        _, updated = store.snapshot_since(revision)
        self.assertFalse(updated[0]["messages"][0]["unread"])
        self.assertTrue(rows[0]["messages"][0]["unread"])

    def test_one_archive_scan_per_pass(self):
        archives = {}
        with patch.object(codex, "_children", return_value={"root": [("child", "path", {})]}) as scan:
            self.assertEqual(len(codex.codex_subagent_files("home/2026/01/01/a", "root", archives)), 1)
            self.assertFalse(codex.codex_subagent_files("home/2026/01/02/b", "other", archives))
            self.assertEqual(scan.call_count, 1)
            codex.codex_subagent_files("home/2026/01/01/a", "root", {})
            self.assertEqual(scan.call_count, 2)

    def test_only_visible_graphs_bootstrap_and_format_tools(self):
        items = [dict(key=k, source="CC", session_id=k) for k in ("other", "view")]
        with patch.object(tracker, "_ACTIVE", [True]), patch.object(tracker, "_VISIBLE", {"view"}), \
                patch.object(tracker, "_NETWORKS", {}), patch.object(tracker.context, "publish"), \
                patch.object(tracker, "read_network", return_value={"agents": []}) as read:
            tracker.NetworkTracker(lambda: items).poll()
            self.assertEqual([(c.args[0]["key"], c.kwargs["bootstrap"], c.kwargs["include_tools"])
                              for c in read.call_args_list], [("view", True, True), ("other", False, False)])
            self.assertIs(read.call_args_list[0].kwargs["archives"], read.call_args_list[1].kwargs["archives"])
