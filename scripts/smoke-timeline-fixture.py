import datetime
import io
from pathlib import Path
import sys
from contextlib import closing

from PIL import Image
import numpy as np

project = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(project / "engine"))
from catalogue import Catalogue, connect
import media, tags

scratch = Path(sys.argv[1])
data = scratch / "Catalogue"
lib = Catalogue(data, project / "engine/models")
lib.close()
family = scratch / "Camera"
family.mkdir()
for i in range(1, 3):
    pic = Image.new("RGB", (112, 100), (50 * i, 102, 180))
    exif = Image.Exif()
    exif[36867] = f"1986:02:0{i} 10:10:00"
    pic.save(family / f"fresh-{i}.jpg", exif=exif)
samples = []
for sample in sorted((project / "tests/fixtures/scenes").glob("*.webp")):
    with Image.open(sample) as image:
        image.thumbnail((256, 200))
        with io.BytesIO() as out:
            image.convert("RGB").save(out, "JPEG", quality=78)
            samples.append(out.getvalue())
with closing(connect(data / "catalogue.sqlite3")) as db, db:
    for i in range(1, 1401):
        capture = datetime.datetime(1990, 1, 1) + datetime.timedelta(days=i * 8)
        if i in (10, 11):
            capture = datetime.datetime(2024, 7, 5, 10, 3, i)
        filename = f"frame-{i:04d}.jpg"
        path = scratch / filename
        primary = samples[i % len(samples)]
        path.write_bytes(primary)
        size, mtime = media.signature(path)
        db.execute(
            """INSERT INTO photos(id,path,path_key,folder,folder_key,name,captured,hash,width,height,bytes,mtime,format)
            VALUES(?,?,?,?,?,?,?,?,600,450,?,?,'jpeg')""",
            (
                i,
                str(path),
                media.key(path),
                str(scratch),
                media.key(scratch),
                filename,
                capture.isoformat(),
                str(i),
                size,
                mtime,
            ),
        )
        (data / "thumbs" / f"{i}.jpg").write_bytes(primary)
    db.execute("INSERT INTO similar VALUES(10,11)")
    db.executemany("INSERT INTO people(id,name) VALUES(?,?)", [(1, "River"), (2, "Alex")])
    for pid, fid in ((1, 10), (2, 10), (1, 11)):
        db.execute(
            "INSERT INTO faces(photo_id,person_id,embedding,x,y,w,h) VALUES(?,?,?,.1,.1,.3,.3)",
            (fid, pid, np.eye(1, 128, dtype="float32").tobytes()),
        )
    for fid in (10, 11):
        db.execute("INSERT INTO tag_scans VALUES(?,?)", (str(fid), tags.MODEL_VERSION))
        db.execute("INSERT INTO photo_tags VALUES(?,'Beach',0,.8)", (str(fid),))
