"""Offline face detection, matching, and user-curated People groups."""

import hashlib
import os
import shutil
import unicodedata
from uuid import uuid4
from pathlib import Path
from threading import Lock

import numpy as np
from PIL import Image

from media import atomic_jpeg
import face_matching
import people_review
from face_matching import MIN_SIMILARITY, find_suggestions, review_suggestion


DETECTOR = "face_detection_yunet_2023mar.onnx"
RECOGNISER = "face_recognition_sface_2021dec.onnx"
MODEL_DIGESTS = {
    DETECTOR: "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4",
    RECOGNISER: "0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79",
}


def init_schema(db):
    statements = (
        "CREATE TABLE IF NOT EXISTS people (id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "name TEXT NOT NULL DEFAULT '')",
        "CREATE TABLE IF NOT EXISTS faces (id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "photo_id INTEGER NOT NULL REFERENCES photos(id) ON DELETE CASCADE, "
        "person_id INTEGER NOT NULL REFERENCES people(id), embedding BLOB NOT NULL, "
        "x REAL NOT NULL, y REAL NOT NULL, w REAL NOT NULL, h REAL NOT NULL)",
        "CREATE INDEX IF NOT EXISTS faces_photo ON faces(photo_id)",
        "CREATE INDEX IF NOT EXISTS faces_person_id ON faces(person_id, id)",
        "CREATE TABLE IF NOT EXISTS person_covers ("
        "person_id INTEGER PRIMARY KEY REFERENCES people(id) ON DELETE CASCADE, "
        "face_id INTEGER NOT NULL UNIQUE REFERENCES faces(id) ON DELETE CASCADE)",
        "CREATE TRIGGER IF NOT EXISTS clear_reassigned_cover AFTER UPDATE OF person_id ON faces "
        "WHEN OLD.person_id<>NEW.person_id BEGIN "
        "DELETE FROM person_covers WHERE face_id=OLD.id AND person_id=OLD.person_id; END",
        "CREATE TABLE IF NOT EXISTS face_scans (photo_id INTEGER PRIMARY KEY "
        "REFERENCES photos(id) ON DELETE CASCADE, content_hash TEXT NOT NULL)",
        "CREATE INDEX IF NOT EXISTS face_scans_hash ON face_scans(content_hash,photo_id)",
    )
    for statement in statements:
        db.execute(statement)
    people_review.init_schema(db)
    face_matching.init_schema(db)


def _new_person(db):
    return db.execute("INSERT INTO people DEFAULT VALUES").lastrowid


def _unit_vector(feature):
    vector = np.asarray(feature, dtype="<f4").reshape(-1)
    length = np.linalg.norm(vector)
    if not np.isfinite(length) or length <= 0:
        raise ValueError("Face recognition produced an invalid feature vector.")
    return vector / length


def _overlap(a, b):
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    width = max(0, min(ax + aw, bx + bw) - max(ax, bx))
    height = max(0, min(ay + ah, by + bh) - max(ay, by))
    intersection = width * height
    return intersection / max(1e-12, aw * ah + bw * bh - intersection)


CROP_SIZE = 640


