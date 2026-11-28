"""Exercise portable transfers and interrupted restores on disposable libraries."""

from contextlib import closing
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "engine"))
from catalogue import Catalogue, connect
import media
import schema_version
import storage


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.data = root / "Profile"
        self.dest = root / "Backups"
        self.new_media = root / "New drive"
        self.originals = root / "Photographs"
        for folder in (self.dest, self.new_media, self.originals / "One", self.originals / "Two"):
            folder.mkdir(parents=True)
        self.files = [
            self.originals / "One" / "portrait.jpg",
            self.originals / "Two" / "portrait.jpg",
        ]
        for file, name in zip(self.files, ("indoors.jpg", "outdoors.jpg")):
            shutil.copyfile(ROOT / "tests/fixtures/faces" / name, file)
        self.open_library()
        self.addCleanup(lambda: self.library.close() if self.library else None)
        self.call("import", path=str(self.originals), mode="index")
        self.wait(
            lambda: self.call("status")["job"]["state"] == "idle"
            and self.call("status")["total"] == 2
        )
        [person] = self.call("people")
        self.call("name_person", id=person["id"], name="Jo")
        self.cover = self.call("person_faces", id=person["id"])[-1]["id"]
        self.call("set_person_cover", id=person["id"], faceId=self.cover)
        self.album = self.call("create_album", name="Summer", personIds=[person["id"]])["id"]
        self.items = self.call("photos", album=self.album)["items"]
        self.assertEqual(len(self.items), 2)

    def open_library(self):
        self.library = Catalogue(self.data, ROOT / "engine/models")

    def close_library(self):
        self.library.close()
        self.library = None

    def call(self, method, **p):
        return self.library.request(method, p)

    def wait(self, check):
        end = time.monotonic() + 45
        while not (result := check()):
            if time.monotonic() > end:
                self.fail("Timed out waiting for disposable library operation")
            time.sleep(0.05)
        return result

    def transfer(self, method, **p):
        self.call(method, **p)

        def check():
            status = self.call("storage_status")
            return status if status["state"] != "running" else None

        status = self.wait(check)
        self.assertEqual(status["state"], "done", status)
        return status

    def test_portable_restore_after_interruption_and_album_export(self):
        backup = Path(
            self.transfer("library_backup", destination=str(self.dest), originals=True)["path"]
        )
        info = self.call("backup_info", backup=str(backup))
        self.assertEqual(info, {"photos": 2, "originals": True})
        later = self.call("create_album", name="Current library")["id"]
        renamed = self.originals.with_name("Disconnected")
        self.originals.rename(renamed)
        result = self.transfer(
            "library_restore", backup=str(backup), destination=str(self.new_media)
        )
        final = Path(result["path"])
        self.assertFalse(final.exists())
        with self.assertRaisesRegex(ValueError, "prepared restore"):
            self.call("library_backup", destination=str(self.dest))
        self.close_library()
        disconnected = self.new_media.with_name("Unplugged restore drive")
        self.new_media.rename(disconnected)
        storage.apply_pending(self.data, startup=True)
        self.open_library()
        self.assertTrue(self.call("storage_status")["restart"])
        self.assertTrue(any(a["id"] == later for a in self.call("albums")))
        with self.assertRaises((OSError, ValueError)):
            storage.prepare_application(self.data)
        self.assertTrue(any(a["id"] == later for a in self.call("albums")))
        self.close_library()
        disconnected.rename(self.new_media)
        # An abrupt old worker exit leaves its last committed edit in the WAL.
        subprocess.run(
            [
                sys.executable,
                "-c",
                "import os,sqlite3,sys; c=sqlite3.connect(sys.argv[1]); "
                "c.execute('PRAGMA journal_mode=WAL'); c.execute('PRAGMA wal_autocheckpoint=0'); "
                "c.execute('INSERT INTO albums(name) VALUES(?)',('Before power loss',)); c.commit(); os._exit(0)",
                str(self.data / storage.CATALOGUE),
            ],
            check=True,
        )
        self.assertTrue((self.data / (storage.CATALOGUE + "-wal")).is_file())
        original_rename = Path.rename

        def interrupt(path, to):
            if path.name == "faces" and path.parent.name.startswith("restore-"):
                raise PermissionError("Simulated locked cache")
            return original_rename(path, to)

        with patch.object(Path, "rename", interrupt), self.assertRaises(PermissionError):
            storage.apply_pending(self.data)
        self.assertTrue((self.data / "restore-pending.json").is_file())
        storage.apply_pending(self.data, startup=True)
        storage.apply_pending(self.data)
        self.open_library()
        [restored_album] = self.call("albums")
        self.assertEqual((restored_album["id"], restored_album["count"]), (self.album, 2))
        [person] = self.call("people")
        self.assertEqual(
            (person["name"], person["faceId"], person["coverFaceId"]),
            ("Jo", self.cover, self.cover),
        )
        rows = self.call("photos", album=self.album)["items"]
        self.assertEqual({i["id"] for i in rows}, {i["id"] for i in self.items})
        for photo in rows:
            file = Path(photo["path"])
            self.assertTrue(file.is_relative_to(final))
            self.assertEqual(
                media.file_hash(file), media.file_hash(renamed / file.parent.name / file.name)
            )
            self.assertEqual(self.call("photo", id=photo["id"])["path"], str(file))
        self.assertEqual(len(self.call("status")["roots"]), 1)
        recovery = next((self.data / "backups").glob("before-restore-*"))
        with closing(
            sqlite3.connect((recovery / storage.CATALOGUE).as_uri() + "?mode=ro", uri=True)
        ) as old:
            self.assertEqual(
                old.execute("SELECT name FROM albums WHERE id=?", (later,)).fetchone(),
                ("Current library",),
            )
            self.assertTrue(
                old.execute("SELECT 1 FROM albums WHERE name='Before power loss'").fetchone()
            )
        contents = {media.file_hash(Path(i["path"])) for i in rows}
        export = self.transfer(
            "album_export", id=self.album, destination=str(self.dest), format="folder"
        )
        self.assertEqual({media.file_hash(p) for p in Path(export["path"]).iterdir()}, contents)
        zipped = self.transfer(
            "album_export", id=self.album, destination=str(self.dest), format="zip"
        )
        with ZipFile(zipped["path"]) as z:
            self.assertEqual(len(set(z.namelist())), 2)
            self.assertEqual({media.stream_hash(z.open(name)) for name in z.namelist()}, contents)

    def test_corruption_and_interrupted_publication_preserve_live_library(self):
        backup = Path(
            self.transfer("library_backup", destination=str(self.dest), originals=True)["path"]
        )
        with closing(connect(self.library.database)) as db:
            params = {"backup": str(backup), "destination": str(self.new_media)}
            original_replace = storage.os.replace

            def fail_receipt(source, dest):
                if Path(dest).name == "restore-pending.json":
                    raise OSError("Simulated disk full at commit")
                return original_replace(source, dest)

            with patch.object(storage.os, "replace", fail_receipt), self.assertRaises(OSError):
                storage.prepare_restore(self.library, db, params, lambda _: None)
            self.assertEqual(list(self.new_media.iterdir()), [])
            self.assertEqual(list(self.data.glob("restore-*")), [])
            corrupt = next((backup / "originals").iterdir())
            corrupt.write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "Verification failed"):
                storage.prepare_restore(self.library, db, params, lambda _: None)
            with self.assertRaisesRegex(ValueError, "outside"):
                storage.backup(
                    self.library,
                    db,
                    {"destination": str(self.originals), "originals": True},
                    lambda _: None,
                )
        self.assertEqual(self.call("albums")[0]["count"], 2)
        self.assertFalse((self.data / "restore-pending.json").exists())

    def set_backup_version(self, backup, version):
        with closing(sqlite3.connect(backup / storage.CATALOGUE)) as db:
            db.execute(f"PRAGMA user_version={version}")
        info = storage.read_manifest(backup)
        info["files"][storage.CATALOGUE] = media.file_hash(backup / storage.CATALOGUE)
        storage.write_manifest(backup, info)

    def test_backups_carry_the_schema_version_and_newer_ones_are_refused(self):
        backup = Path(
            self.transfer("library_backup", destination=str(self.dest), originals=False)["path"]
        )
        with closing(sqlite3.connect(backup / storage.CATALOGUE)) as db:
            self.assertEqual(schema_version.read(db), schema_version.VERSION)
        self.set_backup_version(backup, schema_version.VERSION + 1)
        with closing(connect(self.library.database)) as db:
            with self.assertRaisesRegex(ValueError, "newer version of Stillroom"):
                storage.prepare_restore(self.library, db, {"backup": str(backup)}, lambda _: None)
        self.assertFalse((self.data / "restore-pending.json").exists())
        # A backup from a release before schema versions (user_version 0) restores and is upgraded.
        self.set_backup_version(backup, 0)
        self.transfer("library_restore", backup=str(backup))
        self.close_library()
        storage.apply_pending(self.data)
        self.open_library()
        with closing(connect(self.library.database)) as db:
            self.assertEqual(schema_version.read(db), schema_version.VERSION)
        self.assertEqual(self.call("albums")[0]["count"], 2)

    def test_metadata_only_and_phone_busy(self):
        backup = Path(
            self.transfer("library_backup", destination=str(self.dest), originals=False)["path"]
        )
        self.assertFalse((backup / "originals").exists())
        db = connect(self.library.database)
        with self.assertRaisesRegex(ValueError, "with originals"):
            storage.prepare_restore(
                self.library,
                db,
                {"backup": str(backup), "destination": str(self.new_media)},
                lambda _: None,
            )
        with patch.object(self.library.phone, "status", return_value={"active": True}):
            with self.assertRaisesRegex(ValueError, "phone"):
                storage.prepare_restore(self.library, db, {"backup": str(backup)}, lambda _: None)
        db.close()
        self.transfer("library_restore", backup=str(backup))
        self.close_library()
        storage.apply_pending(self.data)
        self.open_library()
        self.assertEqual(
            {p["path"] for p in self.call("photos")["items"]}, {str(p) for p in self.files}
        )

    def test_cancel_prepared_restore_disconnected_and_retry(self):
        backup = self.transfer("library_backup", destination=str(self.dest), originals=True)["path"]
        self.transfer("library_restore", backup=backup, destination=str(self.new_media))
        disconnected = self.new_media.with_name("Removed drive")
        self.new_media.rename(disconnected)
        result = self.call("cancel_prepared_restore")
        self.assertEqual(Path(result["leftover"]).parent, self.new_media)
        self.assertFalse((self.data / "restore-pending.json").exists())
        self.assertEqual(self.call("cancel_prepared_restore"), {"ok": True, "leftover": None})
        self.assertEqual(self.call("albums")[0]["count"], 2)
        portable = self.transfer("library_backup", destination=str(self.dest), originals=True)[
            "path"
        ]
        disconnected.rename(self.new_media)
        for file in self.files:
            self.assertTrue(file.is_file())
        pending = Path(result["leftover"])
        self.assertTrue(pending.is_dir())
        self.transfer("library_restore", backup=portable, destination=str(self.new_media))
        self.assertIsNone(self.call("cancel_prepared_restore")["leftover"])
        self.assertEqual(list(self.new_media.iterdir()), [pending])
