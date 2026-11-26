"""Construct disposable photographs for the installed desktop smoke test."""
import json
import shutil
import sys
from pathlib import Path

from PIL import Image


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
        shutil.copyfile(destination / "Village life" / (name + ".jpg"), copies / (name + "-extra.jpg"))
    with Image.open(destination / "Coastal walks/coast.jpg") as image:
        export_date = image.getexif()
        export_date[306] = export_date[36867] = "2025:09:11 10:20:00"
        image.resize((239, 212), Image.Resampling.LANCZOS).save(
            copies / "coast-small.jpg", quality=81, exif=export_date)
    print(json.dumps({"total": len(list(destination.rglob("*.jpg")))}))


if __name__ == "__main__":
    main(sys.argv[1])
