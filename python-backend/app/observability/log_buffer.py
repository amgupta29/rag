"""In-memory ring buffer of recent log records, tailed by the dashboard.

A logging.Handler pushes formatted records into a bounded deque with a
monotonic sequence number; GET /logs returns everything after a given seq so
the browser can poll-and-append like `tail -f`.
"""

import logging
from collections import deque
from itertools import count

_BUF: deque[tuple[int, str]] = deque(maxlen=800)
_seq = count(1)


class _BufferHandler(logging.Handler):
    def emit(self, record: logging.LogRecord) -> None:
        try:
            _BUF.append((next(_seq), self.format(record)))
        except Exception:
            pass


def install() -> None:
    """Attach the buffer handler to the root logger (once)."""
    root = logging.getLogger()
    if any(isinstance(h, _BufferHandler) for h in root.handlers):
        return
    handler = _BufferHandler()
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s", "%H:%M:%S"))
    handler.setLevel(logging.INFO)
    root.addHandler(handler)


def tail(after: int = 0) -> dict:
    items = list(_BUF)
    lines = [msg for seq, msg in items if seq > after]
    last = items[-1][0] if items else after
    return {"seq": last, "lines": lines}
