"""The catalogue records its schema version and a newer catalogue is never touched."""

import hashlib
import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODELS = ROOT / "engine" / "models"
sys.path.insert(0, str(ROOT / "engine"))
from catalogue import Catalogue
import schema_version


def version_of(database):
    with closing(sqlite3.connect(database)) as db:
        return schema_version.read(db)


def set_version(database, version):
    with closing(sqlite3.connect(database)) as db:
        db.execute(f"PRAGMA user_version={version}")


class SchemaVersionTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = Path(tmp.name) / "data"

    def open_and_close(self):
        library = Catalogue(self.data, MODELS)
        library.close()
        return library.database

    def test_new_catalogue_is_stamped(self):
        self.assertEqual(version_of(self.open_and_close()), schema_version.VERSION)

    def test_catalogue_from_an_earlier_release_is_upgraded_and_keeps_its_data(self):
        database = self.open_and_close()
        with closing(sqlite3.connect(database)) as db:
            db.execute("INSERT INTO albums(name) VALUES('Summer')")
            db.execute("PRAGMA user_version=0")
            db.commit()
        library = Catalogue(self.data, MODELS)
        self.addCleanup(library.close)
        self.assertEqual(version_of(database), schema_version.VERSION)
        self.assertEqual([a["name"] for a in library.request("albums", {})], ["Summer"])

    def test_newer_catalogue_is_refused_without_any_change(self):
        database = self.open_and_close()
        set_version(database, schema_version.VERSION + 1)
        for extra in ("-wal", "-shm"):
            Path(str(database) + extra).unlink(missing_ok=True)
        before = hashlib.sha256(database.read_bytes()).hexdigest()
        with self.assertRaisesRegex(ValueError, "newer version of Stillroom"):
            Catalogue(self.data, MODELS)
        self.assertEqual(hashlib.sha256(database.read_bytes()).hexdigest(), before)
        self.assertFalse(Path(str(database) + "-wal").exists())

    def test_worker_explains_a_newer_catalogue_on_every_request(self):
        set_version(self.open_and_close(), schema_version.VERSION + 1)
        requests = "".join(
            json.dumps({"id": n, "method": "status", "params": {}}) + "\n" for n in (1, 2)
        )
        reply = subprocess.run(
            [
                sys.executable,
                str(ROOT / "engine" / "worker.py"),
                "--data-dir",
                str(self.data),
                "--models-dir",
                str(MODELS),
            ],
            input=requests,
            capture_output=True,
            encoding="utf-8",
            timeout=20,
            check=True,
        )
        replies = [json.loads(line) for line in reply.stdout.splitlines()]
        self.assertEqual([r["id"] for r in replies], [1, 2])
        for r in replies:
            self.assertIn("newer version of Stillroom", r["error"])


if __name__ == "__main__":
    unittest.main()
