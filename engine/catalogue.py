"""Persistent SQLite catalogue and the desktop worker's request surface."""

import contextlib
import os
import sqlite3
import threading
from pathlib import Path
from uuid import uuid4

import albums
import faces
import match_bulk
import match_notice
import storage
import text_index
import derivatives
import places
import schema_version
import memories
import people_review
import media
import phone_transfer
import video_media
import tags
import timeline

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY,value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS roots(id INTEGER PRIMARY KEY,path TEXT NOT NULL,path_key TEXT NOT NULL,
 mode TEXT NOT NULL,destination TEXT NOT NULL,dest_key TEXT NOT NULL,UNIQUE(path_key,mode,dest_key));
CREATE TABLE IF NOT EXISTS photos(id INTEGER PRIMARY KEY AUTOINCREMENT,path TEXT NOT NULL,path_key TEXT UNIQUE NOT NULL,
 folder TEXT NOT NULL,folder_key TEXT NOT NULL,name TEXT NOT NULL,captured TEXT NOT NULL,width INTEGER,height INTEGER,
 bytes INTEGER,mtime INTEGER,format TEXT,hash TEXT NOT NULL,phash TEXT,colour BLOB,available INTEGER NOT NULL DEFAULT 1);
CREATE INDEX IF NOT EXISTS photo_dates ON photos(available,captured,id);
CREATE INDEX IF NOT EXISTS photo_hashes ON photos(available,hash,id);
CREATE INDEX IF NOT EXISTS photo_folders ON photos(available,folder_key);
CREATE INDEX IF NOT EXISTS photo_active_ids ON photos(available,id);
CREATE TABLE IF NOT EXISTS members(root_id INTEGER REFERENCES roots(id),source_key TEXT,photo_id INTEGER REFERENCES photos(id),
 source_hash TEXT,source_bytes INTEGER,source_mtime INTEGER,seen_job INTEGER,PRIMARY KEY(root_id,source_key));
CREATE INDEX IF NOT EXISTS member_photo ON members(photo_id);
CREATE TABLE IF NOT EXISTS suppressed(root_id INTEGER,source_key TEXT,hash TEXT,PRIMARY KEY(root_id,source_key,hash));
CREATE TABLE IF NOT EXISTS recycle_intents(photo_id INTEGER PRIMARY KEY REFERENCES photos(id));
CREATE TABLE IF NOT EXISTS bands(bucket INTEGER,photo_id INTEGER REFERENCES photos(id),PRIMARY KEY(bucket,photo_id));
CREATE INDEX IF NOT EXISTS bands_photo ON bands(photo_id);
CREATE TABLE IF NOT EXISTS similar(a INTEGER REFERENCES photos(id),b INTEGER REFERENCES photos(id),PRIMARY KEY(a,b));
CREATE INDEX IF NOT EXISTS similar_b ON similar(b);
CREATE TABLE IF NOT EXISTS reviews(a INTEGER,b INTEGER,PRIMARY KEY(a,b));
CREATE INDEX IF NOT EXISTS reviews_b ON reviews(b);
CREATE TABLE IF NOT EXISTS jobs(id INTEGER PRIMARY KEY AUTOINCREMENT,root_id INTEGER REFERENCES roots(id),state TEXT DEFAULT 'queued',
 phase TEXT DEFAULT 'Discovering',done INTEGER DEFAULT 0,total INTEGER DEFAULT 0,errors INTEGER DEFAULT 0,
 message TEXT DEFAULT '', discovery_ok INTEGER DEFAULT 1, face_cursor INTEGER DEFAULT 0);
CREATE INDEX IF NOT EXISTS job_state ON jobs(state,id);
CREATE TABLE IF NOT EXISTS work_files(id INTEGER PRIMARY KEY AUTOINCREMENT,job_id INTEGER REFERENCES jobs(id) ON DELETE CASCADE,
 path TEXT NOT NULL,completed INTEGER DEFAULT 0,UNIQUE(job_id,path));