class FaceEngine:
    def __init__(self, models_dir, data_dir):
        self.models_dir = Path(models_dir)
        self.crop_dir = Path(data_dir) / "faces"
        self.crop_dir.mkdir(parents=True, exist_ok=True)
        # Crops for face rows created in the open transaction. The scanner
        # removes them if that transaction rolls back.
        self.new_crops = []
        self.detector = None
        self.recogniser = None
        self.lock = Lock()
        self.profile_revision = None
        self.profiles = None

    def named_profiles(self, db):
        revision = db.execute("SELECT revision FROM face_profile_state WHERE id=1").fetchone()[0]
        if revision != self.profile_revision:
            self.profiles = face_matching.NamedProfiles(db)
            self.profile_revision = revision
        return self.profiles

    def _load_models(self):
        if self.recogniser is not None:
            return
        import cv2

        for filename, expected in MODEL_DIGESTS.items():
            path = self.models_dir / filename
            if not path.is_file():
                raise FileNotFoundError(f"Bundled face model is missing: {filename}.")
            with path.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
            if digest != expected:
                raise ValueError(f"Bundled face model failed its integrity check: {filename}.")
        cv2.setNumThreads(min(4, os.cpu_count() or 1))
        self.detector = cv2.FaceDetectorYN.create(
            str(self.models_dir / DETECTOR), "", (320, 320), 0.85, 0.3, 5000
        )
        self.recogniser = cv2.FaceRecognizerSF.create(str(self.models_dir / RECOGNISER), "")

    def _locate(self, bgr, longest_edge):
        import cv2

        height, width = bgr.shape[:2]
        scale = min(1.0, longest_edge / max(height, width))
        size = (max(1, round(width * scale)), max(1, round(height * scale)))
        preview = cv2.resize(bgr, size, interpolation=cv2.INTER_AREA) if scale < 1 else bgr
        self.detector.setInputSize(size)
        _, detections = self.detector.detect(preview)
        if detections is None:
            return []
        detections[:, 0:14:2] *= width / size[0]
        detections[:, 1:14:2] *= height / size[1]
        return list(detections)

    def _detect(self, image):
        import cv2

        self._load_models()
        if min(image.size) < 12:
            return []
        pixels = np.asarray(image if image.mode == "RGB" else image.convert("RGB"))
        bgr = cv2.cvtColor(pixels, cv2.COLOR_RGB2BGR)
        height, width = bgr.shape[:2]
        detections = self._locate(bgr, 1280)
        # YuNet detects faces within a limited pixel-size range. A smaller view
        # recovers large foreground faces; the original pass retains distant faces.
        if max(width, height) >= 768:
            overview = self._locate(bgr, 448)
            for face in overview:
                if not any(_overlap(face[:4], old[:4]) > 0.4 for old in detections):
                    detections.append(face)
        result = []
        for face in detections:
            x, y, w, h = map(float, face[:4])
            if min(w, h) < 12:
                continue
            aligned = self.recogniser.alignCrop(bgr, face)
            embedding = _unit_vector(self.recogniser.feature(aligned))
            box = (x / width, y / height, w / width, h / height)
            result.append((box, embedding))
        return result

    def discard_new_crops(self):
        for path in self.new_crops:
            path.unlink(missing_ok=True)
        self.new_crops.clear()

    def _write_crop(self, image, box, face_id):
        x, y, w, h = box
        width, height = image.size
        centre_x, centre_y = (x + w / 2) * width, (y + h / 2) * height
        side = min(width, height, max(1, round(max(w * width, h * height) * 1.4)))
        left = max(0, min(width - side, round(centre_x - side / 2)))
        top = max(0, min(height - side, round(centre_y - side / 2)))
        crop = image.crop((left, top, left + side, top + side)).convert("RGB")
        crop.thumbnail((CROP_SIZE, CROP_SIZE), Image.Resampling.LANCZOS)
        atomic_jpeg(crop, self.crop_dir / f"{face_id}.jpg", quality=88)

    def copy_cached(self, db, photo_id, content_hash):
        """Reuse an exact copy's detections and crop files without decoding either image."""
        previous = db.execute(
            "SELECT content_hash FROM face_scans WHERE photo_id=?", (photo_id,)
        ).fetchone()
        if previous and previous[0] == content_hash:
            return True
        if db.execute("SELECT 1 FROM faces WHERE photo_id=? LIMIT 1", (photo_id,)).fetchone():
            # Reconcile existing ids and manually separated groups through process().
            return False
        peer = db.execute(
            "SELECT photo_id FROM face_scans WHERE content_hash=? AND photo_id<>? "
            "ORDER BY photo_id LIMIT 1",
            (content_hash, photo_id),
        ).fetchone()
        if not peer:
            return False
        rows = db.execute(
            "SELECT id,person_id,embedding,x,y,w,h FROM faces WHERE photo_id=? AND length(embedding)>0 ORDER BY id",
            (peer[0],),
        ).fetchall()
        if any(not (self.crop_dir / f"{row[0]}.jpg").is_file() for row in rows):
            return False
        used_people = face_matching.people_excluded_from_photo(db, content_hash)
        for row in rows:
            owner, denied = face_matching.copy_assignment(db, content_hash, row, used_people)
            person_id = owner or _new_person(db)
            used_people.add(person_id)
            face_id = db.execute(
                "INSERT INTO faces(photo_id,person_id,embedding,x,y,w,h) " "VALUES(?,?,?,?,?,?,?)",
                (photo_id, person_id, *row[2:]),
            ).lastrowid
            db.executemany(
                "INSERT INTO face_dismissals VALUES(?,?)", ((pid, face_id) for pid in denied)
            )
            source = self.crop_dir / f"{row[0]}.jpg"
            staged = self.crop_dir / (uuid4().hex + ".tmp")
            try:
                try:
                    os.link(source, staged)
                except OSError:
                    shutil.copyfile(source, staged)
                os.replace(staged, self.crop_dir / f"{face_id}.jpg")
                self.new_crops.append(self.crop_dir / f"{face_id}.jpg")
            finally:
                staged.unlink(missing_ok=True)
        db.execute(
            "INSERT INTO face_scans(photo_id,content_hash) VALUES(?,?) "
            "ON CONFLICT(photo_id) DO UPDATE SET content_hash=excluded.content_hash",
            (photo_id, content_hash),
        )
        return True

    def process(self, db, photo_id, oriented_image, content_hash):
        """Process an upright Pillow image. The caller owns the SQL transaction."""
        scanned = db.execute(
            "SELECT content_hash FROM face_scans WHERE photo_id = ?", (photo_id,)
        ).fetchone()
        if scanned and scanned[0] == content_hash:
            return
        with self.lock:
            detections = self._detect(oriented_image)
        previous = list(
            db.execute(
                "SELECT id, person_id, embedding, x, y, w, h FROM faces WHERE photo_id=? AND length(embedding)>0",
                (photo_id,),
            )
        )
        manual = list(
            db.execute(
                "SELECT person_id,x,y,w,h FROM faces WHERE photo_id=? AND length(embedding)=0",
                (photo_id,),
            )
        )
        detections = [
            (box, vector)
            for box, vector in detections
            if not any(_overlap(box, r[1:]) > 0.35 for r in manual)
        ]
        # Retain the exact face id and manual decisions if metadata/re-encoding
        # changed the file bytes but the same face still occupies the same area.
        retained = {}
        for index, (box, vector) in enumerate(detections):
            candidates = [
                (float(np.frombuffer(row[2], dtype="<f4") @ vector), i)
                for i, row in enumerate(previous)
                if _overlap(box, row[3:7]) >= 0.35
            ]
            if candidates:
                score, i = max(candidates)
                if score >= MIN_SIMILARITY:
                    retained[index] = previous.pop(i)
        for old_face in previous:
            db.execute("DELETE FROM faces WHERE id = ?", (old_face[0],))
        used_people = {row[1] for row in retained.values()} | {r[0] for r in manual}
        if len(retained) < len(detections):
            named = self.named_profiles(db)
            unnamed = face_matching.unnamed_representatives(db, photo_id)
            used_people.update(face_matching.people_excluded_from_photo(db, content_hash))
        for index, (box, vector) in enumerate(detections):
            if index in retained:
                face_id = retained[index][0]
                db.execute(
                    "UPDATE faces SET embedding=?, x=?, y=?, w=?, h=? WHERE id=?",
                    (vector.tobytes(), *box, face_id),
                )
            else:
                person_id = face_matching.match_import(
                    db, vector, named, unnamed, used_people, photo_id
                ) or _new_person(db)
                used_people.add(person_id)
                face_id = db.execute(
                    "INSERT INTO faces(photo_id,person_id,embedding,x,y,w,h) VALUES(?,?,?,?,?,?,?)",
                    (photo_id, person_id, vector.tobytes(), *box),
                ).lastrowid
                self.new_crops.append(self.crop_dir / f"{face_id}.jpg")
            self._write_crop(oriented_image, box, face_id)
        # Named people keep their identity, albums and history after losing
        # their last face; only empty unnamed groups are removed.
        db.executemany(
            "DELETE FROM people WHERE id=? AND name='' AND NOT EXISTS "
            "(SELECT 1 FROM faces WHERE person_id=people.id)",
            [(row[1],) for row in previous],
        )
        db.execute(
            "INSERT INTO face_scans(photo_id,content_hash) VALUES(?,?) "
            "ON CONFLICT(photo_id) DO UPDATE SET content_hash=excluded.content_hash",
            (photo_id, content_hash),
        )


