"""An owner-started, temporary inbox for a phone on the same Wi-Fi network."""

import contextlib
import hmac
import ipaddress
import json
import os
from pathlib import Path
import secrets
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, parse_qs
from uuid import uuid4

from PIL import Image
import media
import video_media

MAX_BYTES = 8 * 1024**3
LIFETIME = 30 * 60
PRIVATE = tuple(
    ipaddress.ip_network(x)
    for x in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16", "127.0.0.0/8")
)
PAGE = """<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Send to Stillroom</title>
<style>*{box-sizing:border-box}body{font:17px system-ui;margin:0;background:#f4f4ed;color:#20382c}
main{max-width:31rem;margin:8vh auto;padding:1.6rem}h1{font:2.5rem Georgia,serif}label,p{display:block;margin:1.2rem 0}
input,button{font:inherit;max-width:100%;margin:.4rem 0;padding:.65rem}input{display:block}
button{background:#285340;color:white;border:0;border-radius:.4rem}#status{overflow-wrap:anywhere}</style>
<main><h1>Send to Stillroom</h1><p>Choose photos and videos to copy to your computer.</p><form>
<label>Pairing code<input id="code" inputmode="numeric" pattern="[0-9]{8}" maxlength="8" required autocomplete="off"></label>
<label>Photos and videos<input id="files" type="file" accept="image/*,video/*,.heic,.heif,.mov,.m4v" multiple required></label>
<button>Send to computer</button></form><p id="status" role="status"></p></main>
<script>const form=document.querySelector('form'),out=document.querySelector('#status');
form.onsubmit=async e=>{e.preventDefault();const button=form.querySelector('button'),files=[...document.querySelector('#files').files];
button.disabled=true;let done=0;try{for(const f of files){out.textContent='Sending '+(done+1)+' of '+files.length+' · '+f.name;
const r=await fetch('/receive?name='+encodeURIComponent(f.name),{method:'POST',headers:{'X-Stillroom-Code':document.querySelector('#code').value},body:f});
const result=await r.json();if(!r.ok)throw Error(result.error);done++}out.textContent='Sent '+done+' file'+(done===1?'':'s')+'.';
document.querySelector('#files').value=''}catch(error){out.textContent='Sent '+done+' of '+files.length+'. '+error.message}finally{button.disabled=false}};</script></html>"""


def local_addresses():
    result = set()
    try:
        for entry in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            addr = ipaddress.ip_address(entry[4][0])
            if not addr.is_loopback and any(addr in network for network in PRIVATE):
                result.add(str(addr))
    except OSError:
        pass
    return sorted(result) or ["127.0.0.1"]


def safe_name(value):
    name = Path(value)
    if (
        not value
        or name.name != value
        or value.endswith((".", " "))
        or len(value) > 225
        or any(ch in '<>:"/\\|?*' or ord(ch) < 32 for ch in value)
        or name.is_reserved()
        or name.suffix.lower() not in media.EXTENSIONS
    ):
        raise ValueError("Choose a supported photo or video with a valid filename.")
    return name


def validate_file(staged, extension):
    if extension in video_media.FORMATS:
        if extension == ".webm":
            with staged.open("rb") as r:
                valid = r.read(4) == b"\x1aE\xdf\xa3"
        else:
            _, valid = video_media._quicktime(staged)
            if not valid:
                # Large movie metadata can exceed the recognition limit.
                with staged.open("rb") as r:
                    valid = r.read(12)[4:8] == b"ftyp"
        if not valid:
            raise ValueError("The selected file isn't a recognised video.")
    else:
        try:
            with Image.open(staged) as image:
                image.verify()
        except (OSError, ValueError) as error:
            raise ValueError("The selected file isn't a recognised image.") from error


def publish(staged, folder, name):
    for index in range(10000):
        dest = folder / (name.name if index == 0 else f"{name.stem} ({index+1}){name.suffix}")
        try:
            if os.name == "nt":
                os.rename(staged, dest)
            else:
                os.link(staged, dest)
            return
        except FileExistsError:
            continue
    raise ValueError("Too many files share this filename.")


