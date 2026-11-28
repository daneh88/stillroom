"""Check the desktop notification stream and actual directory change delivery."""

import sqlite3
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
from changes import ChangeStream
from watcher import SourceWatcher


class LiveUpdateTests(unittest.TestCase):
    def test_pushes_only_when_changed(self):
        messages, arrived = [], threading.Event()

        def send(message):
            messages.append(message["payload"])
            arrived.set()

        stream = ChangeStream(send, interval=0.025)
        try:
            self.assertFalse(arrived.wait(0.05))
            stream.mark("photos")
            self.assertTrue(arrived.wait(1))
            arrived.clear()
            stream.mark("people")
            stream.mark("tags")
            self.assertTrue(arrived.wait(1))
            time.sleep(0.07)
            self.assertEqual(
                {"photos", "people", "tags", "status"},
                {d for msg in messages for d in msg["domains"]},
            )
            count = len(messages)
            time.sleep(0.08)
            self.assertEqual(len(messages), count)
            self.assertEqual([m["revision"] for m in messages], list(range(1, count + 1)))
        finally:
            stream.close()

    def test_native_folder_changes_are_coalesced_and_copy_roots_are_ignored(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            index, batch = base / "index", base / "batch"
            index.mkdir()
            batch.mkdir()

            class Library:
                data = base / "data"
                database = base / "db.sqlite3"
                seen = []
                event = threading.Event()

                def request(self, method, params):
                    self.seen.append((method, params["id"]))
                    self.event.set()
                    return {"queued": True}

                def notify(self, *domains):
                    pass

            app = Library()
            db = sqlite3.connect(app.database)
            db.execute("CREATE TABLE roots(id INTEGER,path TEXT,mode TEXT)")
            db.executemany(
                "INSERT INTO roots VALUES(?,?,?)",
                [(1, str(index), "index"), (2, str(batch), "copy")],
            )
            db.commit()
            db.close()
            watcher = SourceWatcher(app, debounce=0.15)
            try:
                (batch / "manual.jpg").write_bytes(b"fixture")
                (index / "notes.txt").write_text("ignored")
                self.assertFalse(app.event.wait(0.35))
                file = index / "camera.jpg"
                file.write_bytes(b"fixture")
                file.write_bytes(b"updated")
                self.assertTrue(app.event.wait(3))
                time.sleep(0.25)
                self.assertEqual(app.seen, [("rescan_root", 1)])
                app.event.clear()
                file.unlink()
                self.assertTrue(app.event.wait(3))
            finally:
                watcher.close()
