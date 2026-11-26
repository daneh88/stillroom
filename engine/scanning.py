"""Restartable import pipeline. One worker changes the catalogue at a time."""
import contextlib
import os
from pathlib import Path

import faces
import media
from catalogue import active_photo, checked_file, connect


class Stopping(Exception):
    pass


def checkpoint(app, db):
    while not app.stop.is_set():
        if db.execute("SELECT value FROM settings WHERE key='paused'").fetchone()[0] != "1":
            return
        app.wake.wait(0.35)
        app.wake.clear()
    raise Stopping


def record_error(db, jid, message):
    db.execute("UPDATE jobs SET errors=errors+1,message=? WHERE id=?", (str(message)[:900], jid))


def discover(app, db, job, root):
    source = Path(root["path"])
    jid = job["id"]
    if not source.is_dir() or media.key(source.resolve()) != root["path_key"]:
        if root["mode"] == "index":
            with db:
                db.execute("UPDATE photos SET available=0 WHERE id IN (SELECT photo_id FROM members WHERE root_id=?)", (root["id"],))
        raise FileNotFoundError(f"Source folder unavailable: {source}. Reconnect it and rescan.")
    with db:
        db.execute("DELETE FROM work_files WHERE job_id=?", (jid,))
        db.execute("UPDATE jobs SET done=0,total=0 WHERE id=?", (jid,))
    pending = []

    def walk_error(error):
        with db:
            db.execute("UPDATE jobs SET discovery_ok=0 WHERE id=?", (jid,))
            record_error(db, jid, error)

    def flush():
        if pending:
            with db:
                db.executemany("INSERT OR IGNORE INTO work_files(job_id,path) VALUES(?,?)", pending)
                db.execute("UPDATE jobs SET total=total+? WHERE id=?", (len(pending),jid))
            pending.clear()

    for directory, directories, filenames in os.walk(source, onerror=walk_error, followlinks=False):
        checkpoint(app,db)
        base = Path(directory)
        allowed = []
        for name in sorted(directories, key=str.casefold):
            entry = base / name
            try:
                if entry != app.data and not media.reparse(entry):
                    allowed.append(name)
            except OSError as error:
                walk_error(error)
        directories[:] = allowed
        for name in sorted(filenames, key=str.casefold):
            path = base / name
            if path.suffix.lower() in media.EXTENSIONS:
                pending.append((jid,str(path)))
            if len(pending) >= 256:
                flush()
                checkpoint(app,db)
    flush()
    with db:
        db.execute("UPDATE jobs SET phase='Indexing' WHERE id=?", (jid,))


def sample_keys(value, variations=False):
    """Four 16-bit partitions cover every Hamming match within six bits.

    At least one partition has zero or one changed bit. A lookup needs just
    68 small indexed ranges instead of comparing every photo in the library.
    """
    for i in range(4):
        key = (i << 16) | ((value >> (16*i)) & 65535)
        yield key
        if variations:
            for bit in range(16):
                yield key ^ (1 << bit)


def refresh_similarity(db, pid, digest, phash, colour, width, height, changed):
    keys = tuple(sample_keys(int(phash,16),True))
    if changed:
        db.execute("DELETE FROM reviews WHERE a=? OR b=?", (pid,pid))
    db.execute("DELETE FROM similar WHERE a=? OR b=?", (pid,pid))
    db.execute("DELETE FROM bands WHERE photo_id=?", (pid,))
    candidates = db.execute("""SELECT DISTINCT p.id,p.phash,p.colour,p.width,p.height FROM bands b
        JOIN photos p ON p.id=b.photo_id WHERE p.available=1 AND p.hash<>? AND p.id<>?
        AND b.bucket IN ("""+",".join("?"*len(keys))+")", (digest,pid,*keys))
    value = int(phash,16)
    pairs = []
    for row in candidates:
        if abs(width*row["height"]/(height*row["width"]) - 1) > 0.09:
            continue
        if sum(abs(a-b) for a,b in zip(colour,row["colour"])) > 95:
            continue
        if (value ^ int(row["phash"],16)).bit_count() <= 6:
            pairs.append(tuple(sorted((pid,row["id"]))))
    db.executemany("INSERT OR IGNORE INTO similar(a,b) VALUES(?,?)", pairs)
    db.executemany("INSERT INTO bands(bucket,photo_id) VALUES(?,?)",
                   ((k,pid) for k in sample_keys(value)))


