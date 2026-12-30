import json
import os
import secrets
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from engine import BASE, HOME, TYPES, Library, ext, summary


def checked(row):
    p = Path(row["path"])
    if (
        p.resolve() != p
        or not p.is_file()
        or ext(p) not in TYPES
        or p.stat().st_mtime_ns != row["stamp"]
    ):
        raise ValueError("File changed or unavailable. Refresh your folders.")
    return p


def organize(lib, dest):
    if lib.state["busy"]:
        raise ValueError("Wait for indexing to finish")
    if not dest.strip():
        raise ValueError("Choose a destination")
    d = Path(dest).expanduser().resolve()
    if not d.is_dir() or any(d.is_relative_to(r) for r in lib.roots() + [HOME]):
        raise ValueError(
            "Choose an existing folder outside the linked folders and index"
        )
    target = d / time.strftime("Recall %Y-%m-%d %H-%M-%S")
    target.mkdir()
    seen = set()
    errors = []
    for row in lib.db.execute("select * from docs order by path"):
        if row["hash"] in seen:
            continue
        try:
            p = checked(row)
            folder = (
                target
                / row["kind"]
                / time.strftime("%Y-%m", time.localtime(row["stamp"] / 1e9))
            )
            folder.mkdir(parents=True, exist_ok=True)
            out = folder / p.name
            if out.exists():
                out = folder / (str(row["id"]) + "-" + p.name)
            with p.open("rb") as src, out.open("xb") as dst:
                shutil.copyfileobj(src, dst)
            seen.add(row["hash"])
        except OSError as e:
            errors.append(str(e))
        except ValueError:
            errors.append(row["path"])
    return dict(target=str(target), copied=len(seen), errors=errors)


def api(lib, a, b):
    db = lib.db
    if a == "pick":
        code = "from tkinter import Tk,filedialog; import sys; r=Tk(); r.withdraw(); r.attributes('-topmost',True);sys.stdout.buffer.write(filedialog.askdirectory(parent=r).encode())"
        try:
            return subprocess.check_output([sys.executable, "-c", code]).decode()
        except subprocess.CalledProcessError:
            raise ValueError(
                "Folder picker unavailable. Paste the folder path instead."
            )
    if a == "cancel":
        lib.cancel.set()
        return
    with lib.lock:
        if a == "status":
            count, pins, dupes = db.execute(
                "select count(*),coalesce(sum(star),0),count(*)-count(distinct hash) from docs"
            ).fetchone()
            return dict(
                lib.state,
                roots=lib.roots(),
                count=count,
                pins=pins,
                dupes=dupes,
                issues=[
                    dict(x)
                    for x in db.execute(
                        "select path,issue from docs where issue!='' limit 50"
                    )
                ],
            )
        if a == "scan":
            return lib.scan(b.get("folder"))
        if a == "examples":
            return lib.scan(BASE / "Examples")
        if a == "forget":
            return lib.forget(b["root"])
        if a == "search":
            return lib.search(**b)
        if a == "plan":
            return [
                dict(x)
                for x in db.execute(
                    "select kind,count(*) n,sum(size) bytes from (select kind,size from docs group by hash) group by kind"
                )
            ]
        if a == "export":
            return organize(lib, b["dest"])
        if a == "timeline":
            return [
                dict(x)
                for x in db.execute(
                    """select id,path,'Modified' action,stamp/1000000000 at from docs union all select id,path,'Opened',at from events join docs on doc=id order by at desc limit 500"""
                )
            ]
        if a == "thumb":
            r = db.execute("select thumb from docs where id=?", (b["id"],)).fetchone()
            return r[0] if r else ""
        r = lib.get(b["id"])
        if a == "info":
            return dict(
                path=r["path"],
                body=r["body"],
                summary=summary(r["body"]),
                related=lib.related(r),
                thumb=r["thumb"],
                star=r["star"],
                size=r["size"],
                issue=r["issue"],
                hash=r["hash"],
                kind=r["kind"],
            )
        if a == "pin":
            with db:
                db.execute("update docs set star=1-star where id=?", (r["id"],))
            return not r["star"]
        if a in ("open", "reveal"):
            p = checked(r)
            if a == "reveal":
                p = p.parent
            if sys.platform == "win32":
                if a == "open" and r["kind"] == "Code":
                    subprocess.Popen(["notepad.exe", str(p)])
                else:
                    os.startfile(str(p))
            else:
                subprocess.Popen(
                    ["open" if sys.platform == "darwin" else "xdg-open", str(p)]
                )
            if a == "open":
                with db:
                    db.execute("insert into events values(?,?)", (r["id"], time.time()))
            return
        raise ValueError("Unknown action")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send(self, data, typ="application/json", status=200):
        self.send_response(status)
        self.send_header("Content-Type", typ)
        self.send_header("Cache-Control", "no-store")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
        )
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.headers.get("Host") != host:
            return self.send_error(403)
        path = self.path[1:] or "index.html"
        mime = {
            "index.html": "text/html; charset=utf-8",
            "style.css": "text/css",
            "app.js": "text/javascript",
            "icons.js": "text/javascript",
            "sky.js": "text/javascript",
        }
        if path not in mime:
            return self.send_error(404)
        data = (BASE / "ui" / path).read_bytes()
        if path == "index.html":
            data = data.replace(b"__TOKEN__", token.encode())
        self.send(data, mime[path])

    def do_POST(self):
        if (
            self.headers.get("Host") != host
            or self.headers.get("Origin") != url
            or self.headers.get("X-Recall") != token
        ):
            return self.send_error(403)
        try:
            n = int(self.headers["Content-Length"])
            if not 0 < n < 65536:
                raise ValueError("Invalid input")
            body = json.loads(self.rfile.read(n))
            result = api(library, self.path[1:], body)
            self.send(json.dumps(result).encode())
        except Exception as e:
            self.send(json.dumps(str(e)).encode(), status=400)


def refresh():
    while True:
        time.sleep(300)
        with library.lock:
            if library.roots() and not library.state["busy"]:
                library.scan()


if __name__ == "__main__":
    library = Library()
    token = secrets.token_urlsafe(32)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    host = "127.0.0.1:" + str(srv.server_port)
    url = "http://" + host
    print(url, flush=True)
    if library.roots():
        library.scan()
    threading.Thread(target=refresh, daemon=True).start()
    if "--headless" not in sys.argv:
        webbrowser.open(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        library.cancel.set()
        while library.state["busy"]:
            time.sleep(0.1)
        srv.server_close()
