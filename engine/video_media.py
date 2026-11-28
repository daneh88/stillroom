"""Local movie posters, capture metadata and Apple Live Photo companions."""

import math
import os
import re
import struct
from datetime import datetime, timezone
from pathlib import Path

import cv2
from PIL import Image, ImageDraw

POSTER_SIZE = 1024  # matches media.THUMB_SIZE


FORMATS = {
    ".mp4": "video/mp4",
    ".m4v": "video/mp4",
    ".mov": "video/quicktime",
    ".webm": "video/webm",
}
UUID = re.compile(rb"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")
SCHEMA = """
CREATE TABLE IF NOT EXISTS video_files(photo_id INTEGER PRIMARY KEY REFERENCES photos(id) ON DELETE CASCADE,
 duration REAL NOT NULL, content_id TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS still_asset_ids(photo_id INTEGER PRIMARY KEY REFERENCES photos(id) ON DELETE CASCADE,
 content_id TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS still_asset_content ON still_asset_ids(content_id);
CREATE TABLE IF NOT EXISTS live_pairs(still_id INTEGER PRIMARY KEY REFERENCES photos(id) ON DELETE CASCADE,
 movie_id INTEGER NOT NULL UNIQUE REFERENCES photos(id) ON DELETE CASCADE);
"""
PRIMARY_ITEM = """NOT EXISTS(SELECT 1 FROM live_pairs lp JOIN photos still ON still.id=lp.still_id
 WHERE lp.movie_id=p.id AND still.available=1)"""


def _uuid(data):
    match = UUID.fullmatch(bytes(data).strip(b"\0 \t\n"))
    return match[0].decode("ascii").lower() if match else ""


def still_identifier(image):
    exif = image.getexif()
    note = exif.get_ifd(34665).get(37500) if 34665 in exif else exif.get(37500)
    if not isinstance(note, bytes) or not note.startswith(b"Apple iOS\0") or len(note) < 16:
        return ""
    endian = {b"II": "<", b"MM": ">"}.get(note[12:14])
    if not endian:
        return ""
    count = struct.unpack_from(endian + "H", note, 14)[0]
    for offset in range(16, min(len(note) - 11, 16 + 12 * count), 12):
        tag, typ, length, start = struct.unpack_from(endian + "HHII", note, offset)
        if tag == 17 and typ in (2, 7) and 36 <= length <= 40 and start <= len(note) - length:
            return _uuid(note[start : start + length])
    return ""


def _boxes(data):
    offset = 0
    while offset + 8 <= len(data):
        length, kind = struct.unpack_from(">I4s", data, offset)
        header = 8
        if length == 1 and offset + 16 <= len(data):
            length = struct.unpack_from(">Q", data, offset + 8)[0]
            header = 16
        elif length == 0:
            length = len(data) - offset
        if not header <= length <= len(data) - offset:
            break
        yield kind, data[offset + header : offset + length]
        offset += length


def _content_id(meta):
    boxes = dict(_boxes(meta))
    if b"keys" not in boxes:
        boxes = dict(_boxes(meta[4:]))
    keys = list(_boxes(boxes.get(b"keys", b"")[8:]))
    for index, (namespace, key) in enumerate(keys, 1):
        if namespace == b"mdta" and key == b"com.apple.quicktime.content.identifier":
            for kind, item in _boxes(boxes.get(b"ilst", b"")):
                if int.from_bytes(kind, "big") == index:
                    raw = dict(_boxes(item)).get(b"data", b"")
                    return _uuid(raw[8:])
    return ""


def _location(raw):
    """udta/©xyz: a 16-bit length and language, then an ISO 6709 string."""
    import places

    raw = bytes(raw)
    if len(raw) > 4:
        length = int.from_bytes(raw[:2], "big")
        found = places.read_iso6709(raw[4 : 4 + length])
        if found:
            return found
    return places.read_iso6709(raw) if raw else None


def _meta_location(meta):
    import places

    meta = bytes(meta)
    boxes = dict(_boxes(meta))
    if b"keys" not in boxes:
        boxes = dict(_boxes(meta[4:]))
    keys = list(_boxes(boxes.get(b"keys", b"")[8:]))
    for index, (namespace, key) in enumerate(keys, 1):
        if namespace == b"mdta" and key == b"com.apple.quicktime.location.ISO6709":
            for kind, item in _boxes(boxes.get(b"ilst", b"")):
                if int.from_bytes(kind, "big") == index:
                    raw = dict(_boxes(item)).get(b"data", b"")
                    return places.read_iso6709(bytes(raw[8:]))
    return None


