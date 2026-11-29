"""Exercise the release worker over its production pipe with disposable photos."""

import argparse
import hashlib
import json
import shutil
import subprocess
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

from PIL import Image
from pillow_heif import register_heif_opener


@contextmanager
def open_worker(worker, models, data):
    process = subprocess.Popen(
        [
            str(worker.resolve()),
            "--data-dir",
            str(data),
            "--models-dir",
            str(models.resolve()),
            "--events",
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
        encoding="utf-8",
    )
    sequence = 0

    def api(method, **params):
        nonlocal sequence
        sequence += 1
        process.stdin.write(json.dumps(dict(id=sequence, method=method, params=params)) + "\n")
        process.stdin.flush()
        for line in process.stdout:
            reply = json.loads(line)
            if reply.get("event") == "library-changed":
                continue
            assert reply["id"] == sequence and "error" not in reply, reply
            return reply["result"]
        raise RuntimeError(f"Worker exited while reading {method}")

    try:
        yield api
    finally:
        process.stdin.close()
        try:
            process.wait(15)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
            raise
        finally:
            process.stdout.close()
        assert process.returncode == 0, process.returncode


def wait_for_import(api, total):
    deadline = time.monotonic() + 100
    while time.monotonic() < deadline:
        status = api("status")
        if status["job"]["state"] == "error" or status["job"]["errors"]:
            raise AssertionError(status)
        if status["job"]["state"] == "idle" and status["total"] == total:
            return status
        time.sleep(0.2)
    raise AssertionError(f"Import did not complete: {status}")


def verify_named_person_across_imports(worker, models, fixtures):
    with tempfile.TemporaryDirectory(prefix="stillroom-repeat-person-") as temporary:
        # Resolve 8.3 short names such as RUNNER~1; the worker stores resolved paths.
        base = Path(temporary).resolve()
        first, second, data = base / "First album", base / "Second album", base / "Data"
        first.mkdir()
        second.mkdir()
        shutil.copy2(fixtures / "indoors.jpg", first / "indoors.jpg")
        with open_worker(worker, models, data) as api:
            api("import", path=str(first), mode="index")
            wait_for_import(api, 1)
            (person,) = api("people")
            assert person["count"] == 1 and not person["name"], person
            group_id, first_face_id = person["id"], person["faceId"]
            assert api("name_person", id=group_id, name="Jo")["id"] == group_id
            first_photo_id = api("photos", person=group_id)["items"][0]["id"]

        shutil.copy2(fixtures / "outdoors.jpg", second / "outdoors.jpg")
        shutil.copy2(fixtures / "beach.jpg", second / "beach.jpg")
        with open_worker(worker, models, data) as api:
            (persisted,) = api("people")
            assert persisted["id"] == group_id and persisted["name"] == "Jo", persisted
            api("import", path=str(second), mode="index")
            wait_for_import(api, 3)
            groups = api("people")
            assert len(groups) == 2, groups
            named = next(p for p in groups if p["id"] == group_id)
            other = next(p for p in groups if p["id"] != group_id)
            assert (
                named["name"] == "Jo" and named["count"] == 2 and named["faceId"] == first_face_id
            ), named
            assert other["name"] == "" and other["count"] == 1, other
            matches = {p["name"]: p["id"] for p in api("photos", person=group_id)["items"]}
            assert (
                set(matches) == {"indoors.jpg", "outdoors.jpg"}
                and matches["indoors.jpg"] == first_photo_id
            ), matches
            assert {p["photoId"] for p in api("person_faces", id=group_id)} == set(matches.values())
            assert [p["name"] for p in api("photos", person=other["id"])["items"]] == ["beach.jpg"]
            assert {p["id"] for p in api("photos", query="Jo")["items"]} == set(matches.values())
            print(
                "Frozen worker passed recognition across two separate imports and a restart: Jo kept "
                f"group {group_id} and original face {first_face_id}; indoors.jpg and outdoors.jpg "
                f"matched Jo, beach.jpg stayed in separate unnamed group {other['id']}."
            )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("worker", type=Path)
    parser.add_argument("models", type=Path)
    args = parser.parse_args()
    register_heif_opener()
    project = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory(prefix="stillroom-codecs-") as temporary:
        # Resolve 8.3 short names such as RUNNER~1; the worker stores resolved paths.
        base = Path(temporary).resolve()
        source, destination, data = (base / name for name in ("Source été", "Library", "Data"))
        source.mkdir()
        destination.mkdir()
        picture = project / "tests" / "fixtures" / "faces" / "indoors.jpg"
        with Image.open(picture) as photo:
            photo = photo.convert("RGB")
            exif = Image.Exif()
            exif[36867] = "2019:07:04 13:20:00"
            photo.save(source / "café.jpg", quality=95, exif=exif)
            for ext in ("png", "webp", "tiff", "bmp", "gif", "heic"):
                photo.save(
                    source / ("image." + ext), format="HEIF" if ext == "heic" else ext.upper()
                )
        shutil.copy2(source / "café.jpg", source / "copy.jpg")
        originals = {p.name: hashlib.sha256(p.read_bytes()).digest() for p in source.iterdir()}
        with open_worker(args.worker, args.models, data) as api:
            assert api("status")["total"] == 0
            api("import", path=str(source), destination=str(destination), mode="copy")
            status = wait_for_import(api, 8)
            assert len(originals) == status["total"] == 8, status
            records = api("photos")["items"]
            for item in records:
                path = Path(item["path"])
                assert path.is_relative_to(destination) and path.is_file()
                assert hashlib.sha256(path.read_bytes()).digest() == originals[path.name]
                assert (data / "thumbs" / f"{item['id']}.jpg").is_file()
                api("photo", id=item["id"])
                assert (data / "previews" / f"{item['id']}.jpg").is_file()
            target = destination / "2019" / "07" / "04" / "café.jpg"
            assert target.exists() and api("photos", query="café")["total"] == 1
            assert api("duplicates", kind="exact")["total"] == 1
            assert api("duplicates", kind="similar")["total"] >= 1
            assert api("people")
            labels = api("tags")
            assert labels and all(label["count"] > 0 for label in labels), labels
            assert api("photos", tag=labels[0]["name"])["total"] == labels[0]["count"]
            assert originals == {
                p.name: hashlib.sha256(p.read_bytes()).digest() for p in source.iterdir()
            }
            print(
                "Frozen worker passed seven formats, UTF-8 paths, EXIF date folders, verified copy, previews, exact/similar pairs, face inference and automatic tag filtering."
            )
    verify_named_person_across_imports(
        args.worker, args.models, project / "tests" / "fixtures" / "faces"
    )


if __name__ == "__main__":
    main()