class Receiver:
    def __init__(self, app):
        self.app = app
        self.lock = threading.RLock()
        self.server = None
        self.timer = None

    def start(self, folder, root_id, bind=None):
        with self.lock:
            if self.server:
                raise ValueError("A phone transfer is already open.")
            addresses = [bind] if bind else local_addresses()
            host = bind or ("0.0.0.0" if addresses != ["127.0.0.1"] else "127.0.0.1")
            server = ThreadingHTTPServer((host, 0), UploadHandler)
            port = server.server_port
            server.receiver = self
            server.folder = folder
            server.root_id = root_id
            server.code = f"{secrets.randbelow(100000000):08}"
            server.hosts = {f"{ip}:{port}" for ip in addresses}
            server.urls = [f"http://{ip}:{port}" for ip in addresses]
            server.expiry = time.time() + LIFETIME
            server.uploaded = 0
            server.errors = []
            server.slots = threading.BoundedSemaphore(3)
            self.server = server
            threading.Thread(
                target=server.serve_forever, kwargs={"poll_interval": 0.15}, daemon=True
            ).start()
            self.timer = threading.Timer(LIFETIME, self.stop, args=(server,))
            self.timer.daemon = True
            self.timer.start()
            return self.status()

    def status(self):
        with self.lock:
            s = self.server
            return (
                {
                    "active": True,
                    "urls": s.urls,
                    "code": s.code,
                    "destination": str(s.folder),
                    "expires": int(s.expiry),
                    "received": s.uploaded,
                }
                if s
                else {"active": False}
            )

    def stop(self, expected=None):
        with self.lock:
            server = self.server
            if server is None or (expected is not None and expected != server):
                return {"active": False}
            self.server = None
            self.timer.cancel()
        server.shutdown()
        server.server_close()
        self.app.notify("phone")
        return {"active": False}

    def is_current(self, server):
        return self.server is server and server.expiry > time.time()

    def finish(self, server, staged, name):
        from catalogue import connect

        with self.app.files_lock, self.lock:
            if not self.is_current(server):
                raise ValueError("This transfer session has ended.")
            if media.key(server.folder.resolve()) != media.key(server.folder) or media.reparse(
                server.folder
            ):
                raise ValueError("The receiving folder has moved.")
            with contextlib.closing(connect(self.app.database)) as db, db:
                db.execute("BEGIN IMMEDIATE")
                if not db.execute(
                    "SELECT 1 FROM roots WHERE id=? AND path_key=? AND mode='index'",
                    (server.root_id, media.key(server.folder)),
                ).fetchone():
                    raise ValueError("The destination is no longer indexed. Reopen the transfer.")
                publish(staged, server.folder, name)
                # A scan already in progress may have finished discovery. Leave
                # one queued pass to pick up all files published in this batch.
                db.execute(
                    """INSERT INTO jobs(root_id) SELECT ? WHERE NOT EXISTS(
                    SELECT 1 FROM jobs WHERE root_id=? AND state='queued')""",
                    (server.root_id, server.root_id),
                )
            server.uploaded += 1
            self.app.wake.set()
            self.app.notify("phone", "status")


class UploadHandler(BaseHTTPRequestHandler):
    server_version = "Stillroom"
    # Seconds a socket may wait for data, from the request line through every upload chunk.
    # Without it, idle connections from the network would hold worker threads indefinitely.
    timeout = 20

    def log_message(self, *args):
        pass

    def reply(self, status, message, page=False):
        body = (message if page else json.dumps(message)).encode("utf8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8" if page else "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'",
        )
        self.end_headers()
        self.wfile.write(body)

    def allowed(self):
        address = ipaddress.ip_address(self.client_address[0])
        host = self.headers.get("Host", "")
        origin = self.headers.get("Origin")
        return (
            any(address in subnet for subnet in PRIVATE)
            and host in self.server.hosts
            and (not origin or origin == "http://" + host)
        )

    def do_GET(self):
        if self.path != "/" or not self.allowed():
            return self.reply(404, {"error": "Page unavailable."})
        self.reply(200, PAGE, page=True)

    def do_POST(self):
        s = self.server
        parts = urlsplit(self.path)
        if parts.path != "/receive" or not self.allowed():
            return self.reply(404, {"error": "Transfer unavailable."})
        with s.receiver.lock:
            if not s.receiver.is_current(s):
                return self.reply(410, {"error": "Transfer session ended."})
            now = time.monotonic()
            s.errors = [t for t in s.errors if now - t < 60]
            if len(s.errors) >= 12:
                return self.reply(429, {"error": "Wait a minute before retrying."})
            if not hmac.compare_digest(
                self.headers.get("X-Stillroom-Code", "").encode(), s.code.encode()
            ):
                s.errors.append(now)
                return self.reply(403, {"error": "Enter the pairing code shown in Stillroom."})
        if not s.slots.acquire(blocking=False):
            return self.reply(429, {"error": "Other uploads are busy. Try again."})
        try:
            name = safe_name(parse_qs(parts.query).get("name", [""])[0])
            size = int(self.headers.get("Content-Length", "-1"))
            if not 0 < size <= MAX_BYTES:
                return self.reply(413, {"error": "Choose a file between one byte and 8 GiB."})
            if media.key(s.folder.resolve()) != media.key(s.folder) or media.reparse(s.folder):
                raise ValueError("The receiving folder has moved.")
            staged = s.folder / (".stillroom-" + uuid4().hex + ".part")
            try:
                with staged.open("xb") as out:
                    remaining = size
                    while remaining:
                        if not s.receiver.is_current(s):
                            raise ValueError("Transfer session ended.")
                        chunk = self.rfile.read(min(1024 * 1024, remaining))
                        if not chunk:
                            raise ValueError("Transfer was interrupted.")
                        out.write(chunk)
                        remaining -= len(chunk)
                    out.flush()
                    os.fsync(out.fileno())
                validate_file(staged, name.suffix.lower())
                s.receiver.finish(s, staged, name)
            finally:
                staged.unlink(missing_ok=True)
            self.reply(201, {"ok": True})
        except (ValueError, OSError) as error:
            self.reply(
                400,
                {
                    "error": (
                        str(error)
                        if isinstance(error, ValueError)
                        else "The receiving folder could not save this file."
                    )
                },
            )
        finally:
            s.slots.release()
