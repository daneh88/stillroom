"""Image decoding, cached derivatives and verified, non-destructive imports."""

import contextlib
import os
import re
import stat
from datetime import datetime
from pathlib import Path
from uuid import uuid4

import cv2
import numpy as np
from blake3 import blake3
from PIL import Image, ImageOps
from pillow_heif import register_heif_opener
import video_media

register_heif_opener()
# Grid thumbnails stay sharp on 200% displays; similarity is still measured at 560px.
THUMB_SIZE = 1024
SIMILARITY_SIZE = 560
EXTENSIONS = {
    ".jpg",
    ".jpeg",
    ".jpe",
    ".png",
    ".webp",
    ".tif",
    ".tiff",
    ".bmp",
    ".gif",
    ".heic",
    ".heif",
} | set(video_media.FORMATS)


def key(path):
    return os.path.normcase(os.path.normpath(str(path)))


def reparse(path):
    info = path.lstat()
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def signature(path):
    info = path.stat()
    return info.st_size, info.st_mtime_ns


def file_hash(path):
    with path.open("rb") as stream:
        return stream_hash(stream)


def stream_hash(stream):
    digest = blake3()
    for chunk in iter(lambda: stream.read(1024 * 1024), b""):
        digest.update(chunk)
    return digest.hexdigest()


@contextlib.contextmanager
def guarded_original(row, *, allow_delete):
    """Verify bytes from an open handle and deny concurrent writes on Windows."""
    path = Path(row["path"])
    if not path.is_file() or reparse(path) or key(path.resolve()) != row["path_key"]:
        raise ValueError("The file is missing or its path was redirected.")
    if os.name == "nt":
        import msvcrt
        import pywintypes
        import win32con
        import win32file

        share = win32con.FILE_SHARE_READ | (win32con.FILE_SHARE_DELETE if allow_delete else 0)
        try:
            handle = win32file.CreateFile(
                str(path),
                win32con.GENERIC_READ,
                share,
                None,
                win32con.OPEN_EXISTING,
                win32file.FILE_FLAG_OPEN_REPARSE_POINT,
                None,
            )
        except pywintypes.error as error:
            raise OSError(error.winerror, error.strerror, str(path)) from error
        stream = os.fdopen(msvcrt.open_osfhandle(handle.Detach(), os.O_RDONLY | os.O_BINARY), "rb")
    else:
        stream = path.open("rb")
    with stream:
        info = os.fstat(stream.fileno())
        if (
            (info.st_size, info.st_mtime_ns) != (row["bytes"], row["mtime"])
            or not os.path.samestat(path.stat(), info)
            or stream_hash(stream) != row["hash"]
        ):
            raise ValueError("A file changed since it was indexed. Review a fresh comparison.")
        yield path, stream


DATE_TEXT = re.compile(r"(\d{4})[:-](\d{2})[:-](\d{2})[T ](\d{2}):(\d{2}):(\d{2})")
XMP_DATES = re.compile(
    rb"(?:exif:DateTimeOriginal|photoshop:DateCreated|xmp:CreateDate)\s*(?:=\s*[\"']|>)\s*([0-9:T -]{19})"
)


def _parse_date(raw):
    if isinstance(raw, bytes):
        raw = raw.decode("ascii", "ignore")
    if isinstance(raw, str):
        value = DATE_TEXT.match(raw.strip())
        if value:
            with contextlib.suppress(ValueError):
                moment = datetime(*map(int, value.groups()))
                if moment.year >= 1826:
                    return moment.isoformat(timespec="seconds")
    return None


def _xmp(image):
    raw = image.info.get("xmp") or image.info.get("XML:com.adobe.xmp") or b""
    return raw.encode("utf8", "ignore") if isinstance(raw, str) else bytes(raw)


def capture_date(image, fallback):
    """The moment a photo was taken, preferring camera metadata over the file's modified time."""
    exif = image.getexif()
    nested = exif.get_ifd(34665) if 34665 in exif else {}
    for source, tag in ((nested, 36867), (exif, 36867), (nested, 36868), (exif, 36868)):
        found = _parse_date(source.get(tag))
        if found:
            return found
    for match in XMP_DATES.finditer(_xmp(image)):
        found = _parse_date(match.group(1))
        if found:
            return found
    found = _parse_date(exif.get(306))
    if found:
        return found
    import places

    found = places.gps_datetime(exif)
    if found:
        return found
    return datetime.fromtimestamp(fallback).isoformat(timespec="seconds")


