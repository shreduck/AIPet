"""Retain pet artwork in paint order, sending only changed items to Tk."""
import tkinter as tk


class PetCanvas(tk.Canvas):
    _frame = None

    def begin_frame(self):
        self._frame = []
        self._offset = (0, 0)

    def offset(self, x, y):
        self._offset = x, y

    def _create(self, itemType, args, kw):
        # Pet drawing uses flat coordinates and never consumes IDs during drawing.
        if self._frame is None:
            return super()._create(itemType, args, kw)
        self._frame.append((itemType, args, kw, self._offset))

    def present(self, gutter, scale):
        frame, self._frame = self._frame, None
        retained = self.__dict__.setdefault("_retained", [])
        for i, (kind, args, options, (dx, dy)) in enumerate(frame):
            dx += gutter
            coords = tuple((value + (dy if j % 2 else dx)) * scale for j, value in enumerate(args))
            if kind not in ("image", "text") and abs(scale - 1) >= 0.01:
                options["width"] = max(1.0, options.get("width", 1) * scale)
            if i < len(retained):
                item, old_kind, old_coords, old = retained[i]
                if kind == old_kind and old.keys() == options.keys():
                    if coords != old_coords:
                        self.coords(item, *coords)
                    if options != old:
                        self.itemconfigure(item, **options)
                    retained[i] = item, kind, coords, options
                    continue
                # A different primitive or missing option requires fresh Tk defaults.
                # Drop the suffix so newly created items keep their original z-order.
                self.delete(*(row[0] for row in retained[i:]))
                del retained[i:]
            item = super()._create(kind, coords, options)
            retained.append((item, kind, coords, options))
        if len(retained) > len(frame):
            self.delete(*(row[0] for row in retained[len(frame):]))
            del retained[len(frame):]
