"""Directional pipes beneath the visible session bots, in the same window."""
import tkinter as tk
import time

from . import pet_style


def connections(items):
    """Keep distinct providers and hosts separate even when IDs coincide."""
    def identity(item, field):
        return (item.get("agent"), item.get("env"), item.get("distro"),
                item.get("ssh_connection"), item.get(field))

    keys = {identity(i, "session_id"): i["key"] for i in items if i.get("session_id")}
    edges = []
    for item in items:
        parent = keys.get(identity(item, "parent_session_id"))
        if parent and parent != item["key"]:
            edges.append((parent, item["key"]))
    return edges


def family_order(items):
    """Keep each subtree together at its parent's slot, preserving sibling order."""
    edges = connections(items)
    if not edges:
        return items
    children = {}
    nested = set()
    for parent, child in edges:
        children.setdefault(parent, []).append(child)
        nested.add(child)
    by_key = {item["key"]: item for item in items}
    ordered = []
    seen = set()

    def visit(key):
        if key in seen:
            return
        seen.add(key)
        for child in children.get(key, ()):
            visit(child)
        ordered.append(by_key[key])

    for key in by_key:
        if key not in nested:
            visit(key)
    for key in by_key:  # malformed cyclic metadata must never hide a bot
        visit(key)
    return ordered


def compact_heads(members):
    """Reassign positions without changing the focused bot or click targets."""
    heads = pet_style.HEAD_LAYOUTS[len(members)]
    draw_order = members[1:] + members[:1]
    spatial = [member for _, member in sorted(zip(heads, draw_order))]
    ordered = family_order(spatial)
    positions = {item["key"]: head for item, head in zip(ordered, sorted(heads))}
    return [positions[item["key"]] for item in draw_order]


def pipe_point(start, end, depth, progress):
    """Travel down the source stem, across the shared pipe and up the destination."""
    span = abs(end - start)
    distance = progress * (2 * depth + span)
    if distance < depth:
        return start, distance
    if distance < depth + span:
        return start + (distance - depth) * (1 if end > start else -1), depth
    return end, 2 * depth + span - distance


class SessionPipes:
    def __init__(self, app):
        self.app = app
        self.canvas = tk.Canvas(app.root, width=1, height=1, highlightthickness=0, bd=0,
                                bg=pet_style.TRANSPARENT)
        self.layout = None
        self.routes = []
        self.reports = {}
        self.returning = {}

    def animate(self, t):
        if not self.routes:
            return
        canvas = self.canvas
        canvas.delete("pulse")
        px = pet_style.px
        now = time.monotonic()
        for index, (child, start, end, depth) in enumerate(self.routes):
            duration = 0.7 + abs(end - start) / max(1, px(140))
            if child in self.returning:
                progress = (now - self.returning[child]) / duration
                if progress >= 1:
                    del self.returning[child]
                    continue
                start, end = end, start
                color = "#ffca62"
            else:
                progress = ((t + index * 0.8) % (duration + 1.4)) / duration
                if progress >= 1:
                    continue
                color = "#9cffff"
            x, y = pipe_point(start, end, depth, progress)
            radius = min(max(2, px(3.5)), y)
            if radius < 1:
                continue
            canvas.create_oval(x - radius, y - radius, x + radius, y + radius,
                               fill=color, outline="#15354a", width=max(1, px(1)), tags="pulse")
            glint = radius * 0.55
            canvas.create_oval(x - glint, y - glint, x + glint / 2, y + glint / 2,
                               fill="white", outline="", tags="pulse")

    def update(self, items):
        group = items[0].get("members") if len(items) == 1 else None
        edges = connections(group or items)
        # A fresh Claude side-session note is an actual child-to-parent reply.
        # First sight of a session establishes the baseline for historical notes.
        reports = {item["key"]: item.get("parent_report_at", 0) for item in group or items}
        for _, child in edges:
            if child in self.reports and reports[child] > self.reports[child]:
                self.returning[child] = time.monotonic()
        self.reports = reports
        visible = {child for _, child in edges}
        self.returning = {key: at for key, at in self.returning.items() if key in visible}
        if not edges:
            self.routes.clear()
            if self.layout is not None:
                self.canvas.pack_forget()
                self.layout = None
                self.app.placement.reposition()
            return

        # A parent shares a horizontal pipe across its children. Separate
        # generations and unrelated families get independent lanes.
        lanes = {}
        for parent, child in edges:
            lanes.setdefault(parent, []).append(child)
        px = pet_style.px
        height = px(10 + 8 * len(lanes))
        canvas = self.canvas
        if self.layout is None or height != self.layout[0]:
            canvas.configure(height=height)
            canvas.pack(side="bottom", fill="x")
            self.app.placement.reposition()

        centers = {}
        for item in items:
            pet = self.app.pets[item["key"]]
            center = pet.canvas.winfo_rootx() - canvas.winfo_rootx() + px(
                getattr(pet, "gutter", 0) + pet_style.PET_W / 2)
            if group:
                for member, (offset, _) in zip(group[1:] + group[:1], item["heads"]):
                    centers[member["key"]] = center + px(offset)
            else:
                centers[item["key"]] = center
        layout = (height, centers, edges)
        if layout == self.layout:
            return
        self.layout = layout
        self.routes.clear()
        canvas.delete("all")
        for index, (parent, children) in enumerate(lanes.items()):
            x = centers[parent] - px(3)
            y = px(10 + index * 8)
            ends = [centers[child] + px(3) for child in children]
            self.routes.extend((child, x, end, y) for child, end in zip(children, ends))
            for width, color in ((4, "#15354a"), (2, "#66d9e8")):
                style = dict(fill=color, width=max(1, px(width)), capstyle="round")
                canvas.create_line(x, 0, x, y, **style)
                canvas.create_line(min(x, *ends), y, max(x, *ends), y, **style)
                for end in ends:
                    canvas.create_line(end, y, end, px(3), **style)
            for end in ends:
                canvas.create_polygon(end, 0, end - px(4), px(5), end + px(4), px(5),
                                      fill="#66d9e8", outline="#15354a")
