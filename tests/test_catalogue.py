import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "engine"))
from catalogue import Catalogue, connect
import scanning

MODELS = ROOT / "engine" / "models"
FIXTURE = ROOT / "tests" / "fixtures" / "faces" / "outdoors.jpg"


def wait_for(condition):
    until = time.monotonic() + 35
    while time.monotonic() < until:
        result = condition()
        if result:
            return result
        time.sleep(0.04)
    raise AssertionError("Timed out waiting for library work.")


class CatalogueTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.source = self.base / "Famille été 家"
        self.source.mkdir()
        self.library = Catalogue(self.base / "data", MODELS)
        self.addCleanup(lambda: self.library.close())

    def call(self, method, **params):
        return self.library.request(method, params)

    def finish(self):
        def done():
            report = self.call("status")
            return report if report["job"]["state"] in ("idle", "error") else None

        return wait_for(done)

    def ingest(self, **extra):
        self.call("import", path=str(self.source), **{"mode": "index", **extra})
        return self.finish()

    def test_album_manual_and_recognised_photos_across_new_imports(self):
        portraits = ROOT / "tests" / "fixtures" / "faces"
        shutil.copy2(portraits / "indoors.jpg", self.source / "first portrait.jpg")
        Image.new("RGB", (100, 80), "teal").save(self.source / "postcard.jpg")
        self.assertEqual(self.ingest()["job"]["errors"], 0)
        photos = {p["name"]: p["id"] for p in self.call("photos")["items"]}
        (jo,) = self.call("people")
        self.call("name_person", id=jo["id"], name="Jo")
        postcard = photos["postcard.jpg"]
        first = photos["first portrait.jpg"]
        album = self.call(
            "create_album", name=" Family ", personIds=[jo["id"], jo["id"]], photoIds=[postcard]
        )["id"]
        page = lambda **params: self.call("photos", album=album, **params)
        self.assertEqual({p["id"] for p in page()["items"]}, {first, postcard})
        self.call("album_add", id=album, photoIds=[first, first])
        self.assertEqual(page()["total"], 2)
        self.library.close()
        self.library = Catalogue(self.base / "data", MODELS)
        second_folder = self.base / "Later"
        second_folder.mkdir()
        for name in ("outdoors", "beach"):
            shutil.copy2(portraits / (name + ".jpg"), second_folder / (name + ".jpg"))
        self.call("import", mode="index", path=str(second_folder))
        self.assertEqual(self.finish()["job"]["errors"], 0)
        self.assertEqual(page()["total"], 3)
        (later,) = page(query="outdoors")["items"]
        self.assertEqual(page(query="beach")["total"], 0)
        self.assertEqual(page(limit=1, offset=1)["total"], 3)
        self.assertEqual(page(order="oldest")["items"], list(reversed(page()["items"])))
        self.assertEqual(
            self.call("albums"),
            [
                {
                    "id": album,
                    "name": "Family",
                    "count": 3,
                    "coverId": page()["items"][0]["id"],
                    "personIds": [jo["id"]],
                }
            ],
        )
        self.call("album_remove", id=album, photoIds=[later["id"]])
        self.call("update_album", id=album, name="Family walks", personIds=[])
        self.assertEqual({p["id"] for p in page()["items"]}, {first, postcard})
        self.call("update_album", id=album, name="Family walks", personIds=[jo["id"]])
        self.assertEqual(page()["total"], 2)
        self.call("album_add", id=album, photoIds=[later["id"]])
        self.assertEqual(page()["total"], 3)
        second_root = next(
            r for r in self.call("status")["roots"] if r["path"] == str(second_folder)
        )
        self.call("remove_root", id=second_root["id"])
        self.assertEqual(page()["total"], 2)
        self.call("import", mode="index", path=str(second_folder))
        self.assertEqual(self.finish()["job"]["errors"], 0)
        self.assertEqual(page(query="outdoors")["items"][0]["id"], later["id"])
        self.assertEqual(page()["total"], 3)
        self.call("delete_album", id=album)
        self.assertEqual(self.call("albums"), [])
        with self.assertRaisesRegex(ValueError, "album no longer exists"):
            page()
        self.assertEqual(self.call("photos")["total"], 4)
        self.assertEqual(
            (second_folder / "outdoors.jpg").read_bytes(), (portraits / "outdoors.jpg").read_bytes()
        )

    def test_album_rules_follow_merges_and_splits(self):
        for name in ("outdoors", "beach", "indoors"):
            shutil.copy2(FIXTURE.with_name(name + ".jpg"), self.source / (name + ".jpg"))
        self.assertEqual(self.ingest()["job"]["errors"], 0)
        jo, other = self.call("people")
        self.call("name_person", id=jo["id"], name="Jo")
        source_album = self.call("create_album", name="One", personIds=[other["id"]])["id"]
        union = self.call("create_album", name="Both", personIds=[other["id"], jo["id"]])["id"]
        self.assertEqual(self.call("photos", album=source_album)["total"], 1)
        self.assertEqual(self.call("photos", album=union)["total"], 3)
        self.call("name_person", id=other["id"], name="Jo")
        for info in self.call("albums"):
            self.assertEqual((info["personIds"], info["count"]), ([jo["id"]], 3))
        face = self.call("person_faces", id=jo["id"])[0]
        self.call("album_add", id=source_album, photoIds=[face["photoId"]])
        self.call("split_face", faceId=face["id"])
        self.assertEqual(self.call("photos", album=union)["total"], 2)
        self.assertEqual(self.call("photos", album=source_album)["total"], 3)
        split = next(p for p in self.call("people") if p["id"] != jo["id"])
        self.call("update_album", id=union, name="Renamed", personIds=[split["id"]])
        self.call("merge_people", sourceId=split["id"], targetId=jo["id"])
        summary = next(a for a in self.call("albums") if a["id"] == union)
        self.assertEqual(
            (summary["personIds"], summary["count"], summary["name"]), ([jo["id"]], 3, "Renamed")
        )

    def test_album_writes_are_atomic_and_idempotent(self):
        Image.new("RGB", (40, 50)).save(self.source / "postcard.jpg")
        self.assertEqual(self.ingest()["job"]["errors"], 0)
        (photo,) = self.call("photos")["items"]
        with self.assertRaisesRegex(ValueError, "no longer available"):
            self.call("create_album", name="Rejected", photoIds=[photo["id"], 999999])
        with self.assertRaisesRegex(ValueError, "no longer exists"):
            self.call("create_album", name="Rejected", personIds=[999999])
        self.assertEqual(self.call("albums"), [])
        album = self.call("create_album", name="Manual")["id"]
        self.assertEqual(
            self.call("albums"),
            [dict(id=album, name="Manual", count=0, coverId=None, personIds=[])],
        )
        with self.assertRaisesRegex(ValueError, "no longer exists"):
            self.call("update_album", id=album, name="Changed", personIds=[999999])
        self.assertEqual(self.call("albums")[0]["name"], "Manual")
        with self.assertRaisesRegex(ValueError, "no longer available"):
            self.call("album_add", id=album, photoIds=[photo["id"], 999999])
        self.assertEqual(self.call("albums")[0]["count"], 0)
        for _ in range(2):
            self.call("album_add", id=album, photoIds=[photo["id"], photo["id"]])
        self.assertEqual(self.call("albums")[0]["count"], 1)
        for _ in range(2):
            self.call("album_remove", id=album, photoIds=[photo["id"]])
        self.assertEqual(self.call("albums")[0]["count"], 0)

    def test_existing_low_resolution_thumbnails_and_crops_are_upgraded_when_idle(self):
        with Image.open(FIXTURE) as image:
            image.resize((2400, 2400), Image.Resampling.LANCZOS).save(
                self.source / "large.jpg", quality=92
            )
        self.ingest()
        data = self.base / "data"
        thumb = next((data / "thumbs").glob("*.jpg"))
        crops = list((data / "faces").glob("*.jpg"))
        self.assertTrue(crops)
        self.assertEqual(max(Image.open(thumb).size), 1024)
        # Recreate a 1.5.5 library: 560px thumbnails, 320px crops, no upgrade record.
        with self.library.files_lock:
            for path, edge in ((thumb, 560), *((crop, 320) for crop in crops)):
                with Image.open(path) as image:
                    image.load()
                image.thumbnail((edge, edge))
                image.save(path)
            with closing(connect(self.library.database)) as db, db:
                db.execute("DELETE FROM settings WHERE key='derivatives'")
            self.library.derivatives.done = False
        self.library.wake.set()

        def edges():
            sizes = [max(Image.open(path).size) for path in (thumb, *crops)]
            return sizes if sizes[0] == 1024 and all(edge > 320 for edge in sizes[1:]) else None

        wait_for(edges)
        with closing(connect(self.library.database)) as db:
            self.assertEqual(
                db.execute("SELECT value FROM settings WHERE key='derivatives'").fetchone()[0],
                "hd-1:done",
            )

    def test_faces_search_dedup_dates_and_recycling(self):
        # The source and its lower-quality derivative are real, separately encoded images.
        with Image.open(FIXTURE) as image:
            exif = Image.Exif()
            exif[36867] = "2018:09:13 18:45:27"
            image.save(self.source / "été_original.jpg", quality=96, exif=exif)
            image.thumbnail((340, 340))
            image.save(self.source / "small.jpg", quality=85)
        shutil.copyfile(self.source / "été_original.jpg", self.source / "copy.jpg")
        (self.source / "broken.png").write_bytes(b"damaged")
        status = self.ingest()
        self.assertEqual(
            (status["total"], status["exact"], status["job"]["errors"]), (3, 1, 1), status
        )
        self.assertGreater(status["similar"], 0)
        self.assertGreater(status["people"], 0)
        name = self.call("photos", query="été_original")["items"][0]
        self.assertEqual(name["captured"], "2018-09-13T18:45:27")
        self.assertEqual(len(self.call("folders")), 1)
        self.assertEqual(self.call("photos", folder=str(self.source), limit=1)["total"], 3)
        self.call("photo", id=name["id"])
        self.assertTrue((self.base / "data" / "previews" / f"{name['id']}.jpg").is_file())
        person = self.call("people")[0]
        self.call("name_person", id=person["id"], name="Renée")
        self.assertGreater(self.call("photos", query="Renée")["total"], 0)
        near = self.call("duplicates", kind="similar")["items"][0]
        self.call("keep_both", a=near["a"]["id"], b=near["b"]["id"])
        self.call("rescan")
        after = self.finish()
        self.assertEqual(after["similar"], status["similar"] - 1)
        pair = self.call("duplicates", kind="exact")["items"][0]
        selected, kept = pair["a"], pair["b"]
        selected_path = Path(selected["path"])
        backup = selected_path.read_bytes()
        stamp = selected_path.stat()
        selected_path.write_bytes(b"x" * len(backup))
        os.utime(selected_path, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
        with self.assertRaisesRegex(ValueError, "changed"):
            self.call("recycle", id=selected["id"], keepId=kept["id"])
        self.assertTrue(selected_path.exists())
        selected_path.write_bytes(backup)
        os.utime(selected_path, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
        with patch("catalogue.recycle_file", lambda p: p.rename(self.base / "recycled.jpg")):
            self.call("recycle", id=selected["id"], keepId=kept["id"])
        self.assertEqual(self.call("status")["total"], 2)
        self.assertFalse(selected_path.exists())
        self.assertEqual(Path(kept["path"]).read_bytes(), backup)

    def test_copy_collisions_idempotency_and_offline_recovery(self):
        dest = self.base / "Library"
        dest.mkdir()
        originals = []
        for name, colour in (("a", "red"), ("b", "blue")):
            source = self.source / name / "same.jpg"
            source.parent.mkdir()
            exif = Image.Exif()
            exif[36867] = "2022:05:04 08:07:06"
            Image.new("RGB", (120, 80), colour).save(source, exif=exif)
            originals.append(source.read_bytes())
        folder = dest / "2022" / "05" / "04"
        folder.mkdir(parents=True)
        (folder / "same.jpg").write_bytes(b"preserve existing file")
        status = self.ingest(mode="copy", destination=str(dest))
        self.assertEqual((status["total"], status["job"]["errors"]), (2, 0), status)
        self.assertEqual((folder / "same.jpg").read_bytes(), b"preserve existing file")
        self.assertEqual({p.read_bytes() for p in folder.glob("same (*)*")}, set(originals))
        self.assertEqual({p.read_bytes() for p in self.source.rglob("*.jpg")}, set(originals))
        self.call("rescan")
        self.assertEqual(self.finish()["total"], 2)
        self.assertEqual(len(list(folder.iterdir())), 3)
        # Index-in-place entries go offline while the copied files remain available.
        self.assertEqual(self.ingest()["total"], 4)
        offline = self.base / "unplugged"
        self.source.rename(offline)
        self.call("rescan")
        self.assertEqual(self.finish()["total"], 2)
        offline.rename(self.source)
        self.call("rescan")
        self.assertEqual(self.finish()["total"], 4)
        a = self.call("duplicates", kind="exact")["items"][0]
        managed = next(p for p in a.values() if str(dest) in p["path"])
        original = next(p for p in a.values() if p["id"] != managed["id"])
        with patch("catalogue.recycle_file", lambda p: p.rename(self.base / "removed.jpg")):
            self.call("recycle", id=managed["id"], keepId=original["id"])
        self.call("rescan")
        self.assertEqual(self.finish()["total"], 3)
        self.assertFalse(Path(managed["path"]).exists())
        self.assertTrue(Path(original["path"]).is_file())
        (self.base / "removed.jpg").rename(managed["path"])
        self.call("rescan")
        self.assertEqual(self.finish()["total"], 4)
        with self.assertRaisesRegex(ValueError, "separate"):
            self.call(
                "import", path=str(self.source), mode="copy", destination=str(self.source / "a")
            )

    def test_paused_jobs_and_unicode_ipc_survive_restart(self):
        for i in range(9):
            Image.new("RGB", (90, 80), (i * 20, 80, 150)).save(self.source / f"étoile-{i}.jpg")
        entered, release = threading.Event(), threading.Event()
        original = scanning.index_input

        def hold(*args):
            entered.set()
            if not release.wait(8):
                raise RuntimeError("Test pause timed out")
            return original(*args)

        with patch("scanning.index_input", hold):
            self.call("import", path=str(self.source), mode="index")
            self.assertTrue(entered.wait(5))
            self.call("pause")
            root = self.call("status")["roots"][0]
            self.assertFalse(self.call("rescan_root", id=root["id"])["queued"])
            release.set()
            self.assertEqual(self.call("status")["job"]["state"], "paused")
            self.library.close()
        self.library = Catalogue(self.base / "data", MODELS)
        self.assertEqual(self.call("status")["job"]["state"], "paused")
        self.call("resume")
        self.assertEqual(self.finish()["total"], 9)
        self.library.close()
        command = [
            sys.executable,
            str(ROOT / "engine" / "worker.py"),
            "--data-dir",
            str(self.base / "data"),
            "--models-dir",
            str(MODELS),
        ]
        line = json.dumps(
            {"id": 21, "method": "photos", "params": {"query": "étoile", "limit": 1}},
            ensure_ascii=False,
        )
        reply = subprocess.run(
            command,
            input=line + "\n",
            capture_output=True,
            encoding="utf-8",
            timeout=12,
            check=True,
        )
        result = json.loads(reply.stdout)
        self.assertEqual(result["id"], 21)
        self.assertEqual(result["result"]["total"], 9)
        self.assertIn("家", result["result"]["items"][0]["path"])

    def test_formats_rotation_and_missing_photo(self):
        for ext, fmt in (
            ("png", "PNG"),
            ("webp", "WEBP"),
            ("bmp", "BMP"),
            ("gif", "GIF"),
            ("tiff", "TIFF"),
            ("heic", "HEIF"),
        ):
            Image.new("RGB", (100, 70), "olive").save(self.source / ("photo." + ext), fmt)
        exif = Image.Exif()
        exif[274] = 6
        Image.new("RGB", (100, 70), "teal").save(self.source / "rotated.jpg", exif=exif)
        state = self.ingest()
        self.assertEqual((state["total"], state["job"]["errors"]), (7, 0), state)
        photo = self.call("photos", query="rotated.jpg")["items"][0]
        self.assertEqual((photo["width"], photo["height"]), (70, 100))
        (self.source / "rotated.jpg").unlink()
        self.call("rescan")
        self.assertEqual(self.finish()["total"], 6)
        with self.assertRaisesRegex(ValueError, "available"):
            self.call("photo", id=photo["id"])

    def test_indexed_substrings_and_shared_root_removal(self):
        child = self.source / "trips"
        child.mkdir()
        first = child / "Sept_20% beach.jpg"
        second = self.source / "other.jpg"
        shutil.copyfile(FIXTURE, first)
        shutil.copyfile(FIXTURE, second)
        self.ingest()
        self.call("import", path=str(child), mode="index")
        self.finish()
        self.assertEqual(self.call("photos", query="pt_20% BEA")["total"], 1)
        self.assertEqual(self.call("photos", query="%")["total"], 1)
        self.assertEqual(self.call("photos", query='"OR"')["total"], 0)
        self.assertEqual(self.call("photos", query='*" OR ?')["total"], 0)
        source_root = next(r for r in self.call("status")["roots"] if r["path"] == str(self.source))
        self.call("remove_root", id=source_root["id"])
        self.assertEqual(self.call("status")["total"], 1)
        self.assertEqual(self.call("photos")["items"][0]["path"], str(first))
        self.assertTrue(second.is_file())
        self.assertEqual(self.ingest()["total"], 2)

    def test_bulk_plan_is_frozen_protected_and_rechecks_changed_bytes(self):
        for name in "abcde":
            shutil.copy2(FIXTURE, self.source / f"{name}.jpg")
        with Image.open(FIXTURE) as original:
            original.thumbnail((330, 330))
            original.save(self.source / "web.jpg", quality=73)
        self.ingest()
        by_name = {p["name"]: p for p in self.call("photos")["items"]}
        self.call("keep_both", a=by_name["a.jpg"]["id"], b=by_name["b.jpg"]["id"])
        stale = self.call("bulk_exact_preview")["token"]
        plan = self.call("bulk_exact_preview")
        self.assertEqual((plan["groups"], plan["count"], plan["protected"]), (1, 3, 2))
        self.assertEqual(
            {x["remove"]["name"] for x in plan["samples"]}, {"c.jpg", "d.jpg", "e.jpg"}
        )
        for sample in plan["samples"]:
            self.assertEqual(sample["keeper"]["name"], "a.jpg")
        with self.assertRaisesRegex(ValueError, "expired"):
            self.call("bulk_exact_recycle", token=stale)
        changed = self.source / "c.jpg"
        info = changed.stat()
        changed.write_bytes(b"x" * info.st_size)
        os.utime(changed, ns=(info.st_atime_ns, info.st_mtime_ns))
        missing = self.source / "d.jpg"
        missing.rename(self.base / "offline.jpg")
        shutil.copy2(FIXTURE, self.source / "appeared-after-preview.jpg")
        removed = []

        def fake_recycle(path):
            removed.append(path.name)
            path.rename(self.base / ("bin-" + path.name))

        with patch("catalogue.recycle_file", fake_recycle):
            progress = self.call("bulk_exact_recycle", token=plan["token"], limit=1)
            self.assertFalse(progress["done"])
            result = self.call("bulk_exact_recycle", token=plan["token"])
            self.assertEqual(self.call("bulk_exact_recycle", token=plan["token"]), result)
        self.assertEqual(removed, ["e.jpg"])
        self.assertEqual((result["recycled"], result["skipped"], result["total"]), (1, 2, 3))
        self.assertEqual(changed.read_bytes(), b"x" * info.st_size)
        self.assertTrue(
            all(
                (self.source / name).is_file()
                for name in ("a.jpg", "b.jpg", "web.jpg", "appeared-after-preview.jpg")
            )
        )

    def test_bulk_prefers_managed_and_skips_missing_keeper_or_new_keep_both(self):
        for i, (name, colour) in enumerate((("sky", "blue"), ("rose", "red"), ("leaf", "green"))):
            Image.new("RGB", (180, 120), colour).save(self.source / (name + ".jpg"))
        self.ingest()
        target = self.base / "Organised"
        target.mkdir()
        self.ingest(mode="copy", destination=str(target))
        plan = self.call("bulk_exact_preview")
        self.assertEqual((plan["groups"], plan["count"]), (3, 3))
        self.assertTrue(
            all(Path(pair["keeper"]["path"]).is_relative_to(target) for pair in plan["samples"])
        )
        lost, manual, normal = plan["samples"]
        keeper = Path(lost["keeper"]["path"])
        keeper.rename(self.base / "keeper-offline.jpg")
        self.call("keep_both", a=manual["remove"]["id"], b=manual["keeper"]["id"])
        with patch("catalogue.recycle_file", lambda p: p.rename(self.base / ("bin-" + p.name))):
            result = self.call("bulk_exact_recycle", token=plan["token"])
        self.assertEqual((result["recycled"], result["skipped"]), (1, 2))
        self.assertTrue(Path(lost["remove"]["path"]).exists())
        self.assertTrue(Path(manual["remove"]["path"]).exists())
        self.assertTrue(Path(normal["keeper"]["path"]).exists())
        self.assertFalse(Path(normal["remove"]["path"]).exists())

    def test_upgrade_backfill_uses_thumbnails_and_keeps_existing_people(self):
        from media import read_image

        for name in ("match-a.jpg", "match-b.jpg"):
            shutil.copy2(ROOT / "tests" / "fixtures" / "tags" / "match.jpg", self.source / name)
        shutil.copy2(FIXTURE, self.source / "person.jpg")
        dest = self.base / "managed"
        dest.mkdir()
        self.ingest(mode="copy", destination=str(dest))
        named = self.call("people")[0]
        self.call("name_person", id=named["id"], name="Saved person")
        groups = self.call("people")
        self.library.close()
        self.source.rename(self.base / "disconnected")
        with closing(connect(self.base / "data" / "catalogue.sqlite3")) as db, db:
            db.execute("DELETE FROM tag_scans")
            db.execute("DELETE FROM photo_tags")
            db.execute("DELETE FROM settings WHERE key='semantic_version'")
        reads, events = [], []

        def only_thumbnail(path, max_size):
            reads.append(path)
            self.assertEqual(path.parent, self.base / "data" / "thumbs")
            return read_image(path, max_size)

        with (
            patch("media.read_image", side_effect=only_thumbnail),
            patch("faces.FaceEngine.copy_cached") as face_cache,
            patch("faces.FaceEngine.process") as face_infer,
        ):
            self.library = Catalogue(
                self.base / "data", MODELS, on_change=lambda *domains: events.append(domains)
            )
            state = self.finish()
            self.assertEqual(
                (
                    state["job"]["state"],
                    state["job"]["errors"],
                    state["job"]["done"],
                    state["job"]["total"],
                ),
                ("idle", 0, 3, 3),
                state,
            )
            face_cache.assert_not_called()
            face_infer.assert_not_called()
        self.assertEqual(len(reads), 2)
        self.assertTrue(any("tags" in e for e in events))
        self.assertEqual(self.call("people"), groups)
        self.assertEqual(self.call("photos", tag="football")["total"], 2)
        self.assertEqual(self.call("photos", query="foot")["total"], 2)
        match_id = self.call("photos", tag="Football")["items"][0]["id"]
        self.assertIn("Football", [t["name"] for t in self.call("photo", id=match_id)["tags"]])


if __name__ == "__main__":
    unittest.main()
