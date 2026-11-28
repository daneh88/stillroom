"""Use the installed Windows OCR language during spare scanner time."""

import json
import os
from pathlib import Path
import subprocess
import tempfile
from threading import Event

import media


def init(db):
    db.execute(
        "CREATE VIRTUAL TABLE IF NOT EXISTS ocr_search USING fts5(content_hash UNINDEXED,content,tokenize='trigram')"
    )
    db.execute(
        "CREATE TABLE IF NOT EXISTS ocr_checked(digest TEXT PRIMARY KEY,error TEXT NOT NULL)"
    )


class TextIndex:
    def __init__(self, app, db):
        self.app = app
        self.enabled = bool(
            db.execute("SELECT 1 FROM settings WHERE key='ocr_enabled' AND value='1'").fetchone()
        )
        self.pending = Event()
        self.pending.set()
        self.process = None
        self.problem = ""

    def configure(self, db, p):
        value = p.get("enabled")
        if type(value) is not bool:
            raise ValueError("Choose whether to index text.")
        db.execute(
            "INSERT OR REPLACE INTO settings VALUES('ocr_enabled',?)", ("1" if value else "0",)
        )
        if value:
            db.execute("DELETE FROM ocr_checked WHERE error<>''")
        db.commit()
        self.enabled = value
        self.problem = ""
        self.pending.set()
        self.app.wake.set()
        return {"ok": True}

    def status(self, db):
        total, done, errors = db.execute(
            """SELECT COUNT(*),COUNT(c.digest),COALESCE(SUM(c.error<>''),0) FROM
          (SELECT DISTINCT hash FROM photos p WHERE available=1 AND NOT EXISTS(SELECT 1 FROM video_files v WHERE v.photo_id=p.id)) p
          LEFT JOIN ocr_checked c ON c.digest=p.hash"""
        ).fetchone()
        return dict(
            enabled=self.enabled, total=total, done=done, errors=errors, problem=self.problem
        )

    def close(self):
        process = self.process
        if process:
            process.stdin.close()
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
            process.stdout.close()
            self.process = None

    def start(self):
        shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
        script = Path(__file__).with_name("read-text.ps1")
        self.process = subprocess.Popen(
            [
                str(shell),
                "-NoLogo",
                "-NoProfile",
                "-NonInteractive",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(script),
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        result = json.loads(self.process.stdout.readline() or "{}")
        if not result.get("ready"):
            raise RuntimeError(result.get("error", "Windows text recognition could not start."))

    def step(self, db):
        if not self.enabled or self.problem or not self.pending.is_set():
            if self.process:
                self.close()
            return False
        if db.execute("SELECT value FROM settings WHERE key='paused'").fetchone()[0] == "1":
            return False
        self.pending.clear()
        rows = db.execute(
            """SELECT p.id,p.hash,p.path,p.bytes,p.mtime FROM photos p WHERE p.available=1
            AND NOT EXISTS(SELECT 1 FROM video_files v WHERE v.photo_id=p.id)
            AND NOT EXISTS(SELECT 1 FROM ocr_checked c WHERE c.digest=p.hash)
            GROUP BY p.hash LIMIT 8"""
        ).fetchall()
        if not rows:
            self.close()
            return False
        try:
            if not self.process:
                self.start()
            for row in rows:
                if self.app.stop.is_set() or not self.enabled:
                    break
                error = text = ""
                try:
                    path = Path(row["path"])
                    if media.signature(path) != (row["bytes"], row["mtime"]):
                        raise ValueError("File changed since import")
                    with tempfile.TemporaryDirectory(dir=self.app.data) as tmp:
                        resized = Path(tmp) / "text.png"
                        media.read_image(path, 2400).save(resized)
                        self.process.stdin.write(json.dumps(str(resized)) + "\n")
                        self.process.stdin.flush()
                        reply = json.loads(self.process.stdout.readline() or "{}")
                        if "text" not in reply:
                            raise ValueError(reply.get("error", "No response from Windows OCR"))
                        text = reply["text"].strip()
                except (OSError, ValueError) as e:
                    if self.process.poll() is not None:
                        raise RuntimeError("Windows text recognition stopped.") from e
                    error = str(e)
                with db:
                    if text:
                        db.execute(
                            "INSERT INTO ocr_search(content_hash,content) VALUES(?,?)",
                            (row["hash"], text),
                        )
                    db.execute(
                        "INSERT OR REPLACE INTO ocr_checked VALUES(?,?)", (row["hash"], error)
                    )
            self.pending.set()
        except Exception as e:
            self.problem = str(e)
            self.close()
        self.app.notify("text_index")
        return True
