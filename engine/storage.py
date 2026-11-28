"""Verified local library backups, portable restores and album exports."""

import contextlib
from datetime import datetime
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import tempfile
import threading
from uuid import uuid4
from zipfile import ZipFile, ZIP_STORED

import albums
import media
import schema_version


CATALOGUE = "catalogue.sqlite3"
CACHES = ("thumbs", "faces")
RESTORE_PARTS = (CATALOGUE + "-wal", CATALOGUE + "-shm", CATALOGUE, "thumbs", "faces", "previews")
FORMAT = "stillroom-backup-1"


def directory(value):
    if not isinstance(value, str) or not Path(value).is_absolute():
        raise ValueError("Choose an existing folder.")
    path = Path(value).resolve(strict=True)
    if not path.is_dir():
        raise ValueError("Choose a folder.")
    return path


def destination(app, db, value):
    folder = directory(value)
    for path in [
        app.data,
        *(Path(s) for row in db.execute("SELECT path,destination FROM roots") for s in row if s),
    ]:
        if folder.is_relative_to(path.resolve()):
            raise ValueError(
                "Choose a destination outside your indexed folders and Stillroom data."
            )
    return folder


def unique_name(prefix):
    return prefix + " " + datetime.now().strftime("%Y-%m-%d %H%M%S") + "-" + uuid4().hex[:6]


def write_manifest(folder, manifest):
    (folder / "backup.json").write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf8")


def read_manifest(folder):
    path = folder / "backup.json"
    info = json.loads(path.read_text(encoding="utf8"))
    if (
        not isinstance(info, dict)
        or info.get("format") != FORMAT
        or type(info.get("photos")) is not int
        or info["photos"] < 0
        or type(info.get("originals")) is not bool
        or not isinstance(info.get("files"), dict)
        or CATALOGUE not in info["files"]
    ):
        raise ValueError("Choose a Stillroom backup folder containing backup.json.")
    return info


def backup_file(folder, name):
    if name != CATALOGUE and not re.fullmatch(
        r"(?:thumbs|faces)/[1-9][0-9]*\.jpg|originals/[0-9a-f]{64}", name
    ):
        raise ValueError("Unexpected file in this backup.")
    path = folder / name
    if (
        not path.resolve(strict=True).is_relative_to(folder)
        or media.reparse(path)
        or not path.is_file()
    ):
        raise ValueError("A backup file is missing or redirected.")
    return path


def verify(folder, info):
    for name, digest in info["files"].items():
        if media.file_hash(backup_file(folder, name)) != digest:
            raise ValueError("Verification failed for " + name)
    with contextlib.closing(
        sqlite3.connect((folder / CATALOGUE).as_uri() + "?mode=ro&immutable=1", uri=True)
    ) as db:
        if (
            db.execute("PRAGMA quick_check").fetchone() != ("ok",)
            or db.execute("PRAGMA foreign_key_check").fetchone()
        ):
            raise ValueError("The backup catalogue failed its integrity check.")
        schema_version.require_supported(
            db,
            "This backup was made by a newer version of Stillroom. Install that version to restore it.",
        )
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
        if not {
            "photos",
            "faces",
            "people",
            "albums",
            "roots",
            "members",
            "jobs",
            "settings",
        }.issubset(tables):
            raise ValueError("The backup does not contain a Stillroom catalogue.")
        if (
            db.execute("SELECT count(*) FROM photos WHERE available=1").fetchone()[0]
            != info["photos"]
        ):
            raise ValueError("The photo count does not match the backup manifest.")
        if info.get("originals"):
            for (digest,) in db.execute("SELECT DISTINCT hash FROM photos WHERE available=1"):
                if info["files"].get("originals/" + digest) != digest:
                    raise ValueError("An original is missing from the backup.")


def idle(app, db):
    if db.execute("SELECT 1 FROM jobs WHERE state IN ('active','queued')").fetchone():
        raise ValueError("Finish the current import before backing up or restoring.")
    if app.phone.status()["active"]:
        raise ValueError("Finish the phone transfer before backing up or restoring.")