def index_image(app, db, path, digest, metadata):
    size, mtime = media.signature(path)
    width,height,captured,fmt,thumbnail,phash,colour = metadata
    path_key = media.key(path)
    existing = db.execute("SELECT id,hash,available FROM photos WHERE path_key=?", (path_key,)).fetchone()
    db.execute("""INSERT INTO photos(path,path_key,folder,folder_key,name,captured,width,height,bytes,mtime,format,hash,phash,colour)
      VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(path_key) DO UPDATE SET
      path=excluded.path,folder=excluded.folder,folder_key=excluded.folder_key,name=excluded.name,captured=excluded.captured,
      width=excluded.width,height=excluded.height,bytes=excluded.bytes,mtime=excluded.mtime,format=excluded.format,
      hash=excluded.hash,phash=excluded.phash,colour=excluded.colour,available=1""",
      (str(path),path_key,str(path.parent),media.key(path.parent),path.name,captured,width,height,size,mtime,fmt,digest,phash,colour))
    pid = db.execute("SELECT id FROM photos WHERE path_key=?", (path_key,)).fetchone()[0]
    changed = existing is not None and existing["hash"] != digest
    if not existing or changed or not existing["available"]:
        refresh_similarity(db,pid,digest,phash,colour,width,height,changed)
    if changed:
        (app.data / "previews" / f"{pid}.jpg").unlink(missing_ok=True)
    media.atomic_jpeg(thumbnail,app.data / "thumbs" / f"{pid}.jpg",86)
    return pid


def inspect_stable(path):
    expected = media.signature(path)
    digest = media.file_hash(path)
    metadata = media.inspect_photo(path,expected[1]/1_000_000_000)
    if media.signature(path) != expected:
        raise ValueError("File changed during indexing. Rescan to retry.")
    return expected, digest, metadata


def index_input(app, db, task, root, jid):
    source = Path(task["path"])
    if not source.is_file() or media.reparse(source):
        return
    if media.key(source.resolve()) != media.key(source):
        raise ValueError("A source folder was redirected after discovery. Rescan the folder.")
    skey = media.key(source)
    rid = root["id"]
    state = media.signature(source)
    previous = db.execute("""SELECT m.source_hash,m.source_bytes,m.source_mtime,p.* FROM members m
       JOIN photos p ON p.id=m.photo_id WHERE m.root_id=? AND m.source_key=?""", (rid,skey)).fetchone()
    if previous and (previous["source_bytes"],previous["source_mtime"]) == state:
        target = Path(previous["path"])
        if previous["available"] and target.is_file() and not media.reparse(target) and media.signature(target) == (previous["bytes"],previous["mtime"]) and (app.data/"thumbs"/f"{previous['id']}.jpg").is_file():
            db.execute("UPDATE members SET seen_job=? WHERE root_id=? AND source_key=?", (jid,rid,skey))
            return
    expected,digest,metadata = inspect_stable(source)
    target = source
    if root["mode"] == "copy":
        if db.execute("SELECT 1 FROM suppressed WHERE root_id=? AND source_key=? AND hash=?", (rid,skey,digest)).fetchone():
            # Explorer's Restore puts a recycled managed copy back at its old
            # path. Restore its catalogue entry only when those bytes are back.
            restored = Path(previous["path"]) if previous else None
            if not restored or not restored.is_file() or media.reparse(restored) or media.key(restored.resolve()) != previous["path_key"] or media.file_hash(restored) != digest:
                return
            db.execute("DELETE FROM suppressed WHERE root_id=? AND source_key=? AND hash=?", (rid,skey,digest))
        if previous:
            old = Path(previous["path"])
            if old.is_file() and not media.reparse(old) and media.signature(old) != (previous["bytes"],previous["mtime"]):
                # A user edited the managed copy. Preserve the edit and its catalogue entry.
                _,old_hash,old_metadata = inspect_stable(old)
                index_image(app,db,old,old_hash,old_metadata)
        target = media.verified_copy(source,root["destination"],metadata[2],digest,app.token+"-"+str(task["id"]))
    pid = index_image(app,db,target,digest,metadata)
    db.execute("""INSERT INTO members(root_id,source_key,photo_id,source_hash,source_bytes,source_mtime,seen_job)
       VALUES(?,?,?,?,?,?,?) ON CONFLICT(root_id,source_key) DO UPDATE SET photo_id=excluded.photo_id,
       source_hash=excluded.source_hash,source_bytes=excluded.source_bytes,source_mtime=excluded.source_mtime,
       seen_job=excluded.seen_job""", (rid,skey,pid,digest,*expected,jid))


FACE_PENDING = """FROM photos p LEFT JOIN face_scans fs ON fs.photo_id=p.id
 WHERE p.available=1 AND EXISTS(SELECT 1 FROM members m WHERE m.photo_id=p.id AND m.root_id=?)
 AND (fs.content_hash IS NULL OR fs.content_hash<>p.hash) AND p.id>?"""


