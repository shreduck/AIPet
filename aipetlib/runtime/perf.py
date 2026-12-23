"""Process-local --debug-perf timings. Only fixed labels and numeric metrics go to perf.log."""
import contextlib
import os
import sys
import threading
import time
from collections import deque

from . import paths

SLOW_MS = 30  # a callback this slow is logged (a frame is 50 ms; dragging needs the thread free)
STALL_MS = 80  # the heartbeat this late is logged as a stall
BEAT_MS = 100
MAX_BYTES = 1_000_000  # then perf.log becomes perf.log.old and starts again
FLAG = "--debug-perf"
_ENABLED = FLAG in sys.argv[1:]
_LOCK = threading.Lock()
_SAMPLES = {}


def enabled():
    return _ENABLED


def _record(name, ms):
    with _LOCK:
        if name not in _SAMPLES:
            _SAMPLES[name] = deque(maxlen=4096)
        _SAMPLES[name].append(ms)


def flush():
    if not enabled():
        return
    with _LOCK:
        samples = list(_SAMPLES.items())
        _SAMPLES.clear()
    for name, values in samples:
        ordered = sorted(values)
        n = len(ordered)
        stats = " ".join(f"p{p}={ordered[(p*n-1)//100]:.2f}" for p in (50, 95, 99))
        note(f"summary {name} n={n} {stats} max={ordered[-1]:.2f}", sum(ordered) / n)


def note(name, ms):
    """Log one slow callback or stall (only while debugging)."""
    if not enabled():
        return
    with _LOCK:
        _write(name, ms)


def _write(name, ms):
    path = os.path.join(paths.HOME_DIR, "perf.log")
    try:
        if os.path.exists(path) and os.path.getsize(path) > MAX_BYTES:
            os.replace(path, path + ".old")
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%H:%M:%S')}.{int(time.time() * 1000) % 1000:03d} {ms:7.1f} ms  {name}\n")
    except OSError:
        pass


class timed(contextlib.ContextDecorator):
    """`with perf.timed("agent window: graph"):` or `@perf.timed("pet: frame")`: logs the block if it is slow."""

    def __init__(self, name, slow_ms=SLOW_MS):
        self.name, self.slow_ms, self._starts = name, slow_ms, []

    def _recreate_cm(self):
        return timed(self.name, self.slow_ms)

    def __enter__(self):
        if enabled():
            self._starts.append(time.perf_counter())
        return self

    def __exit__(self, *exc):
        if not self._starts:
            return False
        ms = (time.perf_counter() - self._starts.pop()) * 1000
        _record(self.name, ms)
        if ms >= self.slow_ms:
            note(self.name, ms)
        return False


def watch(root):
    """Start the heartbeat on the Tk thread: a beat answered late means something held the thread that long."""
    if not enabled():
        return
    now = time.perf_counter()
    state = {"due": now + BEAT_MS / 1000, "flush": now + 60}

    def beat():
        now = time.perf_counter()
        late = (now - state["due"]) * 1000
        if now >= state["flush"]:
            flush()
            state["flush"] = now + 60
        if late >= STALL_MS:
            note("ui stall (the UI thread was busy)", late)
        state["due"] = now + BEAT_MS / 1000
        try:
            root.after(BEAT_MS, beat)
        except Exception:  # the window is gone
            pass
    root.after(BEAT_MS, beat)