def people(db, *, hidden=False):
    rows = db.execute(
        f"""
        SELECT p.id, p.name, COALESCE(MAX(CASE WHEN f.id=c.face_id THEN f.id END),MIN(f.id)),
               c.face_id, count(DISTINCT f.photo_id) FROM people p
        JOIN unignored_faces f ON f.person_id=p.id JOIN photos ph ON ph.id=f.photo_id
        LEFT JOIN person_covers c ON c.person_id=p.id
        WHERE ph.available=1 AND {face_matching.CURRENT_FACE_SCAN}
        AND EXISTS(SELECT 1 FROM hidden_people h WHERE h.person_id=p.id)=? GROUP BY p.id
        ORDER BY count(DISTINCT f.photo_id) DESC, p.id
    """,
        (int(hidden),),
    )
    return [
        dict(id=person_id, name=name, faceId=face_id, coverFaceId=cover, count=count)
        for person_id, name, face_id, cover, count in rows
    ]


def person_faces(db, person_id):
    rows = db.execute(
        "SELECT f.id,f.photo_id,ph.name,ph.captured FROM unignored_faces f JOIN photos ph ON ph.id=f.photo_id "
        f"WHERE f.person_id=? AND ph.available=1 AND {face_matching.CURRENT_FACE_SCAN} "
        "ORDER BY f.photo_id,f.id",
        (person_id,),
    )
    return [
        dict(id=face_id, photoId=photo_id, name=name, captured=captured)
        for face_id, photo_id, name, captured in rows
    ]