def backup(app, db, p, progress):
    target = destination(app, db, p.get("destination"))
    include = p.get("originals") is True
    with tempfile.TemporaryDirectory(prefix=".stillroom-", dir=target) as scratch:
        stage = Path(scratch) / "library"
        stage.mkdir()
        files = {}
        with app.files_lock:
            idle(app, db)
            with contextlib.closing(sqlite3.connect(stage / CATALOGUE)) as snapshot:
                db.backup(snapshot)
                snapshot.execute("PRAGMA journal_mode=DELETE")
                snapshot.row_factory = sqlite3.Row
                photos = snapshot.execute(
                    "SELECT * FROM photos WHERE available=1 ORDER BY id"
                ).fetchall()
                for group in CACHES:
                    (stage / group).mkdir()
                    for cached in (app.data / group).glob("*.jpg"):
                        if cached.stem.isdecimal() and not media.reparse(cached):
                            name = group + "/" + cached.name
                            shutil.copyfile(cached, stage / name)
                            files[name] = media.file_hash(stage / name)
        files[CATALOGUE] = media.file_hash(stage / CATALOGUE)
        if include:
            (stage / "originals").mkdir()
            for i, row in enumerate(photos, 1):
                name = "originals/" + row["hash"]
                if name not in files:
                    with media.guarded_original(row, allow_delete=False) as (path, _):
                        shutil.copyfile(path, stage / name)
                    files[name] = row["hash"]
                progress(f"Copying original {i} of {len(photos)}")
        info = dict(format=FORMAT, originals=include, photos=len(photos), files=files)
        progress("Verifying the backup")
        verify(stage, info)
        write_manifest(stage, info)
        out = target / unique_name("Stillroom backup")
        stage.rename(out)
    return dict(path=str(out), count=len(photos))


def export_names(rows, companions):
    names = set()
    stems = set()
    paired_stems = set()
    files = []
    movie_ids = {movie["id"] for movie in companions.values()}
    for row in rows:
        if row["id"] in movie_ids:
            continue
        group = [row, companions[row["id"]]] if row["id"] in companions else [row]
        original = Path(row["path"]).stem
        stem = original
        suffix = 0
        while True:
            choices = [stem + Path(item["path"]).suffix for item in group]
            key = stem.casefold()
            if (
                key not in paired_stems
                and (len(group) == 1 or key not in stems)
                and not any(name.casefold() in names for name in choices)
            ):
                break
            suffix += 1
            stem = f"{original}-{row['id']}-{suffix}"
        names.update(name.casefold() for name in choices)
        stems.add(key)
        if len(group) > 1:
            paired_stems.add(key)
        files.extend(zip(group, choices))
    return files


def export_album(app, db, p, progress):
    target = destination(app, db, p.get("destination"))
    aid = albums.require_album(db, p.get("id"))
    if p.get("format", "folder") not in ("folder", "zip"):
        raise ValueError("Choose folder or ZIP.")
    zipped = p.get("format") == "zip"
    db.execute("BEGIN")
    rows = db.execute(
        """SELECT p.* FROM album_members m JOIN photos p ON m.photo_id=p.id
        WHERE m.album_id=? AND p.available=1 ORDER BY p.captured,p.id""",
        (aid,),
    ).fetchall()
    # Live Photos travel with their movie even when only the still is an album member.
    companions = {}
    if db.execute("SELECT 1 FROM sqlite_schema WHERE name='live_pairs'").fetchone():
        for row in rows:
            other = db.execute(
                "SELECT p.* FROM live_pairs l JOIN photos p ON p.id=l.movie_id WHERE l.still_id=? AND p.available=1",
                (row["id"],),
            ).fetchone()
            if other:
                companions[row["id"]] = other
    title = db.execute("SELECT name FROM albums WHERE id=?", (aid,)).fetchone()[0]
    db.commit()
    files = export_names(rows, companions)
    if not files:
        raise ValueError("The album is empty.")
    label = re.sub(r"[^\w .-]", "_", title).strip(" .")[:80] or "Album"
    out = target / (unique_name("Stillroom - " + label) + (".zip" if zipped else ""))
    with tempfile.TemporaryDirectory(prefix=".stillroom-export-", dir=target) as scratch:
        stage = Path(scratch) / "export"
        stage.mkdir()
        with contextlib.ExitStack() as handles:
            archive = (
                handles.enter_context(
                    ZipFile(stage / "photos.zip", "x", compression=ZIP_STORED, allowZip64=True)
                )
                if zipped
                else None
            )
            for i, (row, name) in enumerate(files, 1):
                with media.guarded_original(row, allow_delete=False) as (src, _):
                    if archive:
                        archive.write(src, name)
                    else:
                        shutil.copy2(src, stage / name)
                progress(f"Exporting {i} of {len(files)} files")
        if zipped:
            with ZipFile(stage / "photos.zip") as check:
                if check.testzip():
                    raise ValueError("The exported ZIP failed verification.")
            (stage / "photos.zip").rename(out)
        else:
            stage.rename(out)
    return dict(path=str(out), count=len(files))


