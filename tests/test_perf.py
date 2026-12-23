"""UI-thread timings to ~/.aipet/perf.log while debugging: slow callbacks and stalls, nothing when off."""
import os
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import support
from aipetlib.runtime import perf


class PerfLogTests(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.TemporaryDirectory()
        self.addCleanup(self.home.cleanup)
        self.flag = os.path.join(self.home.name, "debug-events")
        p = support.paths(HOME_DIR=self.home.name, DEBUG_FLAG=self.flag)
        p.start()
        self.addCleanup(p.stop)
        flag = patch.object(perf, "_ENABLED", False)
        flag.start()
        self.addCleanup(flag.stop)
        perf._SAMPLES.clear()
        self.addCleanup(perf._SAMPLES.clear)
        self.log = os.path.join(self.home.name, "perf.log")

    def lines(self):
        try:
            with open(self.log, encoding="utf-8") as f:
                return f.read().splitlines()
        except OSError:
            return []

    def debugging(self, on):
        perf._ENABLED = on

    def test_hook_debug_alone_does_not_collect_timings(self):
        open(self.flag, "w").close()
        root = MagicMock()
        with patch.object(perf.time, "perf_counter", side_effect=AssertionError):
            perf.watch(root)
            with perf.timed("pet: frame"):
                pass
        root.after.assert_not_called()
        self.assertFalse(perf._SAMPLES)
        self.assertFalse(self.lines())

    def test_fast_samples_in_summary(self):
        self.debugging(True)
        with perf.timed("pet: draw", slow_ms=float("inf")):
            pass
        perf.flush()
        self.assertIn("summary pet: draw n=1 p50=", self.lines()[0])
        self.assertFalse(perf._SAMPLES)

    def test_windows_startup_follows_the_launch_flag(self):
        import sys
        import aipet_app
        with patch.object(sys, "frozen", True, create=True):
            self.assertEqual(aipet_app.launch_command(), f'"{sys.executable}"')
            self.debugging(True)
            self.assertEqual(aipet_app.launch_command(), f'"{sys.executable}" --debug-perf')

    def test_slow_blocks_are_logged_only_while_debugging(self):
        clock = iter([1.0, 1.050, 2.0, 2.005])
        with patch.object(perf.time, "perf_counter", side_effect=lambda: next(clock)):
            with perf.timed("agent window: graph"):  # 50 ms, switch off
                pass
            self.debugging(True)
            with perf.timed("agent window: graph"):  # 50 ms, switch on
                pass
            with perf.timed("pet: frame"):  # 5 ms: not slow
                pass
        self.assertEqual(len(self.lines()), 1)
        self.assertTrue(self.lines()[0].endswith("50.0 ms  agent window: graph"))

    def test_as_a_decorator(self):
        self.debugging(True)

        @perf.timed("pet: poll", slow_ms=0)
        def poll():
            return "polled"
        self.assertEqual(poll(), "polled")
        self.assertIn("pet: poll", self.lines()[0])

    def test_heartbeat_notes_stalls(self):
        self.debugging(True)
        root, beats = MagicMock(), []
        root.after.side_effect = lambda ms, fn: beats.append(fn)
        clock = iter([0.0, 0.1, 0.35])  # started; first beat on time; the second 150 ms late
        with patch.object(perf.time, "perf_counter", side_effect=lambda: next(clock)):
            perf.watch(root)
            beats[-1]()
            beats[-1]()
        self.assertEqual(len(self.lines()), 1)
        self.assertIn("ui stall", self.lines()[0])
        self.assertIn("150.0 ms", self.lines()[0])

    def test_a_big_log_starts_again(self):
        self.debugging(True)
        with open(self.log, "w") as f:
            f.write("x" * (perf.MAX_BYTES + 1))
        perf.note("pet: frame", 40)
        self.assertTrue(os.path.exists(self.log + ".old"))
        self.assertEqual(len(self.lines()), 1)


if __name__ == "__main__":
    unittest.main()
