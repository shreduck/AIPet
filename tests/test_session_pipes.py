import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from aipetlib.ui import session_pipes as pipes


def bot(key, parent=None):
    return dict(key=key, session_id=key, parent_session_id=parent, agent="claude")


class PipeTests(unittest.TestCase):
    def test_interleaved_families_and_nested_sessions(self):
        items = [bot("a", "parent"), bot("other"), bot("grandchild", "a"),
                 bot("b", "parent"), bot("y", "x"), bot("parent"), bot("x")]
        ordered = pipes.family_order(items)
        self.assertEqual([it["key"] for it in ordered],
                         ["other", "grandchild", "a", "b", "parent", "y", "x"])
        self.assertEqual(pipes.family_order(ordered), ordered)

    def test_compact_focus_outside_linked_pair(self):
        child, parent, focus = pipes.compact_heads([bot("other"), bot("child", "parent"), bot("parent")])
        # Draw order is the two side bots followed by the focused bot.
        self.assertLess(focus[0], min(parent[0], child[0]))

    def test_path_follows_both_elbows_in_either_direction(self):
        for start, end in [(10, 90), (90, 10)]:
            self.assertEqual(pipes.pipe_point(start, end, 10, 0.05), (start, 5))
            self.assertEqual(pipes.pipe_point(start, end, 10, 0.5), (50, 10))
            self.assertEqual(pipes.pipe_point(start, end, 10, 0.95), (end, 5))

    def test_new_report_reverses_pulse_without_rebuilding_the_pipe(self):
        app = MagicMock()
        app.pets = {}
        for key, x in [("child", 0), ("parent", 240)]:
            canvas = MagicMock()
            canvas.winfo_rootx.return_value = x
            app.pets[key] = SimpleNamespace(canvas=canvas, gutter=0)
        with patch.object(pipes.tk, "Canvas"), patch.object(pipes.time, "monotonic", return_value=100):
            view = pipes.SessionPipes(app)
            view.canvas.winfo_rootx.return_value = 0
            child = dict(bot("child", "parent"), parent_report_at=1)
            items = [child, bot("parent")]
            view.update(items)
            self.assertFalse(view.returning)
            _, start, end, depth = view.routes[0]
            child["parent_report_at"] = 2
            view.update(items)
            self.assertEqual(view.returning, {"child": 100})
            with patch.object(pipes, "pipe_point", wraps=pipes.pipe_point) as point:
                view.animate(0)
                point.assert_called_once_with(end, start, depth, 0)
            view.update([child])
            self.assertFalse(view.routes)
            self.assertFalse(view.returning)
