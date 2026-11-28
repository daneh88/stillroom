"""Offline TinyCLIP photo tagging. All classifications use the displayed pixels."""

import hashlib
import json
import os
from pathlib import Path
from threading import Lock

import numpy as np
from PIL import Image, ImageOps


MODEL_VERSION = "tinyclip-u8-v1"
VISION = "tinyclip-vision-u8.onnx"
VECTORS = "tinyclip-prompts.npy"
LABELS = "tinyclip-labels.json"
DIGESTS = {
    VISION: "6754f6fa9e4fe4d636c8071b1093c1858e59240af43020d1e2be79fe0d87ee11",
    VECTORS: "8afbecbc8049faf7b85290dfd35959716d02529480598e7a8efd26375b5d3d8e",
    LABELS: "16133a59067df7dcaf0378afc3f7a2ac4b007c372ff91ee6878e91b233252bad",
}
MEAN = np.array([0.48145466, 0.4578275, 0.40821073], dtype=np.float32)
STD = np.array([0.26862954, 0.26130258, 0.27577711], dtype=np.float32)


def init_schema(db):
    db.execute(
        "CREATE TABLE IF NOT EXISTS tag_scans(content_hash TEXT PRIMARY KEY,model_version TEXT NOT NULL)"
    )
    db.execute(
        "CREATE TABLE IF NOT EXISTS photo_tags(content_hash TEXT NOT NULL, name TEXT COLLATE NOCASE NOT NULL, "
        "inferred INTEGER NOT NULL, score REAL NOT NULL, PRIMARY KEY(content_hash,name)) WITHOUT ROWID"
    )
    db.execute(
        "CREATE INDEX IF NOT EXISTS tag_name_lookup ON photo_tags(name COLLATE NOCASE,content_hash)"
    )


def cached(db, content_hash):
    return (
        db.execute(
            "SELECT 1 FROM tag_scans WHERE content_hash=? AND model_version=?",
            (content_hash, MODEL_VERSION),
        ).fetchone()
        is not None
    )


def store(db, content_hash, found):
    db.execute("DELETE FROM photo_tags WHERE content_hash=?", (content_hash,))
    db.executemany(
        "INSERT INTO photo_tags(content_hash,name,inferred,score) VALUES(?,?,?,?)",
        [(content_hash, t["name"], t["inferred"], t["score"]) for t in found],
    )
    db.execute(
        "INSERT INTO tag_scans(content_hash,model_version) VALUES(?,?) ON CONFLICT(content_hash) "
        "DO UPDATE SET model_version=excluded.model_version",
        (content_hash, MODEL_VERSION),
    )


def for_photo(db, photo_id):
    rows = db.execute(
        "SELECT t.name,t.inferred,t.score FROM photos p JOIN photo_tags t ON t.content_hash=p.hash "
        "JOIN tag_scans s USING(content_hash) WHERE p.id=? AND p.available=1 "
        "AND s.model_version=? ORDER BY t.inferred,t.score DESC,t.name",
        (photo_id, MODEL_VERSION),
    )
    return [dict(name=name, inferred=bool(inferred), score=score) for name, inferred, score in rows]


def list_tags(db):
    rows = db.execute(
        "SELECT t.name,COUNT(*),t.inferred FROM photo_tags t JOIN photos p ON p.hash=t.content_hash "
        "JOIN tag_scans s ON s.content_hash=t.content_hash WHERE p.available=1 AND s.model_version=? "
        "GROUP BY t.name ORDER BY COUNT(*) DESC,t.name",
        (MODEL_VERSION,),
    )
    return [dict(name=name, count=count, inferred=bool(inferred)) for name, count, inferred in rows]


def _choose(labels, similarities):
    scores = dict(zip(labels, map(float, similarities)))
    background = max(score for name, score in scores.items() if name.startswith("_"))
    direct = sorted(
        (
            (name, score)
            for name, score in scores.items()
            if not name.startswith("_") and name not in {"Holiday", "Sunshine"}
        ),
        key=lambda pair: -pair[1],
    )
    best = direct[0][1]
    # A near tie between an object/scene and a broad background caption is weak evidence.
    minimum = max(0.307, best - 0.030, background + 0.008)
    found = {
        name: score
        for name, score in direct[:3]
        if score >= minimum and (name != "Screenshots" or score >= 0.350)
    }
    # Weather and travel are independent of the main subject in a photograph.
    sunshine = scores["Sunshine"]
    if sunshine >= max(0.328, scores["_overcast"] + 0.018, scores["_dark"] + 0.025, best - 0.100):
        found["Sunshine"] = sunshine
    holiday = scores["Holiday"]
    if holiday >= max(0.355, background + 0.030, best - 0.035):
        found["Holiday"] = holiday
    if scores["Beach"] >= 0.350 and "Coast" in found:
        found["Beach"] = scores["Beach"]
    return [
        dict(name=name, score=round(score, 5), inferred=name == "Holiday")
        for name, score in sorted(found.items(), key=lambda pair: -pair[1])
    ]


class TagEngine:
    def __init__(self, models_dir):
        self.models_dir = Path(models_dir)
        self.session = None
        self.lock = Lock()

    def _load(self):
        if self.session is not None:
            return
        import onnxruntime as ort

        for name, digest in DIGESTS.items():
            path = self.models_dir / name
            if not path.is_file():
                raise FileNotFoundError(f"Bundled tagging model file is missing: {name}.")
            with path.open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
                    raise ValueError(f"Bundled tagging model failed its integrity check: {name}.")
        self.labels = json.loads((self.models_dir / LABELS).read_text(encoding="utf-8"))
        self.vectors = np.load(self.models_dir / VECTORS, allow_pickle=False)
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = min(2, os.cpu_count() or 1)
        opts.inter_op_num_threads = 1
        opts.add_session_config_entry("session.intra_op.allow_spinning", "0")
        self.session = ort.InferenceSession(
            str(self.models_dir / VISION), opts, providers=["CPUExecutionProvider"]
        )

    def classify(self, upright_image):
        with self.lock:
            self._load()
            picture = ImageOps.fit(
                upright_image.convert("RGB"), (224, 224), method=Image.Resampling.BICUBIC
            )
            pixels = np.asarray(picture, dtype=np.float32) / 255
            if max(pixels.reshape(-1, 3).std(axis=0)) < 0.015:
                return []
            batch = np.ascontiguousarray(((pixels - MEAN) / STD).transpose(2, 0, 1)[None])
            vector = self.session.run(["image_embeds"], {"pixel_values": batch})[0][0]
            return _choose(self.labels, self.vectors @ vector)

    def process(self, db, content_hash, upright_image):
        if cached(db, content_hash):
            return
        store(db, content_hash, self.classify(upright_image))
