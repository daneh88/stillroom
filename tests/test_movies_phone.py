"""Disposable import, playback lookup, pairing and phone transfer checks."""

from contextlib import closing
import os
from pathlib import Path
import shutil
import socket
import struct
import sys
import tempfile
import time
import unittest
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
from unittest.mock import patch
from zipfile import ZipFile

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "engine"))
from catalogue import Catalogue, connect
import phone_transfer
import video_media

MOVIES = ROOT / "tests/fixtures/movies"
STILL = ROOT / "tests/fixtures/faces/indoors.jpg"
CID = b"CDBE9D14-0F0B-429B-8DCA-B7751E729182"


class MovieTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.folder = root / "media"
        self.folder.mkdir()
        self.app = Catalogue(root / "catalogue", ROOT / "engine/models")
        self.addCleanup(self.app.close)

    def ingest(self):
        self.app.request("import", {"mode": "index", "path": str(self.folder)})
        self.finish()

    def finish(self):
        for _ in range(600):
            job = self.app.request("status", {})["job"]
            if job["state"] == "idle":
                self.assertEqual(job["errors"], 0, job)
                return
            time.sleep(0.05)
        self.fail("Import did not finish")

    def photos(self):
        return {p["name"]: p for p in self.app.request("photos", {})["items"]}

    def test_pair_by_content_identifier_and_keep_unrelated_movie(self):
        note = (
            b"Apple iOS\0\0\1MM" + struct.pack(">HHHII", 1, 17, 2, 37, 32) + b"\0" * 4 + CID + b"\0"
        )
        with Image.open(STILL) as image:
            exif = Image.Exif()
            exif[34665] = {37500: note}
            image.save(self.folder / "renamed.jpg", exif=exif)
        with Image.open(self.folder / "renamed.jpg") as img:
            self.assertEqual(video_media.still_identifier(img), CID.decode().lower())
        shutil.copyfile(MOVIES / "paired.mov", self.folder / "clip.mov")
        shutil.copyfile(MOVIES / "short.mp4", self.folder / "renamed.mp4")
        self.ingest()
        photos = self.photos()
        self.assertEqual(set(photos), {"renamed.jpg", "renamed.mp4"})
        still = photos["renamed.jpg"]["id"]
        detail = self.app.request("photo", {"id": still})
        self.assertNotEqual(still, detail["videoId"])
        self.assertEqual(detail["duration"], 2)
        self.assertEqual(
            Path(self.app.request("video_source", {"id": detail["videoId"]})["path"]).name,
            "clip.mov",
        )
        with self.assertRaises(ValueError):
            self.app.request("video_source", {"id": still})
        with closing(connect(self.app.database)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM face_scans").fetchone()[0], 1)
        self.assertEqual(self.app.request("status", {})["total"], 2)
        # A plain copy of the still can be recycled. Its paired original has
        # a distinct motion asset even though the two images are byte-identical.
        duplicate_folder = self.folder.parent / "copies"
        duplicate_folder.mkdir()
        shutil.copyfile(self.folder / "renamed.jpg", duplicate_folder / "copy.jpg")
        self.app.request("import", {"mode": "index", "path": str(duplicate_folder)})
        self.finish()
        plan = self.app.request("bulk_exact_preview", {})
        self.assertEqual(plan["count"], 1)
        self.assertEqual(plan["protected"], 1)
        self.assertEqual(plan["samples"][0]["keeper"]["id"], still)
        self.assertEqual(plan["samples"][0]["remove"]["name"], "copy.jpg")
        # The motion original is independently recoverable when the still is moved.
        (self.folder / "renamed.jpg").unlink()
        self.ingest()
        self.assertEqual(set(self.photos()), {"clip.mov", "renamed.mp4", "copy.jpg"})

    def test_movie_only_and_poster(self):
        shutil.copyfile(MOVIES / "short.mp4", self.folder / "short.mp4")
        self.ingest()
        movie = self.photos()["short.mp4"]
        self.assertIsNone(self.app.engine)
        self.assertEqual(movie["format"], "MP4")
        self.assertEqual((movie["width"], movie["height"]), (160, 96))
        self.assertEqual(self.app.request("photo", {"id": movie["id"]})["videoId"], movie["id"])
        with Image.open(self.app.data / "thumbs" / f"{movie['id']}.jpg") as image:
            self.assertGreater(image.width, 0)
        # A changed or redirected original cannot be streamed through a stale ID.
        with (self.folder / "short.mp4").open("ab") as file:
            file.write(b"changed")
        with self.assertRaises(ValueError):
            self.app.request("video_source", {"id": movie["id"]})

    def test_date_album_and_two_same_named_live_exports(self):
        source_stills = [STILL, STILL.with_name("beach.jpg")]
        source_movie = (MOVIES / "paired.mov").read_bytes()
        expected = {}
        for index, original in enumerate(source_stills):
            folder = self.folder / f"phone {index}"
            folder.mkdir()
            shutil.copyfile(original, folder / "IMG_0001.jpg")
            movie = source_movie.replace(CID, CID[:-1] + str(index).encode())
            (folder / "IMG_0001.mov").write_bytes(movie)
            expected[original.read_bytes()] = movie
        self.ingest()
        aid = self.app.request("create_album", {"name": "All years", "dateFrom": "2000-01-01"})[
            "id"
        ]
        self.assertEqual(self.app.request("photos", {"album": aid})["total"], 2)
        self.assertEqual(self.app.request("albums", {})[0]["count"], 2)
        target = self.folder.parent / "Export"
        target.mkdir()
        for fmt in ("folder", "zip"):
            self.app.request("album_export", {"id": aid, "destination": str(target), "format": fmt})
            self.app.transfers.thread.join(15)
            result = self.app.request("storage_status", {})
            self.assertEqual(result["state"], "done", result)
            self.assertEqual(result["count"], 4)
            folder = Path(result["path"])
            if fmt == "zip":
                extract = target / "Unpacked"
                with ZipFile(folder) as archive:
                    archive.extractall(extract)
                folder = extract
            stills = list(folder.glob("*.jpg"))
            self.assertEqual(len(stills), 2)
            self.assertEqual(len(list(folder.glob("*.mov"))), 2)
            for still in stills:
                self.assertEqual(
                    still.with_suffix(".mov").read_bytes(), expected[still.read_bytes()]
                )
        # Reopening the portable files must retain their pairing when the still
        # only carries a matching filename, as happens in some phone exports.
        self.app.request("import", {"mode": "index", "path": str(folder)})
        self.finish()
        imported = self.app.request("photos", {"folder": str(folder)})["items"]
        self.assertEqual(len(imported), 2)
        for item in imported:
            clip = self.app.request("photo", {"id": item["id"]})["videoId"]
            video = Path(self.app.request("video_source", {"id": clip})["path"])
            self.assertEqual(video.read_bytes(), expected[Path(item["path"]).read_bytes()])

    def test_isolated_phone_upload(self):
        with patch.dict(os.environ, STILLROOM_PHONE_LOOPBACK="1"):
            session = self.app.request("phone_start", {"path": str(self.folder)})
        url = session["urls"][0]

        def upload(name, code, data):
            req = Request(
                url + "/receive?name=" + name, data=data, headers={"X-Stillroom-Code": code}
            )
            with urlopen(req, timeout=8) as response:
                return response.status

        with urlopen(url, timeout=5) as response:
            self.assertIn("Send to Stillroom", response.read().decode())
        payload = STILL.read_bytes()
        with self.assertRaises(HTTPError) as invalid:
            upload("photo.jpg", "wrong", payload)
        self.assertEqual(invalid.exception.code, 403)
        with self.assertRaises(HTTPError):
            upload("..%2Fother.jpg", session["code"], payload)
        with self.assertRaises(HTTPError):
            upload("invalid.jpg", session["code"], b"invalid")
        for _ in range(2):
            self.assertEqual(upload("photo.jpg", session["code"], payload), 201)
        self.assertEqual(self.app.request("phone_status", {})["received"], 2)
        self.finish()
        self.assertEqual(set(self.photos()), {"photo.jpg", "photo (2).jpg"})
        self.assertEqual((self.folder / "photo.jpg").read_bytes(), payload)
        self.assertEqual(list(self.folder.glob("*.part")), [])
        self.assertFalse(self.app.request("phone_stop", {})["active"])
        with self.assertRaises((URLError, ConnectionError)):
            upload("photo.jpg", session["code"], payload)

    def test_phone_server_drops_idle_connections(self):
        # A device on the network must not hold worker threads open by never sending a request.
        # The real limit is checked here; the connection below uses a shorter one to stay fast.
        self.assertIsNotNone(phone_transfer.UploadHandler.timeout)
        self.assertLessEqual(phone_transfer.UploadHandler.timeout, 60)
        with (
            patch.dict(os.environ, STILLROOM_PHONE_LOOPBACK="1"),
            patch.object(phone_transfer.UploadHandler, "timeout", 0.5),
        ):
            session = self.app.request("phone_start", {"path": str(self.folder)})
            self.addCleanup(self.app.request, "phone_stop", {})
            host, port = urlsplit(session["urls"][0]).netloc.split(":")
            with socket.create_connection((host, int(port)), timeout=5) as idle:
                started = time.monotonic()
                self.assertEqual(idle.recv(1), b"")
            self.assertLess(time.monotonic() - started, 4)


if __name__ == "__main__":
    unittest.main()
