"""Construct disposable photographs for the installed desktop smoke test."""

import json
import shutil
import sys
from pathlib import Path

from PIL import Image, ImageEnhance, ImageOps


def make_face_review(destination):
    """Build a borderline pair and a later portrait from the synthetic fixtures.

    The real face encoder puts both uncertain portraits closer to each other
    than to the original. The later variant is only an automatic match once
    the sharper of these two examples has been confirmed.
    """
    portraits = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "faces"
    destination = Path(destination)
    first, review, interim, later = (
        destination / name for name in ("First", "Review", "Interim", "Later")
    )
    for folder in (first, review, interim, later):
        folder.mkdir(parents=True, exist_ok=False)
    shutil.copyfile(portraits / "indoors.jpg", first / "named-portrait.jpg")
    shutil.copyfile(portraits / "outdoors.jpg", interim / "outdoor-portrait.jpg")
    with Image.open(portraits / "outdoors.jpg") as source:
        mirrored = ImageOps.mirror(source.convert("RGB"))
        for path, side, angle, contrast in (
            (review / "small-print.jpg", 80, 15, 1),
            (review / "faded-print.jpg", 100, 25, 0.55),
            (later / "later-print.jpg", 80, 25, 1),
        ):
            photo = mirrored.resize((side, side)).rotate(
                angle, Image.Resampling.BICUBIC, fillcolor=(153, 156, 129)
            )
            ImageEnhance.Contrast(photo).enhance(contrast).save(path, quality=88)


def make_ambiguous_faces(destination):
    """Two identical reference portraits deliberately tie for every candidate."""
    portraits = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "faces"
    first, pair, later = (Path(destination) / folder for folder in ("References", "Pair", "Later"))
    for folder in (first, pair, later):
        folder.mkdir(parents=True)
    for name in ("first-reference.jpg", "second-reference.jpg"):
        shutil.copyfile(portraits / "indoors.jpg", first / name)
    canvas = Image.new("RGB", (640, 320))
    for i, name in enumerate(("indoors.jpg", "outdoors.jpg")):
        with Image.open(portraits / name) as portrait:
            canvas.paste(portrait.convert("RGB").resize((320, 320)), (i * 320, 0))
    canvas.save(pair / "two-faces.jpg", quality=94)
    shutil.copyfile(portraits / "outdoors.jpg", later / "another-frame.jpg")


def make_supported_review(destination):
    """Give the desktop test a reproducible borderline score and three distinct references."""
    from contextlib import closing
    import numpy as np

    project = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(project / "engine"))
    from catalogue import Catalogue, connect
    import media

    destination = Path(destination)
    data = destination / "Catalogue"
    library = Catalogue(data, project / "engine" / "models")
    library.close()
    portraits = project / "tests" / "fixtures"
    examples = (
        (portraits / "faces/indoors.jpg", 0.51),
        (portraits / "faces/outdoors.jpg", 0.50),
        (portraits / "faces/beach.jpg", 0.48),
        (portraits / "scenes/jo.webp", 1.0),
    )
    with closing(connect(data / "catalogue.sqlite3")) as db, db:
        db.execute("INSERT INTO people(id,name) VALUES(1,'Alex'),(2,'')")
        for photo_id, (source, score) in enumerate(examples, 1):
            path = destination / ("review.jpg" if photo_id == 4 else f"reference-{photo_id}.jpg")
            with Image.open(source) as picture:
                picture.convert("RGB").save(path, quality=91)
            size, mtime = media.signature(path)
            width, height, captured, fmt, thumb, phash, *_ = media.inspect_photo(
                path, path.stat().st_mtime
            )
            digest = media.file_hash(path)
            db.execute(
                """INSERT INTO photos(id,path,path_key,folder,folder_key,name,captured,hash,phash,width,height,bytes,mtime,format)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    photo_id,
                    str(path),
                    media.key(path),
                    str(destination),
                    media.key(destination),
                    path.name,
                    captured,
                    digest,
                    phash,
                    width,
                    height,
                    size,
                    mtime,
                    fmt,
                ),
            )
            vector = np.zeros(128, dtype="<f4")
            vector[0], vector[photo_id] = score, (1 - score * score) ** 0.5
            db.execute(
                """INSERT INTO faces(id,photo_id,person_id,embedding,x,y,w,h)
                VALUES(?,?,?,?,0,0,1,1)""",
                (photo_id, photo_id, 1 if photo_id < 4 else 2, vector.tobytes()),
            )
            if photo_id < 4:
                db.execute("INSERT INTO face_examples VALUES(?,'confirmed')", (photo_id,))
            db.execute("INSERT INTO face_scans VALUES(?,?)", (photo_id, digest))
            media.atomic_jpeg(thumb, data / "thumbs" / f"{photo_id}.jpg", 85)
            media.atomic_jpeg(thumb, data / "faces" / f"{photo_id}.jpg", 85)


def main(destination):
    source = Path(__file__).resolve().parents[1] / "tests" / "fixtures"
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=False)
    scenes = {
        "Coastal walks": (14, ["coast", "lane", "dunes", "sailing", "dog", "fern"]),
        "Village life": (13, ["cafe", "harbour", "market", "flowers", "dinner", "fields"]),
        "People": (12, ["indoors", "outdoors", "beach", "sam", "ada", "jo"]),
    }
    for folder, (day, photos) in scenes.items():
        album = destination / folder
        album.mkdir()
        for i, name in enumerate(photos):
            path = source / "scenes" / (name + ".webp")
            if not path.exists():
                path = source / "faces" / (name + ".jpg")
            with Image.open(path) as image:
                stamp = f"2025:09:{day:02d} {18-i:02d}:15:00"
                exif = Image.Exif()
                exif[306] = exif[36867] = stamp
                image.convert("RGB").save(album / (name + ".jpg"), quality=94, exif=exif)
    copies = destination / "Shared copies"
    copies.mkdir()
    for name in ("harbour", "fields"):
        shutil.copyfile(
            destination / "Village life" / (name + ".jpg"), copies / (name + "-extra.jpg")
        )
    with Image.open(destination / "Coastal walks/coast.jpg") as image:
        export_date = image.getexif()
        export_date[306] = export_date[36867] = "2025:09:11 10:20:00"
        image.resize((239, 212), Image.Resampling.LANCZOS).save(
            copies / "coast-small.jpg", quality=81, exif=export_date
        )
    print(json.dumps({"total": len(list(destination.rglob("*.jpg")))}))


if __name__ == "__main__":
    if sys.argv[1] == "--face-review":
        make_face_review(sys.argv[2])
    elif sys.argv[1] == "--ambiguous-faces":
        make_ambiguous_faces(sys.argv[2])
    elif sys.argv[1] == "--supported-review":
        make_supported_review(sys.argv[2])
    else:
        main(sys.argv[1])
