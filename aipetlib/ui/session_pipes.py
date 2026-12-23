"""Directional pipes beneath the visible session bots, in the same window."""
import tkinter as tk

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


class SessionPipes:
    def __init__(self, app):
        self.app = app
        self.canvas = tk.Canvas(app.root, width=1, height=1, highlightthickness=0, bd=0,
                                bg=pet_style.TRANSPARENT)
        self.layout = None

    def update(self, items):
        group = items[0].get("members") if len(items) == 1 else None
        edges = connections(group or items)
        if not edges:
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
        height = px(10 + 5 * len(lanes))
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
                for member, (offset, _) in zip(group[1:] + group[:1], pet_style.HEAD_LAYOUTS[len(group)]):
                    centers[member["key"]] = center + px(offset)
            else:
                centers[item["key"]] = center
        layout = (height, centers, edges)
        if layout == self.layout:
            return
        self.layout = layout
        canvas.delete("all")
        for index, (parent, children) in enumerate(lanes.items()):
            x = centers[parent] - px(3)
            y = px(10 + index * 5)
            ends = [centers[child] + px(3) for child in children]
            for width, color in ((4, "#15354a"), (2, "#66d9e8")):
                style = dict(fill=color, width=max(1, px(width)), capstyle="round")
                canvas.create_line(x, 0, x, y, **style)
                canvas.create_line(min(x, *ends), y, max(x, *ends), y, **style)
                for end in ends:
                    canvas.create_line(end, y, end, px(3), **style)
            for end in ends:
                canvas.create_polygon(end, 0, end - px(4), px(5), end + px(4), px(5),
                                      fill="#66d9e8", outline="#15354a")
