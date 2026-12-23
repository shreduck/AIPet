"""The always-on background tracker: keeps the context readings current, and hands the agent network windows what
it read (latest), so they never parse transcripts on the UI thread. With no window open it runs light (the end of
each transcript, every IDLE_INTERVAL). Only visible graphs request full histories and tool logs."""
import threading

from ..runtime.diagnostics import log_error
from ..runtime import perf
from . import context
from .network import read_network

_LOCK = threading.Lock()
_NETWORKS = {}  # session key -> its latest network (tool nodes included), as the tracker last read it
_WAKE = threading.Event()  # set to poll now instead of after the interval (a window just opened)
_RUNNING = [0]  # trackers running: without one, windows read networks themselves
_ACTIVE = [False]
_VISIBLE = None  # None for callers requesting all networks, otherwise the union of visible blocks
IDLE_INTERVAL = 2.5  # seconds between reads while no window is open (only the context banner needs them)


def latest(key):
    """The session's network as last read in the background (tool nodes included), or None if not read yet."""
    with _LOCK:
        return _NETWORKS.get(key)


def wake():
    """Read again now (an agent network window wants a session the tracker hasn't read yet)."""
    _WAKE.set()


def running():
    return _RUNNING[0] > 0


def set_active(on, keys=None):
    """Only graphs shown by an open window need full histories and formatted tool logs."""
    global _VISIBLE
    on = bool(on)
    visible = frozenset(keys) if on and keys is not None else None
    with _LOCK:
        changed = on and (not _ACTIVE[0] or visible != _VISIBLE)
        _ACTIVE[0], _VISIBLE = on, visible
    if changed:
        _WAKE.set()


class NetworkTracker(threading.Thread):
    """Keep agent and tool history warm for every live Claude/Codex session without any Tk window."""
    def __init__(self, get_items, interval=0.7):
        super().__init__(name="AIPet agent tracker", daemon=True)
        self.get_items, self.interval = get_items, interval
        self._stop_event = threading.Event()

    @perf.timed("tracker: pass")
    def poll(self):
        readings, seen = {}, set()
        archives = {}  # a fresh index per archive each pass, shared across parent sessions
        with _LOCK:
            active, visible = _ACTIVE[0], _VISIBLE
        items = list(self.get_items())
        if active and visible:
            items.sort(key=lambda i: i.get("key") not in visible)
        for item in items:
            if item.get("source") != "CC" or not item.get("session_id"):
                continue
            try:
                full = active and (visible is None or item["key"] in visible)
                previous = latest(item["key"]) if full else None
                net = read_network(item, include_tools=full, bootstrap=full, archives=archives, previous=previous)
                with _LOCK:  # each session as soon as it is read: a window shows it without waiting for the rest
                    _NETWORKS[item["key"]] = net
                seen.add(item["key"])
                reading = context.reading(item, net["agents"][0] if net.get("agents") else None)
                if reading:
                    readings[item["key"]] = reading
            except Exception as exc:
                log_error(f"agent tracker: {exc!r}")
        with _LOCK:
            for key in [k for k in _NETWORKS if k not in seen]:
                del _NETWORKS[key]  # sessions that are gone
        context.publish(readings)

    def run(self):
        _RUNNING[0] += 1
        try:
            while not self._stop_event.is_set():
                try:
                    self.poll()
                except Exception as exc:
                    log_error(f"agent tracker: {exc!r}")
                _WAKE.wait(self.interval if _ACTIVE[0] else max(self.interval, IDLE_INTERVAL))
                _WAKE.clear()
        finally:
            _RUNNING[0] -= 1

    def stop(self):
        self._stop_event.set()
        _WAKE.set()