def _quicktime(path):
    size = path.stat().st_size
    with path.open("rb") as source:
        while source.tell() + 8 <= size:
            start = source.tell()
            length, kind = struct.unpack(">I4s", source.read(8))
            if length == 1:
                raw = source.read(8)
                if len(raw) != 8:
                    break
                length = int.from_bytes(raw, "big")
            end = start + length if length else size
            if end < source.tell() or end > size:
                break
            if kind != b"moov":
                source.seek(end)
                continue
            # Large sample tables aren't needed for playback. Native decoding
            # still indexes those movies without retaining their metadata in RAM.
            if end - source.tell() > 32 * 1024 * 1024:
                return {}, False
            moov = memoryview(source.read(end - source.tell()))
            info, video = {}, False
            for name, value in _boxes(moov):
                if name == b"mvhd" and len(value) >= 32:
                    version = value[0]
                    if version in (0, 1):
                        created, _, scale, ticks = struct.unpack_from(
                            ">QQIQ" if version else ">IIII", value, 4
                        )
                        if scale:
                            info["duration"] = ticks / scale
                        if created:
                            try:
                                info["captured"] = (
                                    datetime.fromtimestamp(created - 2082844800, timezone.utc)
                                    .astimezone()
                                    .replace(tzinfo=None)
                                    .isoformat(timespec="seconds")
                                )
                            except (ValueError, OSError, OverflowError):
                                pass
                elif name == b"trak":
                    track = dict(_boxes(value))
                    handler = dict(_boxes(track.get(b"mdia", b""))).get(b"hdlr", b"")
                    if handler[8:12] == b"vide":
                        video = True
                        header = track.get(b"tkhd", b"")
                        if len(header) >= 8:
                            info["size"] = tuple(v >> 16 for v in struct.unpack(">II", header[-8:]))
                elif name in (b"udta", b"meta"):
                    children = dict(_boxes(value)) if name == b"udta" else {}
                    meta = children.get(b"meta", b"") if name == b"udta" else value
                    marker = _content_id(meta)
                    if marker:
                        info["content_id"] = marker
                    where = _location(children.get(b"\xa9xyz", b"")) if name == b"udta" else None
                    where = where or _meta_location(meta)
                    if where and "location" not in info:
                        info["location"] = where
            return info, video
    return {}, False


def inspect_movie(path, fallback):
    fmt = path.suffix.lower()
    if fmt == ".webm":
        with path.open("rb") as reader:
            valid = reader.read(4) == b"\x1aE\xdf\xa3"
        info = {}
    else:
        info, valid = _quicktime(path)
    duration = info.get("duration", 0)
    poster = None
    if os.name == "nt":
        from windows_poster import thumbnail

        poster = thumbnail(path.resolve())
    else:
        capture = cv2.VideoCapture(str(path))
        try:
            fps = capture.get(cv2.CAP_PROP_FPS)
            if not duration and fps > 0:
                duration = capture.get(cv2.CAP_PROP_FRAME_COUNT) / fps
            ok, frame = capture.read()
            if ok:
                poster = Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
                info["size"] = poster.size
                poster.thumbnail((POSTER_SIZE, POSTER_SIZE), Image.Resampling.LANCZOS)
        finally:
            capture.release()
    if not math.isfinite(duration) or duration < 0:
        duration = 0
    if poster:
        width, height = info.get("size", (0, 0))
    elif valid:
        width, height = info.get("size", (0, 0))
        poster = Image.new("RGB", (480, 270), (40, 52, 47))
        ImageDraw.Draw(poster).polygon([(223, 99), (223, 171), (275, 135)], fill=(235, 239, 230))
    else:
        raise ValueError("Could not read this video file.")
    captured = info.get("captured") or datetime.fromtimestamp(fallback).isoformat(
        timespec="seconds"
    )
    return (
        width,
        height,
        captured,
        fmt[1:].upper(),
        poster,
        None,
        None,
        duration,
        info.get("content_id", ""),
        info.get("location"),
    )


def store(db, pid, movie, duration, content_id):
    if movie:
        db.execute("INSERT OR REPLACE INTO video_files VALUES(?,?,?)", (pid, duration, content_id))
    elif content_id:
        db.execute("INSERT OR REPLACE INTO still_asset_ids VALUES(?,?)", (pid, content_id))
    else:
        db.execute("DELETE FROM still_asset_ids WHERE photo_id=?", (pid,))


def pair_source(db, root_id):
    # A signed content identifier is preferred. Apple's original paired filenames
    # cover older indexed stills and exports that stripped the still's MakerNote.
    movies = db.execute(
        """SELECT v.photo_id,v.content_id,m.source_key FROM members m
        JOIN video_files v ON v.photo_id=m.photo_id JOIN photos p ON p.id=v.photo_id
        WHERE m.root_id=? AND p.available=1""",
        (root_id,),
    ).fetchall()
    for movie, content_id, key in movies:
        db.execute("DELETE FROM live_pairs WHERE movie_id=?", (movie,))
        if not content_id:
            continue
        candidates = [
            r[0]
            for r in db.execute(
                """SELECT DISTINCT s.photo_id FROM still_asset_ids s
             JOIN photos p ON p.id=s.photo_id JOIN members m ON m.photo_id=p.id
             WHERE s.content_id=? AND p.available=1 AND m.root_id=?""",
                (content_id, root_id),
            )
        ]
        if len(candidates) != 1:
            parts = [str(Path(key).with_suffix(ext)) for ext in (".jpg", ".jpeg", ".heic", ".heif")]
            candidates = [
                r[0]
                for r in db.execute(
                    """SELECT DISTINCT m.photo_id FROM members m
                JOIN photos p ON p.id=m.photo_id LEFT JOIN still_asset_ids s ON s.photo_id=m.photo_id
                WHERE m.root_id=? AND m.source_key COLLATE NOCASE IN (?,?,?,?) AND p.available=1
                AND (s.content_id IS NULL OR s.content_id=?)""",
                    (root_id, *parts, content_id),
                )
            ]
        if len(candidates) == 1:
            db.execute("INSERT OR IGNORE INTO live_pairs VALUES(?,?)", (candidates[0], movie))


def companion(db, still_id):
    return db.execute(
        """SELECT p.* FROM live_pairs l JOIN photos p ON p.id=l.movie_id
        WHERE l.still_id=? AND p.available=1""",
        (still_id,),
    ).fetchone()


def detail(db, pid):
    row = db.execute(
        """SELECT v.photo_id,v.duration FROM video_files v JOIN photos p ON p.id=v.photo_id
      WHERE p.available=1 AND (v.photo_id=? OR v.photo_id=(SELECT movie_id FROM live_pairs WHERE still_id=?))""",
        (pid, pid),
    ).fetchone()
    return {"videoId": row[0], "duration": row[1]} if row else {}
