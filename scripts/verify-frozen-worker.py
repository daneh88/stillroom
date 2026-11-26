"""Exercise the release worker over its production pipe with disposable photos."""
import argparse
import hashlib
import json
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from PIL import Image
from pillow_heif import register_heif_opener


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("worker", type=Path)
    parser.add_argument("models", type=Path)
    args = parser.parse_args()
    register_heif_opener()
    project = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory(prefix="stillroom-codecs-") as temporary:
        base = Path(temporary)
        source, destination, data = (base/name for name in ("Source été","Library","Data"))
        source.mkdir()
        destination.mkdir()
        picture = project/"tests"/"fixtures"/"faces"/"indoors.jpg"
        with Image.open(picture) as photo:
            photo = photo.convert("RGB")
            exif = Image.Exif()
            exif[36867] = "2019:07:04 13:20:00"
            photo.save(source/"café.jpg", quality=95, exif=exif)
            for ext in ("png","webp","tiff","bmp","gif","heic"):
                photo.save(source/("image."+ext), format="HEIF" if ext=="heic" else ext.upper())
        shutil.copy2(source/"café.jpg",source/"copy.jpg")
        originals = {p.name:hashlib.sha256(p.read_bytes()).digest() for p in source.iterdir()}
        process = subprocess.Popen([str(args.worker.resolve()),"--data-dir",str(data),"--models-dir",str(args.models.resolve())],
                                   stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True,encoding="utf-8")
        sequence = 0

        def api(method, **params):
            nonlocal sequence
            sequence += 1
            process.stdin.write(json.dumps(dict(id=sequence,method=method,params=params))+"\n")
            process.stdin.flush()
            reply = json.loads(process.stdout.readline())
            assert reply["id"] == sequence and "error" not in reply, reply
            return reply["result"]

        try:
            assert api("status")["total"]==0
            api("import",path=str(source),destination=str(destination),mode="copy")
            deadline = time.monotonic()+100
            while time.monotonic()<deadline:
                status = api("status")
                if status["job"]["state"] in ("idle","error"):
                    break
                time.sleep(.2)
            assert status["job"]["state"]=="idle" and not status["job"]["errors"], status
            assert len(originals)==status["total"]==8, status
            records=api("photos")["items"]
            for item in records:
                path=Path(item["path"])
                assert path.is_relative_to(destination) and path.is_file()
                assert hashlib.sha256(path.read_bytes()).digest()==originals[path.name]
                assert (data/"thumbs"/f"{item['id']}.jpg").is_file()
                api("photo",id=item["id"])
                assert (data/"previews"/f"{item['id']}.jpg").is_file()
            target=destination/"2019"/"07"/"04"/"café.jpg"
            assert target.exists() and api("photos",query="café")["total"]==1
            assert api("duplicates",kind="exact")["total"]==1
            assert api("duplicates",kind="similar")["total"]>=1
            assert api("people")
            assert originals=={p.name:hashlib.sha256(p.read_bytes()).digest() for p in source.iterdir()}
            print("Frozen worker passed JPEG, PNG, WebP, TIFF, BMP, GIF and HEIC; UTF-8 paths, EXIF date folders, verified copy, previews, exact/similar pairs and face inference.")
        finally:
            process.stdin.close()
            try:
                process.wait(15)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
            process.stdout.close()


if __name__=="__main__":
    main()