def rgb_image(source, max_size):
    """Decode the first still frame; keep displayed and recognised pixels upright."""
    if source.format == "JPEG":
        # draft() uses BOTH dimensions when picking the JPEG decoder's 1/2,
        # 1/4 or 1/8 scale. A square target unnecessarily fully decodes ordinary
        # 4:3 phone photos (e.g. 4000x3000 for a 1600px face preview).
        factor = min(1.0, max_size / max(source.size))
        source.draft("RGB", tuple(max(1, int(edge * factor)) for edge in source.size))
    orientation = source.getexif().get(274, 1)
    upright = ImageOps.exif_transpose(source) if orientation in range(2, 9) else source
    upright.thumbnail((max_size, max_size), Image.Resampling.LANCZOS)
    if "A" in upright.getbands() or "transparency" in upright.info:
        rgba = upright.convert("RGBA")
        output = Image.new("RGB", rgba.size, (250, 249, 246))
        output.paste(rgba, mask=rgba.getchannel("A"))
        return output
    return upright.convert("RGB")


def read_image(path, size):
    with Image.open(path) as source:
        return rgb_image(source, size)


def inspect_photo(path, fallback):
    if path.suffix.lower() in video_media.FORMATS:
        return video_media.inspect_movie(path, fallback)
    with Image.open(path) as source:
        width, height = source.size
        if source.getexif().get(274) in (5, 6, 7, 8):
            width, height = height, width
        captured = capture_date(source, fallback)
        fmt = source.format or path.suffix[1:].upper()
        content_id = video_media.still_identifier(source)
        import places

        location = places.read_gps(source.getexif())
        preview = rgb_image(source, THUMB_SIZE)
    measured = preview.copy()
    measured.thumbnail((SIMILARITY_SIZE, SIMILARITY_SIZE), Image.Resampling.LANCZOS)
    tiny = measured.resize((32, 32), Image.Resampling.LANCZOS)
    pixels = np.array(tiny.convert("L"), np.float32)
    dct = cv2.dct(pixels)[:8, :8].ravel()
    threshold = np.median(dct[1:])
    phash = int.from_bytes(np.packbits(dct > threshold).tobytes(), "big")
    colour = tiny.resize((1, 1), Image.Resampling.BOX).getpixel((0, 0))
    return (
        width,
        height,
        captured,
        fmt,
        preview,
        f"{phash:016x}",
        bytes(colour),
        None,
        content_id,
        location,
    )


def atomic_jpeg(image, target, quality):
    staging = target.with_name("." + target.name + "." + uuid4().hex + ".part")
    try:
        image.save(staging, format="JPEG", quality=quality, optimize=False)
        os.replace(staging, target)
    finally:
        staging.unlink(missing_ok=True)


def date_folder(destination, captured):
    dest = Path(destination)
    if reparse(dest) or not dest.is_dir() or key(dest.resolve()) != key(dest):
        raise ValueError("The destination folder has moved or is a link.")
    for component in captured[:10].split("-"):
        dest = dest / component
        dest.mkdir(exist_ok=True)
        if reparse(dest) or not dest.is_dir():
            raise ValueError("A date folder is a link or no longer a directory.")
    return dest


def verified_copy(source, destination, captured, digest, token):
    folder = date_folder(destination, captured)
    staged = folder / (".stillroom-" + token + ".part")
    # The token belongs to this catalogue and durable input task. Reuse only
    # after verifying the whole staged file, including after a power failure.
    if staged.exists() and (reparse(staged) or not staged.is_file()):
        raise ValueError("Import staging path is in use.")
    try:
        for number in range(1, 10001):
            name = source.name if number == 1 else f"{source.stem} ({number}){source.suffix}"
            target = folder / name
            if os.path.lexists(target):
                if not reparse(target) and target.is_file() and file_hash(target) == digest:
                    return target
                continue
            if staged.exists() and file_hash(staged) != digest:
                staged.unlink()
            if not staged.exists():
                with source.open("rb") as original, staged.open("xb") as copy:
                    for chunk in iter(lambda: original.read(1024 * 1024), b""):
                        copy.write(chunk)
                    copy.flush()
                    os.fsync(copy.fileno())
                if file_hash(staged) != digest:
                    raise OSError("Source changed while copying. Rescan the folder.")
                info = source.stat()
                os.utime(staged, ns=(info.st_atime_ns, info.st_mtime_ns))
            try:
                if os.name == "nt":
                    os.rename(staged, target)  # Windows never replaces an existing target here.
                else:
                    os.link(staged, target)  # Atomic no-replace publication on POSIX.
                return target
            except FileExistsError:
                continue
        raise OSError("Too many files have the same name in this date folder.")
    finally:
        staged.unlink(missing_ok=True)
