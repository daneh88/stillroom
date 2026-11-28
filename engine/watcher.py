"""Watch indexed originals while the desktop is open; copy imports are explicit."""

import contextlib
import logging
import sqlite3
import threading
import time
from pathlib import Path

from watchdog.events import FileSystemEventHandler
from watchdog.observers import Observer

from media import EXTENSIONS


class PhotoEvents(FileSystemEventHandler):
    def __init__(self, source_id, catalogue_dir, changed):
        self.source_id = source_id
        self.catalogue_dir = catalogue_dir
        self.changed = changed

    def on_any_event(self, event):
        if event.event_type not in {"created", "modified", "moved", "deleted"}:
            return
        if event.is_directory and event.event_type == "modified":
            return
        for raw in (event.src_path, getattr(event, "dest_path", None)):
            if not raw:
                continue
            path = Path(raw)
            if path.is_relative_to(self.catalogue_dir):
                continue
            if event.is_directory or path.suffix.casefold() in EXTENSIONS:
                self.changed(self.source_id)
                return


class SourceWatcher:
    def __init__(self, library, debounce=1.4):
        self.library = library
        self.debounce = debounce
        self.observer = Observer()
        self.watches = {}
        self.deadlines = {}
        self.condition = threading.Condition()
        self.closed = False
        self.observer.start()
        self.thread = threading.Thread(
            target=self._run, name="stillroom-folder-changes", daemon=True
        )
        self.thread.start()
        self.refresh_sources()

    def refresh_sources(self):
        with contextlib.closing(sqlite3.connect(self.library.database)) as db:
            roots = dict(db.execute("SELECT id,path FROM roots WHERE mode='index'"))
        for source_id in self.watches.keys() - roots.keys():
            self.observer.unschedule(self.watches.pop(source_id))
            with self.condition:
                self.deadlines.pop(source_id, None)
        for source_id, directory in roots.items():
            if source_id in self.watches:
                continue
            handler = PhotoEvents(source_id, self.library.data, self.changed)
            try:
                self.watches[source_id] = self.observer.schedule(handler, directory, recursive=True)
            except OSError as error:
                logging.warning("Could not watch source %s: %s", source_id, error)

    def changed(self, source_id):
        with self.condition:
            self.deadlines[source_id] = time.monotonic() + self.debounce
            self.condition.notify()

    def _run(self):
        while True:
            with self.condition:
                self.condition.wait_for(lambda: self.closed or bool(self.deadlines))
                if self.closed:
                    return
                source_id = min(self.deadlines, key=self.deadlines.__getitem__)
                delay = self.deadlines[source_id] - time.monotonic()
                if delay > 0:
                    self.condition.wait(delay)
                    continue
                del self.deadlines[source_id]
            try:
                result = self.library.request("rescan_root", {"id": source_id})
                if result.get("queued"):
                    self.library.notify("status")
                elif result.get("busy", True) and source_id in self.watches:
                    with self.condition:
                        self.deadlines.setdefault(source_id, time.monotonic() + 3)
            except (sqlite3.Error, OSError) as error:
                logging.warning("Deferred folder scan: %s", error)
                if source_id in self.watches:
                    self.changed(source_id)
            except ValueError:
                # A source can be removed while filesystem events are in flight.
                continue

    def close(self):
        self.observer.stop()
        with self.condition:
            self.closed = True
            self.condition.notify_all()
        self.thread.join()
        self.observer.join()
