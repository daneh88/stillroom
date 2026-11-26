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

register_heif_opener()
EXTENSIONS = {".jpg", ".jpeg", ".jpe", ".png", ".webp", ".tif", ".tiff", ".bmp", ".gif", ".heic", ".heif"}


def key(path):
    return os.path.normcase(os.path.normpath(str(path)))


def reparse(path):
    info = path.lstat()
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def signature(path):
    info = path.stat()
    return info.st_size, info.st_mtime_ns


def file_hash(path):
    digest = blake3()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def capture_date(image, fallback):
    exif = image.getexif()
    nested = exif.get_ifd(34665) if 34665 in exif else {}
    for source, tag in ((nested, 36867), (exif, 36867), (nested, 36868), (exif, 36868), (exif, 306)):
        raw = source.get(tag)
        if isinstance(raw, bytes):
            raw = raw.decode("ascii", "ignore")
        if isinstance(raw, str):
            value = re.match(r"(\d{4})[:-](\d{2})[:-](\d{2})[T ](\d{2}):(\d{2}):(\d{2})", raw)
            if value:
                with contextlib.suppress(ValueError):
                    return datetime(*map(int, value.groups())).isoformat(timespec="seconds")
    return datetime.fromtimestamp(fallback).isoformat(timespec="seconds")


def rgb_image(source, max_size):
    """Decode the first still frame; keep displayed and recognised pixels upright."""
    if source.format == "JPEG":
        source.draft("RGB", (max_size, max_size))
    upright = ImageOps.exif_transpose(source)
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
    with Image.open(path) as source:
        width, height = source.size
        if source.getexif().get(274) in (5, 6, 7, 8):
            width, height = height, width
        captured = capture_date(source, fallback)
        fmt = source.format or path.suffix[1:].upper()
        preview = rgb_image(source, 560)
    tiny = preview.resize((32, 32), Image.Resampling.LANCZOS)
    pixels = np.array(tiny.convert("L"), np.float32)
    dct = cv2.dct(pixels)[:8, :8].ravel()
    threshold = np.median(dct[1:])
    phash = int.from_bytes(np.packbits(dct > threshold).tobytes(), "big")
    colour = tiny.resize((1, 1), Image.Resampling.BOX).getpixel((0, 0))
    return (width, height, captured, fmt, preview, f"{phash:016x}", bytes(colour))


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
                    os.link(staged, target)   # Atomic no-replace publication on POSIX.
                return target
            except FileExistsError:
                continue
        raise OSError("Too many files have the same name in this date folder.")
    finally:
        staged.unlink(missing_ok=True)