def _tidy_name(value):
    return " ".join(unicodedata.normalize("NFKC", value).split())


def name_person(db, person_id, name, on_merge=None):
    if not isinstance(name, str):
        raise ValueError("Enter a person's name.")
    name = _tidy_name(name)
    if len(name) > 200:
        raise ValueError("Use a name of up to 200 characters.")
    current = db.execute("SELECT name FROM people WHERE id=?", (person_id,)).fetchone()
    if not current:
        raise ValueError("Person group no longer exists.")
    if db.execute("SELECT 1 FROM hidden_people WHERE person_id=?", (person_id,)).fetchone():
        raise ValueError("Restore this dismissed person before naming the group.")
    key = name.casefold()
    if name and _tidy_name(current[0]).casefold() != key:
        # Merely re-saving a legacy name must not combine two distinct people
        # who already shared that name before same-name merging was introduced.
        matches = [
            group
            for group, label in db.execute(
                "SELECT id,name FROM people WHERE name<>'' AND id<>?", (person_id,)
            )
            if _tidy_name(label).casefold() == key
        ]
        if len(matches) > 1:
            raise ValueError(
                "Several groups already have that name. Use Merge to choose the person."
            )
        if matches:
            merge_people(db, person_id, matches[0], on_merge=on_merge)
            return {"ok": True, "id": matches[0]}
    db.execute("UPDATE people SET name=? WHERE id=?", (name, person_id))
    if not name:
        db.execute("DELETE FROM person_covers WHERE person_id=?", (person_id,))
    if name and not current[0]:
        face_matching.mark_group(db, person_id)
    return {"ok": True, "id": person_id}


def merge_people(db, source_id, target_id, on_merge=None):
    if db.execute(
        "SELECT 1 FROM hidden_people WHERE person_id IN (?,?)", (source_id, target_id)
    ).fetchone():
        raise ValueError("Restore the dismissed group before merging people.")
    if (
        source_id == target_id
        or db.execute(
            "SELECT count(*) FROM people WHERE id IN (?,?)", (source_id, target_id)
        ).fetchone()[0]
        != 2
    ):
        raise ValueError("Choose two different existing people to merge.")
    names = dict(db.execute("SELECT id,name FROM people WHERE id IN (?,?)", (source_id, target_id)))
    if names[source_id] and not names[target_id]:
        # Merging a named person into an unnamed group keeps the named person.
        source_id, target_id = target_id, source_id
    if names[target_id]:
        face_matching.mark_group(db, source_id)
        # Prefer the target's existing cover, otherwise carry the source choice
        # before moving its faces so the reassignment trigger preserves it.
        db.execute(
            "UPDATE OR IGNORE person_covers SET person_id=? WHERE person_id=?",
            (target_id, source_id),
        )
    db.execute(
        "INSERT OR IGNORE INTO face_dismissals SELECT ?,face_id FROM face_dismissals WHERE person_id=?",
        (target_id, source_id),
    )
    db.execute(
        """INSERT OR IGNORE INTO photo_match_dismissals
        SELECT content_hash,?,undo_token FROM photo_match_dismissals WHERE person_id=?""",
        (target_id, source_id),
    )
    db.execute("UPDATE faces SET person_id=? WHERE person_id=?", (target_id, source_id))
    db.execute(
        "DELETE FROM face_dismissals WHERE person_id=? AND face_id IN (SELECT id FROM faces WHERE person_id=?)",
        (target_id, target_id),
    )
    if on_merge:
        on_merge(db, source_id, target_id)
    db.execute("DELETE FROM people WHERE id=?", (source_id,))
    return {"ok": True, "id": target_id}


def split_face(db, face_id):
    found = db.execute(
        "SELECT f.person_id,p.name FROM faces f JOIN people p ON p.id=f.person_id WHERE f.id=?",
        (face_id,),
    ).fetchone()
    if not found:
        raise ValueError("Face no longer exists.")
    person_id = _new_person(db)
    if found[1]:
        db.execute("INSERT OR IGNORE INTO face_dismissals VALUES(?,?)", (found[0], face_id))
    db.execute("DELETE FROM face_examples WHERE face_id=?", (face_id,))
    db.execute("UPDATE faces SET person_id=? WHERE id=?", (person_id, face_id))
    db.execute(
        "DELETE FROM people WHERE id=? AND name='' AND NOT EXISTS "
        "(SELECT 1 FROM faces WHERE person_id=people.id)",
        (found[0],),
    )
    return {"ok": True}