def relocate(db, folder, stage, final, progress):
    """Rebuild source membership around a fresh, private output directory."""
    roots = sorted(
        {
            Path(s).resolve()
            for row in db.execute("SELECT path,destination FROM roots")
            for s in row
            if s
        },
        key=lambda path: (-len(path.parts), str(path).casefold()),
    )
    db.execute("DELETE FROM jobs")
    db.execute("DELETE FROM members")
    db.execute("DELETE FROM suppressed")
    db.execute("DELETE FROM roots")
    rid = db.execute(
        "INSERT INTO roots(path,path_key,mode,destination,dest_key) VALUES(?,?,'index','','')",
        (str(final), media.key(final)),
    ).lastrowid
    rows = db.execute("SELECT * FROM photos WHERE available=1 ORDER BY id").fetchall()
    for i, row in enumerate(rows, 1):
        src = Path(row["path"])
        if not src.is_absolute() or ".." in src.parts:
            raise ValueError("A photo has an invalid original path.")
        root = next((r for r in roots if src.is_relative_to(r)), None)
        relative = (
            (Path("Source-" + str(roots.index(root) + 1)) / src.relative_to(root))
            if root
            else Path("Other") / str(row["id"]) / src.name
        )
        path = stage / relative
        if not path.resolve().is_relative_to(stage) or path.exists():
            raise ValueError("Two originals would occupy the same location.")
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(backup_file(folder, "originals/" + row["hash"]), path)
        if media.file_hash(path) != row["hash"]:
            raise ValueError("Restored file failed verification.")
        os.utime(path, ns=(row["mtime"], row["mtime"]))
        actual = final / relative
        size, mtime = media.signature(path)
        db.execute(
            "UPDATE photos SET path=?,path_key=?,folder=?,folder_key=?,bytes=?,mtime=? WHERE id=?",
            (
                str(actual),
                media.key(actual),
                str(actual.parent),
                media.key(actual.parent),
                size,
                mtime,
                row["id"],
            ),
        )
        db.execute(
            "INSERT INTO members(root_id,source_key,photo_id,source_hash,source_bytes,source_mtime) VALUES(?,?,?,?,?,?)",
            (rid, media.key(actual), row["id"], row["hash"], size, mtime),
        )
        progress(f"Restoring original {i} of {len(rows)}")


def prepare_restore(app, db, p, progress):
    idle(app, db)
    folder = directory(p.get("backup"))
    info = read_manifest(folder)
    progress("Checking every file in the backup")
    verify(folder, info)
    target = destination(app, db, p["destination"]) if p.get("destination") else None
    if target and (not info["originals"] or target.is_relative_to(folder)):
        raise ValueError("Choose a backup with originals and a separate restore destination.")
    if (app.data / "restore-pending.json").exists():
        raise ValueError("Apply the prepared restore first.")
    token = uuid4().hex
    receipt = {"token": token, "photos": info["photos"], "applying": False}
    with contextlib.ExitStack() as cleanup:
        temp = Path(
            cleanup.enter_context(tempfile.TemporaryDirectory(prefix=".restore-", dir=app.data))
        )
        stage = temp / "incoming"
        stage.mkdir()
        for group in (*CACHES, "previews"):
            (stage / group).mkdir()
        for name in info["files"]:
            if not name.startswith("originals/"):
                shutil.copyfile(backup_file(folder, name), stage / name)
                if media.file_hash(stage / name) != info["files"][name]:
                    raise ValueError("The backup changed during restore.")
        restored = ""
        if target:
            final = target / ("Restored photos " + token)
            scratch = Path(
                cleanup.enter_context(tempfile.TemporaryDirectory(prefix=".restore-", dir=target))
            )
            copies = scratch / "originals"
            copies.mkdir()
            with contextlib.closing(sqlite3.connect(stage / CATALOGUE)) as new:
                new.row_factory = sqlite3.Row
                new.execute("PRAGMA foreign_keys=ON")
                relocate(new, folder, copies, final, progress)
                new.commit()
            receipt["target"] = str(target)
            restored = str(final)
        incoming = app.data / ("restore-" + token)
        marker = temp / "pending.json"
        marker.write_text(json.dumps(receipt), encoding="utf8")
        with contextlib.ExitStack() as rollback:
            if target:
                pending_originals = target / (".stillroom-restore-" + token)
                copies.rename(pending_originals)
                rollback.callback(pending_originals.rename, copies)
            stage.rename(incoming)
            rollback.callback(incoming.rename, stage)
            os.replace(marker, app.data / "restore-pending.json")
            rollback.pop_all()
    return dict(path=restored, count=info["photos"], restart=True)


