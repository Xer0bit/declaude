"""Thread-safe event bus: ring buffer + JSONL log + SSE subscribers."""
import json, queue, threading, time
from collections import deque
from .policy import CONF_DIR

LOG = CONF_DIR / "events.jsonl"


class Bus:
    def __init__(self, keep=2000):
        self.ring = deque(maxlen=keep)
        self.subs = set()
        self.lock = threading.Lock()
        self.seq = 0
        CONF_DIR.mkdir(parents=True, exist_ok=True)
        self.fh = open(LOG, "a", buffering=1)

    def emit(self, **ev):
        with self.lock:
            self.seq += 1
            ev["id"] = self.seq
            ev["ts"] = time.time()
            self.ring.append(ev)
            self.fh.write(json.dumps(ev) + "\n")
            for q in list(self.subs):
                try:
                    q.put_nowait(ev)
                except queue.Full:
                    self.subs.discard(q)
        return ev

    def update(self, ev_id, **fields):
        """Patch an in-flight event (bytes counters on close) and re-broadcast it."""
        with self.lock:
            for ev in reversed(self.ring):
                if ev["id"] == ev_id:
                    ev.update(fields)
                    self.fh.write(json.dumps({"update": ev_id, **fields}) + "\n")
                    for q in list(self.subs):
                        try:
                            q.put_nowait(dict(ev))
                        except queue.Full:
                            self.subs.discard(q)
                    return

    def subscribe(self):
        q = queue.Queue(maxsize=1000)
        with self.lock:
            self.subs.add(q)
        return q

    def unsubscribe(self, q):
        with self.lock:
            self.subs.discard(q)

    def history(self):
        with self.lock:
            return list(self.ring)