def index_files(app, db, jid, root):
    while True:
        rows = db.execute("SELECT id,path FROM work_files WHERE job_id=? AND completed=0 ORDER BY id LIMIT 80", (jid,)).fetchall()
        if not rows:
            break
        for task in rows:
            checkpoint(app,db)
            with app.files_lock, db:
                try:
                    index_input(app,db,task,root,jid)
                except Exception as error:
                    # SQLite starts the transaction at the first write. Holding
                    # a read snapshot during a slow decode could otherwise lose
                    # a write race to a concurrent pause or import request.
                    db.rollback()
                    if root["mode"] == "index":
                        db.execute("UPDATE photos SET available=0 WHERE path_key=?", (media.key(task["path"]),))
                    record_error(db,jid,f"{Path(task['path']).name}: {error}")
                db.execute("UPDATE work_files SET completed=1 WHERE id=?", (task["id"],))
                db.execute("UPDATE jobs SET done=done+1 WHERE id=?", (jid,))
    # Entries under a disconnected subfolder are kept on record so their face
    # names and review history return when the original disk is available.
    with app.files_lock, db:
        stale = db.execute("""SELECT DISTINCT p.id,p.path FROM photos p JOIN members m ON m.photo_id=p.id
            WHERE m.root_id=? AND m.seen_job<>? AND p.available=1""", (root["id"],jid)).fetchall()
        for record in stale:
            path = Path(record["path"])
            if not path.is_file() or media.reparse(path):
                db.execute("UPDATE photos SET available=0 WHERE id=?", (record["id"],))
        total = db.execute("SELECT COUNT(*) "+FACE_PENDING, (root["id"],0)).fetchone()[0]
        db.execute("UPDATE jobs SET phase='Recognising faces',done=0,total=?,face_cursor=0 WHERE id=?", (total,jid))


def recognise(app, db, jid, root, cursor):
    if app.engine is None:
        app.engine = faces.FaceEngine(app.models,app.data)
    while True:
        rows = db.execute("SELECT p.id "+FACE_PENDING+" ORDER BY p.id LIMIT 40",(root["id"],cursor)).fetchall()
        if not rows: break
        for (pid,) in rows:
            checkpoint(app,db)
            with app.files_lock, db:
                try:
                    row = active_photo(db,pid)
                    image = media.read_image(checked_file(row),1600)
                    app.engine.process(db,pid,image,row["hash"])
                except Exception as error:
                    db.rollback()
                    if "face model" in str(error).lower():
                        raise
                    record_error(db,jid,f"Face scan for photo {pid}: {error}")
                cursor = pid
                db.execute("UPDATE jobs SET face_cursor=?,done=done+1 WHERE id=?", (cursor,jid))


def run_job(app, db, job):
    jid = job["id"]
    root = db.execute("SELECT * FROM roots WHERE id=?", (job["root_id"],)).fetchone()
    with db: db.execute("UPDATE jobs SET state='active' WHERE id=?", (jid,))
    if job["phase"] == "Discovering":
        discover(app,db,job,root)
    if job["phase"] in ("Discovering","Indexing"):
        index_files(app,db,jid,root)
    recognise(app,db,jid,root,job["face_cursor"])
    with db:
        count = db.execute("SELECT COUNT(*) FROM work_files WHERE job_id=?", (jid,)).fetchone()[0]
        db.execute("""UPDATE jobs SET state='complete',phase='Complete',done=?,total=?,
            message=CASE WHEN errors=0 THEN ? ELSE message END WHERE id=?""",
            (count,count,f"Scanned {count} supported file"+("" if count==1 else "s")+".",jid))
        db.execute("DELETE FROM work_files WHERE job_id=?", (jid,))
        db.execute("DELETE FROM jobs WHERE state IN ('complete','failed') AND id<?", (jid-40,))


def run_scanner(app):
    with contextlib.closing(connect(app.database)) as db:
        while not app.stop.is_set():
            job = db.execute("SELECT * FROM jobs WHERE state IN ('queued','active') ORDER BY id LIMIT 1").fetchone()
            if not job:
                app.wake.wait(1.0)
                app.wake.clear()
                continue
            try:
                checkpoint(app,db)
                run_job(app,db,job)
            except Stopping:
                return
            except Exception as error:
                db.rollback()
                with db:
                    record_error(db,job["id"],error)
                    db.execute("UPDATE jobs SET state='failed' WHERE id=?", (job["id"],))
