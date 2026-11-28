"""Push committed library changes to the desktop without idle polling."""

import threading
import time


class ChangeStream:
    def __init__(self, send, interval=0.4):
        self._send = send
        self._interval = interval
        self._condition = threading.Condition()
        self._domains = set()
        self._closed = False
        self._thread = threading.Thread(target=self._run, name="stillroom-changes", daemon=True)
        self._thread.start()

    def mark(self, *domains):
        with self._condition:
            self._domains.update(domains)
            self._domains.add("status")
            self._condition.notify()

    def _run(self):
        revision = 0
        next_delivery = 0
        while True:
            with self._condition:
                self._condition.wait_for(lambda: self._closed or bool(self._domains))
                if self._closed:
                    return
                delay = next_delivery - time.monotonic()
                if delay > 0:
                    self._condition.wait_for(lambda: self._closed, timeout=delay)
                    if self._closed:
                        return
                domains = sorted(self._domains)
                self._domains.clear()
            revision += 1
            try:
                self._send(
                    {
                        "event": "library-changed",
                        "payload": {"revision": revision, "domains": domains},
                    }
                )
            except (BrokenPipeError, OSError):
                return
            next_delivery = time.monotonic() + self._interval

    def close(self):
        with self._condition:
            self._closed = True
            self._condition.notify_all()
        self._thread.join()