CREATE INDEX IF NOT EXISTS pending_files ON work_files(job_id,completed,id);
CREATE TABLE IF NOT EXISTS analysis_batches(job_id INTEGER PRIMARY KEY REFERENCES jobs(id) ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS analysis_tasks(job_id INTEGER REFERENCES jobs(id) ON DELETE CASCADE,
 photo_id INTEGER REFERENCES photos(id),PRIMARY KEY(job_id,photo_id)) WITHOUT ROWID;
"""

PHOTO_FIELDS = ("id", "name", "path", "folder", "captured", "width", "height", "bytes", "format")
EXACT = """SELECT p.id a,q.id b FROM
 (SELECT hash,MIN(id) first_id FROM photos WHERE available=1 GROUP BY hash HAVING COUNT(*)>1) g
 JOIN photos p ON p.id=g.first_id JOIN photos q ON q.available=1 AND q.hash=g.hash AND q.id>p.id
 LEFT JOIN reviews r ON r.a=p.id AND r.b=q.id WHERE r.a IS NULL"""
SIMILAR = """SELECT s.a,s.b FROM similar s JOIN photos p ON p.id=s.a AND p.available=1
 JOIN photos q ON q.id=s.b AND q.available=1 LEFT JOIN reviews r ON r.a=s.a AND r.b=s.b WHERE r.a IS NULL"""
OK = {"ok": True}


def transfer_person_rules(db, source_id, target_id):
    albums.merge_person(db, source_id, target_id)
    match_notice.merge_person(db, source_id, target_id)


def setup_search(db):
    # External-content FTS indices avoid storing a second copy of every path.
    for index, table, columns in (
        ("photo_search", "photos", ("path", "captured")),
        ("person_search", "people", ("name",)),
    ):
        names = ",".join(columns)
        new = ",".join("new." + c for c in columns)
        old = ",".join("old." + c for c in columns)
        changed = " OR ".join("old." + c + " IS NOT new." + c for c in columns)
        db.executescript(
            f"""
            CREATE VIRTUAL TABLE IF NOT EXISTS {index} USING fts5({names},content='{table}',content_rowid='id',tokenize='trigram');
            CREATE TRIGGER IF NOT EXISTS {index}_ins AFTER INSERT ON {table} BEGIN
              INSERT INTO {index}(rowid,{names}) VALUES(new.id,{new}); END;
            CREATE TRIGGER IF NOT EXISTS {index}_del AFTER DELETE ON {table} BEGIN
              INSERT INTO {index}({index},rowid,{names}) VALUES('delete',old.id,{old}); END;
            CREATE TRIGGER IF NOT EXISTS {index}_upd AFTER UPDATE ON {table} WHEN {changed} BEGIN
              INSERT INTO {index}({index},rowid,{names}) VALUES('delete',old.id,{old});
              INSERT INTO {index}(rowid,{names}) VALUES(new.id,{new}); END;
        """
        )
    if not db.execute("SELECT 1 FROM settings WHERE key='trigram_v1'").fetchone():
        for index in ("photo_search", "person_search"):
            db.execute(f"INSERT INTO {index}({index}) VALUES('rebuild')")
        db.execute("INSERT INTO settings VALUES('trigram_v1','1')")


def connect(path):
    conn = sqlite3.connect(path, timeout=25)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA synchronous=NORMAL")
    return conn


def photo_dict(row):
    return {key: row[key] for key in PHOTO_FIELDS}


def page(params):
    return min(300, max(1, int(params.get("limit", 100)))), max(0, int(params.get("offset", 0)))


def active_photo(db, photo_id):
    row = db.execute("SELECT * FROM photos WHERE id=? AND available=1", (int(photo_id),)).fetchone()
    if not row:
        raise ValueError("This photo is no longer available. Rescan its folder.")
    return row


def checked_file(row, verify_hash=False):
    file = Path(row["path"])
    if not file.is_file() or media.reparse(file) or media.key(file.resolve()) != row["path_key"]:
        raise ValueError("The file is missing or has become a link. Rescan its folder.")
    if media.signature(file) != (row["bytes"], row["mtime"]) or (
        verify_hash and media.file_hash(file) != row["hash"]
    ):
        raise ValueError("A file changed since it was indexed. Rescan before continuing.")
    return file


def confirmed_pair(db, left, right):
    a, b = sorted((int(left), int(right)))
    if a == b or db.execute("SELECT 1 FROM reviews WHERE a=? AND b=?", (a, b)).fetchone():
        raise ValueError("This pair is no longer awaiting review.")
    first, second = active_photo(db, a), active_photo(db, b)
    if (
        first["hash"] != second["hash"]
        and not db.execute("SELECT 1 FROM similar WHERE a=? AND b=?", (a, b)).fetchone()
    ):
        raise ValueError("These files are no longer a matched pair.")
    return first, second


NO_RECYCLE_BIN = (
    "Windows can't move files on this drive to the Recycle Bin, so Stillroom left it in place. "
    "Delete it yourself if you no longer need it."
)


def _bitbucket_settings(volume):
    """Return (NukeOnDelete, MaxCapacity MB) for a volume GUID path, when recorded."""
    import winreg

    guid = volume.rstrip("\\").rsplit("Volume", 1)[-1]
    base = r"Software\Microsoft\Windows\CurrentVersion\Explorer\BitBucket"
    values = {}
    # The per-volume setting wins; the global key covers older Windows layouts.
    for key in (base + "\\Volume\\" + guid, base):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as handle:
                for name in ("NukeOnDelete", "MaxCapacity"):
                    if name not in values:
                        with contextlib.suppress(OSError):
                            values[name] = int(winreg.QueryValueEx(handle, name)[0])
        except OSError:
            continue
    return values.get("NukeOnDelete", 0), values.get("MaxCapacity")


def recycle_supported(path, size):
    """Refuse files Windows would silently delete permanently instead of recycling."""
    if os.name != "nt":
        return
    import win32file

    root = os.path.splitdrive(os.path.abspath(path))[0] + "\\"
    if win32file.GetDriveType(root) in (win32file.DRIVE_REMOTE, win32file.DRIVE_REMOVABLE):
        raise ValueError(NO_RECYCLE_BIN)
    try:
        volume = win32file.GetVolumeNameForVolumeMountPoint(root)
    except Exception:
        raise ValueError(NO_RECYCLE_BIN)
    nuke, capacity = _bitbucket_settings(volume)
    if nuke:
        raise ValueError(NO_RECYCLE_BIN)
    if capacity is not None and size > capacity * 1024 * 1024:
        raise ValueError(
            "This file is larger than the Recycle Bin allows on its drive, so Stillroom left it in place."
        )


def recycle_file(path):
    if os.name == "nt":
        # This implementation uses IFileOperation with FOFX_RECYCLEONDELETE.
        from send2trash.win.modern import send2trash
    else:
        from send2trash import send2trash
    send2trash(str(path))


def finish_recycle(db, photo_id):
    db.execute(
        """INSERT OR IGNORE INTO suppressed SELECT m.root_id,m.source_key,m.source_hash FROM members m
        JOIN roots r ON r.id=m.root_id WHERE m.photo_id=? AND r.mode='copy'""",
        (photo_id,),
    )
    db.execute("UPDATE photos SET available=0 WHERE id=?", (photo_id,))
    db.execute("DELETE FROM recycle_intents WHERE photo_id=?", (photo_id,))


def recycle_checked(db, selected, kept):
    from media import guarded_original

    # Windows denies writes and renames to the keeper throughout the shell
    # operation. A second file handle verifies the selected bytes just before
    # recycling. Physical hard links already share their underlying storage.
    with (
        guarded_original(kept, allow_delete=False) as (keeper, _),
        guarded_original(selected, allow_delete=True) as (removed, _),
    ):
        if os.path.samefile(keeper, removed):
            raise ValueError("These paths already share the same file on disk.")
        recycle_supported(removed, selected["bytes"])
        db.execute("INSERT INTO recycle_intents VALUES(?)", (selected["id"],))
        db.commit()
        try:
            recycle_file(removed)
        except Exception:
            if removed.exists():
                db.execute("DELETE FROM recycle_intents WHERE photo_id=?", (selected["id"],))
            else:
                finish_recycle(db, selected["id"])
            db.commit()
            raise
    if removed.exists():
        db.execute("DELETE FROM recycle_intents WHERE photo_id=?", (selected["id"],))
        db.commit()
        raise OSError("Windows did not recycle the selected file.")
    finish_recycle(db, selected["id"])
    db.commit()


NEWER_LIBRARY = (
    "This library was last opened by a newer version of Stillroom. "
    "Install that version or newer to open it. Nothing has been changed."
)
# Methods that queue or release scanner work, so the background thread wakes at once.
WAKES_SCANNER = {"import", "phone_start", "rescan", "rescan_root", "pause", "resume"}
ALBUM_METHODS = (
    "albums",
    "create_album",
    "update_album",
    "delete_album",
    "album_add",
    "album_remove",
)
TIMELINE_EDITS = ("set_photo_flag", "correct_photo_dates", "set_stack_pick")
TRANSFERS = {"library_backup": "backup", "library_restore": "restore", "album_export": "export"}


def in_read(db, read):
    """Run a read inside one transaction so all its queries see the same snapshot."""
    db.execute("BEGIN")
    return read(db)


def backup_info(p):
    info = storage.read_manifest(storage.directory(p.get("backup")))
    return {"photos": info["photos"], "originals": info["originals"]}


class Catalogue:
    def __init__(self, data_dir, models_dir, on_change=None):
        self.data = Path(data_dir).resolve()
        self.models = Path(models_dir).resolve()
        for folder in (
            self.data,
            self.data / "thumbs",
            self.data / "previews",
            self.data / "faces",
        ):
            folder.mkdir(parents=True, exist_ok=True)
        self.database = self.data / "catalogue.sqlite3"
        with contextlib.closing(connect(self.database)) as db:
            schema_version.require_supported(db, NEWER_LIBRARY)
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(SCHEMA)
            faces.init_schema(db)
            match_notice.init_schema(db)
            db.executescript(albums.SCHEMA)
            tags.init_schema(db)
            db.executescript(timeline.SCHEMA)
            db.executescript(video_media.SCHEMA)
            albums.init_rules(db)
            setup_search(db)
            text_index.init(db)
            self.text_index = text_index.TextIndex(self, db)
            self.derivatives = derivatives.Upgrade(self)
            db.executescript(places.SCHEMA)
            db.executescript(memories.SCHEMA)
            self.metadata = places.Backfill(self)
            previous = db.execute(
                "SELECT value FROM settings WHERE key='semantic_version'"
            ).fetchone()
            if previous is None or previous[0] != tags.MODEL_VERSION:
                count = db.execute("SELECT COUNT(*) FROM photos WHERE available=1").fetchone()[0]
                if (
                    count
                    and not db.execute(
                        "SELECT 1 FROM jobs WHERE root_id IS NULL AND state IN ('active','queued')"
                    ).fetchone()
                ):
                    db.execute(
                        "INSERT INTO jobs(root_id,phase,total) VALUES(NULL,'Adding visual tags',?)",
                        (count,),
                    )
                db.execute(
                    "INSERT OR REPLACE INTO settings VALUES('semantic_version',?)",
                    (tags.MODEL_VERSION,),
                )
            db.execute("INSERT OR IGNORE INTO settings VALUES('library',?)", (uuid4().hex,))
            db.execute("INSERT OR IGNORE INTO settings VALUES('paused','0')")
            self.token = db.execute("SELECT value FROM settings WHERE key='library'").fetchone()[0]
            for row in db.execute(
                "SELECT p.id,p.path FROM photos p JOIN recycle_intents t ON t.photo_id=p.id"
            ).fetchall():
                if Path(row["path"]).exists():
                    db.execute("DELETE FROM recycle_intents WHERE photo_id=?", (row["id"],))
                else:
                    finish_recycle(db, row["id"])
            schema_version.stamp(db)
            db.commit()
        self.wake = threading.Event()
        self.stop = threading.Event()
        self.notify = on_change or (lambda *domains: None)
        self.bulk_plan = None
        self.routes = self._build_routes()
        self.match_batches = match_bulk.MatchBatches()
        self.transfers = storage.Transfers(self)
        self.phone = phone_transfer.Receiver(self)
        self.files_lock = threading.RLock()
        self.status_lock = threading.Lock()
        self.status_watch = sqlite3.connect(self.database, check_same_thread=False)
        self.status_version = None
        self.status_value = None
        self.memories_key = None
        self.memories_value = None
        self.engine = None
        self.tagger = None
        from scanning import run_scanner

        self.thread = threading.Thread(
            target=run_scanner, args=(self,), name="stillroom-index", daemon=True
        )
        self.thread.start()

    def close(self):
        self.phone.stop()
        self.stop.set()
        self.wake.set()
        self.thread.join(timeout=8)
        if not self.thread.is_alive():
            self.text_index.close()
        with self.status_lock:
            self.status_watch.close()

    def import_root(self, db, params):
        mode = params.get("mode")
        if mode not in ("index", "copy"):
            raise ValueError("Choose an import mode.")
        raw = params.get("path")
        if not isinstance(raw, str) or not raw.strip() or not Path(raw).is_absolute():
            raise ValueError("Select an absolute source folder.")
        source = Path(raw).resolve(strict=True)
        if not source.is_dir() or source.is_relative_to(self.data):
            raise ValueError("Select a photo folder outside Stillroom's application data.")
        dest = ""
        if mode == "copy":
            raw_dest = params.get("destination")
            if not isinstance(raw_dest, str) or not Path(raw_dest).is_absolute():
                raise ValueError("Select a destination folder.")
            target = Path(raw_dest).resolve(strict=True)
            if (
                not target.is_dir()
                or target.is_relative_to(source)
                or source.is_relative_to(target)
                or target.is_relative_to(self.data)
            ):
                raise ValueError(
                    "Choose separate source and destination folders, outside each other and application data."
                )
            dest = str(target)
        index = (media.key(source), mode, media.key(dest) if dest else "")
        db.execute(
            "INSERT OR IGNORE INTO roots(path,path_key,mode,destination,dest_key) VALUES(?,?,?,?,?)",
            (str(source), index[0], mode, dest, index[2]),
        )
        rid = db.execute(
            "SELECT id FROM roots WHERE path_key=? AND mode=? AND dest_key=?", index
        ).fetchone()[0]
        self.enqueue(db, rid)
        return OK

    @staticmethod
    def enqueue(db, root_id):
        if not db.execute(
            "SELECT 1 FROM jobs WHERE root_id=? AND state IN ('queued','active')", (root_id,)
        ).fetchone():
            db.execute("INSERT INTO jobs(root_id) VALUES(?)", (root_id,))
            return True
        return False

    def status(self, db):
        # data_version on one long-lived observer changes on every commit from
        # either connection. Idle polling therefore needs no table aggregation.
        with self.status_lock:
            version = self.status_watch.execute("PRAGMA data_version").fetchone()[0]
            if version != self.status_version:
                self.status_value = self._read_status(db)
                self.status_version = version
            return self.status_value

    def memories(self, db, params):
        # Memories score the whole library (about 0.6 s at 50,000 photos), so the last
        # answer is reused until a commit changes the catalogue, as status does above.
        today = memories.parse_today(params)
        with self.status_lock:
            key = (today, self.status_watch.execute("PRAGMA data_version").fetchone()[0])
        if key != self.memories_key:
            self.memories_value = memories.memories(db, today)
            self.memories_key = key
        return self.memories_value

    def _read_status(self, db):
        roots = [
            dict(r)
            for r in db.execute(
                """SELECT r.id,r.path,r.mode,r.destination,
            (SELECT CASE WHEN j.errors>0 THEN j.message END FROM jobs j WHERE j.root_id=r.id
             AND j.state IN ('complete','failed') ORDER BY j.id DESC LIMIT 1) lastError
            FROM roots r ORDER BY r.id"""
            )
        ]
        job = db.execute(
            "SELECT * FROM jobs WHERE state IN ('active','queued') ORDER BY id LIMIT 1"
        ).fetchone()
        pending = job is not None
        if not job:
            job = db.execute("SELECT * FROM jobs ORDER BY id DESC LIMIT 1").fetchone()
        details = {"state": "idle", "phase": "", "done": 0, "total": 0, "errors": 0, "message": ""}
        if job:
            paused = (
                db.execute("SELECT value FROM settings WHERE key='paused'").fetchone()[0] == "1"
            )
            details.update({k: job[k] for k in ("phase", "done", "total", "errors", "message")})
            details["state"] = (
                ("paused" if paused else "running")
                if pending
                else ("error" if job["state"] == "failed" else "idle")
            )
        counts = [
            db.execute("SELECT COUNT(*) FROM (" + sql + ")").fetchone()[0]
            for sql in (EXACT, SIMILAR)
        ]
        people = db.execute(
            "SELECT COUNT(DISTINCT f.person_id) FROM unignored_faces f JOIN photos p ON p.id=f.photo_id "
            "WHERE p.available=1 AND NOT EXISTS(SELECT 1 FROM hidden_people h WHERE h.person_id=f.person_id)"
        ).fetchone()[0]
        return {
            "total": db.execute(
                "SELECT COUNT(*) FROM photos p WHERE available=1 AND " + video_media.PRIMARY_ITEM
            ).fetchone()[0],
            "roots": roots,
            "job": details,
            "people": people,
            "exact": counts[0],
            "similar": counts[1],
        }

    def photo_source(self, db, params):
        parts = ["p.available=1"]
        if params.get("album") is None:
            parts.append(video_media.PRIMARY_ITEM)
        values = []
        if params.get("album") is not None:
            values.append(albums.require_album(db, params["album"]))
            parts.append("p.id IN (SELECT photo_id FROM album_members WHERE album_id=?)")
        if params.get("folder"):
            parts.append("p.folder_key=?")
            values.append(media.key(params["folder"]))
        if params.get("person"):
            parts.append(
                "EXISTS(SELECT 1 FROM unignored_faces f WHERE f.photo_id=p.id AND f.person_id=?)"
            )
            values.append(int(params["person"]))
        if params.get("tag"):
            parts.append(
                """p.hash IN (SELECT t.content_hash FROM photo_tags t JOIN tag_scans s USING(content_hash)
                        WHERE t.name=? COLLATE NOCASE AND s.model_version=?)"""
            )
            values.extend((str(params["tag"]), tags.MODEL_VERSION))
        for term in str(params.get("query") or "").split()[:20]:
            if len(term) >= 3 and "\x00" not in term:
                literal = '"' + term.replace('"', '""') + '"'
                parts.append(
                    """p.id IN (
                    SELECT rowid FROM photo_search WHERE photo_search MATCH ?
                    UNION SELECT f.photo_id FROM unignored_faces f WHERE f.person_id IN
                    (SELECT rowid FROM person_search WHERE person_search MATCH ?)
                    UNION SELECT pp.id FROM photo_tags t JOIN tag_scans s USING(content_hash)
                    JOIN photos pp ON pp.available=1 AND pp.hash=t.content_hash
                    WHERE s.model_version=? AND instr(lower(t.name),lower(?))>0
                    UNION SELECT pp.id FROM ocr_search o JOIN photos pp ON pp.hash=o.content_hash WHERE ocr_search MATCH ?
                    UNION SELECT l.photo_id FROM photo_locations l JOIN places pl ON pl.id=l.place_id WHERE instr(lower(pl.label),lower(?))>0)"""
                )
                values.extend([literal, literal, tags.MODEL_VERSION, term, literal, term])
                continue
            escaped = term.replace("!", "!!").replace("%", "!%").replace("_", "!_")
            text = "%" + escaped + "%"
            parts.append(
                """(p.path LIKE ? ESCAPE '!' OR p.captured LIKE ? ESCAPE '!' OR EXISTS
              (SELECT 1 FROM unignored_faces f JOIN people g ON g.id=f.person_id WHERE f.photo_id=p.id AND g.name LIKE ? ESCAPE '!')
              OR p.hash IN (SELECT t.content_hash FROM photo_tags t JOIN tag_scans s USING(content_hash)
              WHERE s.model_version=? AND t.name LIKE ? ESCAPE '!')
              OR p.hash IN (SELECT content_hash FROM ocr_search WHERE content LIKE ? ESCAPE '!')
              OR p.id IN (SELECT l.photo_id FROM photo_locations l JOIN places pl ON pl.id=l.place_id WHERE pl.label LIKE ? ESCAPE '!'))"""
            )
            values.extend([text, text, text, tags.MODEL_VERSION, text, text, text])
        places.photo_filter(parts, values, params)
        if any(params.get(key) for key in ("personIds", "tags", "dateFrom", "dateTo")):
            albums.filter_rules(parts, values, params)
        return " FROM photos p WHERE " + " AND ".join(parts), values

    def photos(self, db, params):
        db.execute("BEGIN")
        source, values = self.photo_source(db, params)
        total = db.execute("SELECT COUNT(*)" + source, values).fetchone()[0]
        direction = "ASC" if params.get("order") == "oldest" else "DESC"
        rows = db.execute(
            "SELECT p.*"
            + source
            + f" ORDER BY p.captured {direction},p.id {direction} LIMIT ? OFFSET ?",
            (*values, *page(params)),
        )
        return {"items": [photo_dict(r) for r in rows], "total": total}

    def duplicates(self, db, params):
        sql = {"exact": EXACT, "similar": SIMILAR}.get(params.get("kind"))
        if not sql:
            raise ValueError("Choose exact or similar comparisons.")
        count = db.execute("SELECT COUNT(*) FROM (" + sql + ")").fetchone()[0]
        pairs = db.execute(
            "SELECT a,b FROM (" + sql + ") ORDER BY a,b LIMIT ? OFFSET ?", page(params)
        ).fetchall()
        ids = set(value for pair in pairs for value in pair)
        items = {}
        if ids:
            rows = db.execute(
                "SELECT * FROM photos WHERE id IN (" + ",".join("?" * len(ids)) + ")", tuple(ids)
            )
            items = {row["id"]: photo_dict(row) for row in rows}
        return {"items": [{"a": items[a], "b": items[b]} for a, b in pairs], "total": count}

    def request(self, method, params):
        with contextlib.closing(connect(self.database)) as db:
            result = self.dispatch(db, method, params)
            db.commit()
        if method in WAKES_SCANNER:
            self.wake.set()
        return result

    def dispatch(self, db, method, p):
        handler = self.routes.get(method)
        if handler is None:
            raise ValueError("Unknown library operation.")
        return handler(db, method, p)

    def _build_routes(self):
        """Map each method name to exactly one handler(db, method, params)."""
        routes = {}

        def add(names, handler):
            for name in names:
                if name in routes:
                    raise RuntimeError(f"Library method {name} has two handlers.")
                routes[name] = handler

        # Feature modules that route their own methods.
        add(ALBUM_METHODS, lambda db, m, p: albums.dispatch(db, m, p))
        add(memories.WRITES, lambda db, m, p: memories.dispatch(db, m, p))
        add(places.READS | places.WRITES, lambda db, m, p: places.dispatch(self, db, m, p))
        add(
            people_review.READS | people_review.WRITES,
            lambda db, m, p: people_review.dispatch(db, self, m, p),
        )
        add(TIMELINE_EDITS, lambda db, m, p: timeline.edit(db, m, p))
        # Library browsing.
        add(["status"], lambda db, m, p: self.status(db))
        add(["memories"], lambda db, m, p: self.memories(db, p))
        add(["photos"], lambda db, m, p: self.photos(db, p))
        add(["photo"], lambda db, m, p: self.photo(db, p))
        add(["timeline_index"], lambda db, m, p: self.timeline_index(db, p))
        add(["timeline_items"], lambda db, m, p: self.timeline_items(db, p))
        add(["folders"], lambda db, m, p: self.folders(db))
        add(["tags"], lambda db, m, p: tags.list_tags(db))
        add(["video_source"], lambda db, m, p: self.video_source(db, p))
        # Sources and scanning.
        add(["import"], lambda db, m, p: self.import_root(db, p))
        add(["remove_root"], lambda db, m, p: self.remove_root(db, p))
        add(["rescan"], lambda db, m, p: self.rescan(db))
        add(["rescan_root"], lambda db, m, p: self.rescan_root(db, p))
        add(("pause", "resume"), lambda db, m, p: self.set_paused(db, m == "pause"))
        # Duplicates.
        add(["duplicates"], lambda db, m, p: self.duplicates(db, p))
        add(("keep_both", "recycle"), self.review_pair)
        add(["bulk_exact_preview"], lambda db, m, p: self.bulk_exact_preview(db))
        add(["bulk_exact_recycle"], lambda db, m, p: self.bulk_exact_recycle(db, p))
        # Backup, restore, export, text indexing and phone transfer.
        add(TRANSFERS, lambda db, m, p: self.transfers.start(TRANSFERS[m], p))
        add(["storage_status"], lambda db, m, p: self.transfers.status())
        add(["cancel_prepared_restore"], lambda db, m, p: self.transfers.cancel_restore())
        add(["backup_info"], lambda db, m, p: backup_info(p))
        add(["ocr_configure"], lambda db, m, p: self.text_index.configure(db, p))
        add(["ocr_status"], lambda db, m, p: self.text_index.status(db))
        add(["phone_start"], lambda db, m, p: self.phone_start(db, p))
        add(["phone_status"], lambda db, m, p: self.phone.status())
        add(["phone_stop"], lambda db, m, p: self.phone.stop())
        # People and face suggestions.
        add(["people"], lambda db, m, p: faces.people(db))
        add(["person_faces"], lambda db, m, p: faces.person_faces(db, int(p["id"])))
        add(["face_suggestions"], lambda db, m, p: self.face_suggestions(db, p))
        add(["review_face_suggestion"], lambda db, m, p: self.review_face_suggestion(db, p))
        add(["rescan_unnamed_faces"], lambda db, m, p: in_read(db, match_notice.rescan))
        add(["match_suggestion_summary"], lambda db, m, p: in_read(db, match_notice.summary))
        add(["mark_match_suggestions_seen"], self.mark_match_suggestions_seen)
        add(["preview_match_batch"], self.preview_match_batch)
        add(["accept_match_batch"], self.accept_match_batch)
        add(("name_person", "merge_people", "split_face"), self.edit_people)
        return routes

    # Library browsing.

    def photo(self, db, p):
        with self.files_lock:
            row = active_photo(db, p["id"])
            original = checked_file(row)
            movie = video_media.detail(db, row["id"])
            preview = self.data / "previews" / (str(row["id"]) + ".jpg")
            if movie.get("videoId") != row["id"] and not preview.is_file():
                media.atomic_jpeg(media.read_image(original, 2400), preview, 90)
            return {
                **photo_dict(row),
                "tags": tags.for_photo(db, row["id"]),
                "location": places.photo_location(db, row["id"]),
                **movie,
            }

    def timeline_index(self, db, p):
        db.execute("BEGIN")
        source, values = self.photo_source(db, p)
        return timeline.index(db, p, source, values)

    @staticmethod
    def timeline_items(db, p):
        db.execute("BEGIN")
        return timeline.items(db, timeline.ids(p), photo_dict)

    @staticmethod
    def folders(db):
        return [
            dict(r)
            for r in db.execute(
                "SELECT folder path,COUNT(*) count FROM photos p WHERE available=1 AND "
                + video_media.PRIMARY_ITEM
                + " GROUP BY folder_key ORDER BY folder_key"
            )
        ]

    def video_source(self, db, p):
        with self.files_lock:
            row = active_photo(db, p["id"])
            if not db.execute(
                "SELECT 1 FROM video_files WHERE photo_id=?", (row["id"],)
            ).fetchone():
                raise ValueError("Choose an indexed video.")
            path = checked_file(row)
            return {
                "path": str(path),
                "mime": video_media.FORMATS[path.suffix.lower()],
                "bytes": row["bytes"],
            }

    # Sources and scanning.

    def remove_root(self, db, p):
        rid = int(p["id"])
        with self.files_lock:
            db.execute("BEGIN IMMEDIATE")
            if db.execute(
                "SELECT 1 FROM jobs WHERE root_id=? AND state IN ('queued','active')", (rid,)
            ).fetchone():
                raise ValueError(
                    "This folder is being scanned. Finish or resume its scan before removing it."
                )
            db.execute(
                """UPDATE photos SET available=0 WHERE id IN
              (SELECT m.photo_id FROM members m WHERE m.root_id=? AND NOT EXISTS
              (SELECT 1 FROM members shared WHERE shared.photo_id=m.photo_id AND shared.root_id<>?))""",
                (rid, rid),
            )
            db.execute("DELETE FROM members WHERE root_id=?", (rid,))
            db.execute("DELETE FROM suppressed WHERE root_id=?", (rid,))
            db.execute("DELETE FROM jobs WHERE root_id=?", (rid,))
            db.execute("DELETE FROM roots WHERE id=?", (rid,))
            db.commit()
        return OK

    def rescan(self, db):
        for row in db.execute("SELECT id FROM roots").fetchall():
            self.enqueue(db, row[0])
        return OK

    def rescan_root(self, db, p):
        rid = int(p["id"])
        exists = db.execute("SELECT 1 FROM roots WHERE id=?", (rid,)).fetchone()
        return {"ok": True, "queued": bool(exists and self.enqueue(db, rid))}

    @staticmethod
    def set_paused(db, paused):
        # Pausing only applies while a scan is waiting or running; resuming always clears it.
        if (
            not paused
            or db.execute("SELECT 1 FROM jobs WHERE state IN ('active','queued')").fetchone()
        ):
            db.execute("UPDATE settings SET value=? WHERE key='paused'", ("1" if paused else "0",))
        return OK

    # Duplicates.

    def review_pair(self, db, method, p):
        with self.files_lock:
            db.execute("BEGIN IMMEDIATE")
            if method == "keep_both":
                a, b = confirmed_pair(db, p["a"], p["b"])
                db.execute("INSERT INTO reviews(a,b) VALUES(?,?)", (a["id"], b["id"]))
            else:
                a, b = confirmed_pair(db, p["id"], p["keepId"])
                selected = a if a["id"] == int(p["id"]) else b
                kept = b if selected["id"] == a["id"] else a
                recycle_checked(db, selected, kept)
            db.commit()
        return OK

    def bulk_exact_preview(self, db):
        from cleanup import ExactPlan

        self.bulk_plan = ExactPlan(db)
        return self.bulk_plan.summary

    def bulk_exact_recycle(self, db, p):
        if self.bulk_plan is None:
            raise ValueError("Review a cleanup preview before recycling.")
        return self.bulk_plan.execute(self, db, p["token"], p.get("limit"))

    # Phone transfer.

    def phone_start(self, db, p):
        with self.phone.lock:
            if self.phone.server:
                raise ValueError("Stop the current transfer first.")
            transfer = self.transfers.status()
            if (
                transfer.get("operation") in ("backup", "restore")
                and transfer["state"] == "running"
                or (self.data / "restore-pending.json").exists()
            ):
                raise ValueError("Finish backing up or restoring before opening a phone transfer.")
            self.import_root(db, {"mode": "index", "path": p.get("path")})
            folder = Path(p["path"]).resolve(strict=True)
            rid = db.execute(
                "SELECT id FROM roots WHERE path_key=? AND mode='index'", (media.key(folder),)
            ).fetchone()[0]
            return self.phone.start(
                folder, rid, os.getenv("STILLROOM_PHONE_LOOPBACK") and "127.0.0.1"
            )

    # People and face suggestions.

    @staticmethod
    def face_suggestions(db, p):
        db.execute("BEGIN")
        return faces.find_suggestions(
            db,
            p["id"],
            p.get("limit", 24),
            new_first=p.get("newFirst", False),
            retain_face_ids=p.get("retainFaceIds", []),
            strength=p.get("strength", "strong"),
            offset=p.get("offset", 0),
        )

    def review_face_suggestion(self, db, p):
        with self.files_lock:
            db.execute("BEGIN IMMEDIATE")
            return faces.review_suggestion(
                db,
                p["id"],
                p["faceId"],
                p["sourcePersonId"],
                p["decision"],
                photo_hash=p.get("photoHash"),
                undo_token=p.get("undoToken"),
            )

    def mark_match_suggestions_seen(self, db, method, p):
        with self.files_lock:
            db.execute("BEGIN IMMEDIATE")
            return match_notice.mark_seen(db, p["id"], p["faceIds"])

    def preview_match_batch(self, db, method, p):
        with self.files_lock:
            db.execute("BEGIN")
            return self.match_batches.preview(db, p["id"])

    def accept_match_batch(self, db, method, p):
        with self.files_lock:
            db.execute("BEGIN IMMEDIATE")
            return self.match_batches.accept(db, p["id"], p["token"])

    def edit_people(self, db, method, p):
        with self.files_lock:
            if method == "name_person":
                result = faces.name_person(
                    db, int(p["id"]), p["name"], on_merge=transfer_person_rules
                )
            elif method == "merge_people":
                result = faces.merge_people(
                    db, int(p["sourceId"]), int(p["targetId"]), on_merge=transfer_person_rules
                )
            else:
                result = faces.split_face(db, int(p["faceId"]))
            db.commit()
            return result