def prepare_application(data):
    """Check both drives before the open library is closed or any live files move."""
    marker = data / "restore-pending.json"
    receipt = json.loads(marker.read_text(encoding="utf8"))
    token = receipt["token"]
    if not re.fullmatch("[a-f0-9]{32}", token):
        raise ValueError("Invalid restore receipt.")
    incoming = data / ("restore-" + token)
    old = data / "backups" / ("before-restore-" + token)
    for name in (CATALOGUE, *CACHES, "previews"):
        if not (incoming / name).exists() and not (
            (old / name).exists() and (data / name).exists()
        ):
            raise ValueError("The prepared restore is incomplete. Reconnect the drive and retry.")
    if "target" in receipt and not receipt.get("applying"):
        target = directory(receipt["target"])
        copies = target / (".stillroom-restore-" + token)
        final = target / ("Restored photos " + token)
        if copies.exists():
            if final.exists():
                raise ValueError("The destination for restored originals is already occupied.")
            copies.rename(final)
        elif not final.is_dir():
            raise ValueError("The prepared originals are unavailable. Reconnect the restore drive.")
    if not receipt.get("applying"):
        receipt["applying"] = True
        with tempfile.TemporaryDirectory(prefix=".restore-apply-", dir=data) as scratch:
            updated = Path(scratch) / "pending.json"
            updated.write_text(json.dumps(receipt), encoding="utf8")
            os.replace(updated, marker)
    return token


def apply_pending(data, *, startup=False):
    """Roll forward after interruption; the original database and caches stay recoverable."""
    marker = data / "restore-pending.json"
    if not marker.exists():
        return
    if startup and not json.loads(marker.read_text(encoding="utf8")).get("applying"):
        return
    token = prepare_application(data)
    incoming = data / ("restore-" + token)
    old = data / "backups" / ("before-restore-" + token)
    old.mkdir(parents=True, exist_ok=True)
    for name in RESTORE_PARTS:
        live = data / name
        staged = incoming / name
        if name.endswith(("-wal", "-shm")):
            if live.exists() and not (old / name).exists():
                live.rename(old / name)
        elif staged.exists():
            if live.exists() and not (old / name).exists():
                live.rename(old / name)
            staged.rename(live)
    marker.unlink()
    incoming.rmdir()


class Transfers:
    def __init__(self, app):
        self.app = app
        self.lock = threading.Lock()
        self.thread = None
        self.state = {"state": "idle"}

    def status(self):
        with self.lock:
            if self.state["state"] == "idle" and (self.app.data / "restore-pending.json").is_file():
                return {"state": "done", "operation": "restore", "restart": True}
            return self.state.copy()

    def cancel_restore(self):
        data = self.app.data
        marker = data / "restore-pending.json"
        with self.lock:
            if self.thread and self.thread.is_alive():
                raise ValueError("Wait for the current transfer to finish.")
            if not marker.exists():
                return {"ok": True, "leftover": None}
            receipt = json.loads(marker.read_text(encoding="utf8"))
            token = receipt["token"]
            if receipt.get("applying") or not re.fullmatch("[a-f0-9]{32}", token):
                raise ValueError("The restore is already being applied.")
            marker.unlink()
            self.state = {"state": "idle"}
        leftover = []
        folders = [(data, "restore-" + token)]
        if "target" in receipt:
            target = Path(receipt["target"])
            folders.append((target, ".stillroom-restore-" + token))
            # A media directory already published is never removed on cancellation.
            final = target / ("Restored photos " + token)
            if final.is_dir():
                leftover.append(str(final))
        for parent, name in folders:
            path = parent / name
            try:
                if (
                    not parent.is_dir()
                    or path.is_symlink()
                    or (
                        path.exists()
                        and (
                            media.reparse(path)
                            or not path.is_dir()
                            or path.resolve().parent != parent.resolve()
                        )
                    )
                ):
                    leftover.append(str(path))
                elif path.exists():
                    shutil.rmtree(path)
            except OSError:
                leftover.append(str(path))
        return {"ok": True, "leftover": "\n".join(leftover) or None}

    def start(self, operation, params):
        from catalogue import connect

        def progress(message):
            with self.lock:
                self.state["message"] = message

        def run():
            try:
                with contextlib.closing(connect(self.app.database)) as db:
                    result = {"backup": backup, "restore": prepare_restore, "export": export_album}[
                        operation
                    ](self.app, db, params, progress)
                end = {"state": "done", **result}
            except Exception as error:
                end = {"state": "error", "message": str(error)}
            with self.lock:
                self.state = {**end, "operation": operation}

        with self.lock:
            if self.thread and self.thread.is_alive():
                raise ValueError("A file transfer is in progress.")
            if (self.app.data / "restore-pending.json").exists():
                raise ValueError("Open the prepared restore before starting another transfer.")
            self.state = {"state": "running", "operation": operation, "message": "Preparing files…"}
            self.thread = threading.Thread(target=run, name="stillroom-transfer", daemon=False)
            self.thread.start()
        return {"ok": True}
