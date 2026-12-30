import base64
import hashlib
import io
import os
import re
import sqlite3
import threading
import zipfile
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

import faiss
import numpy as np
import onnxruntime as ort
import pypdfium2 as pdf
from defusedxml.ElementTree import fromstring
from PIL import Image, ImageOps
from tokenizers import Tokenizer

BASE = Path(__file__).resolve().parent
HOME = Path(os.environ.get("RECALL_HOME", Path.home() / ".recall-local")).resolve()
TYPES = {
    ext: k
    for k, s in {
        "PDF": "pdf",
        "Image": "png jpg jpeg bmp webp",
        "Office": "docx pptx xlsx",
        "Text": "md txt csv log rst",
        "Code": "py js ts css java rs cpp c go sql",
    }.items()
    for ext in s.split()
}
SKIP = {
    "node_modules",
    "target",
    "__pycache__",
    "venv",
    "appdata",
    "windows",
    "program files",
    "programdata",
    "library",
    "$recycle.bin",
}


def ext(p):
    return p.suffix[1:].lower()


class Encoder:
    def __init__(self):
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 3
        self.net = ort.InferenceSession(
            str(BASE / "model/model_quint8_avx2.onnx"),
            opts,
            providers=["CPUExecutionProvider"],
        )
        self.tok = Tokenizer.from_file(str(BASE / "model/tokenizer.json"))
        self.tok.enable_truncation(max_length=256)
        self.tok.enable_padding()

    def encode(self, texts):
        out = []
        for i in range(0, len(texts), 8):
            batch = self.tok.encode_batch(texts[i : i + 8])
            ids = np.array([b.ids for b in batch], np.int64)
            mask = np.array([b.attention_mask for b in batch], np.int64)
            x = self.net.run(
                None,
                dict(
                    input_ids=ids,
                    attention_mask=mask,
                    token_type_ids=np.zeros_like(ids),
                ),
            )[0]
            v = (x * mask[:, :, None]).sum(1).astype("float32")
            faiss.normalize_L2(v)
            out.append(v)
        return np.vstack(out)


ocr = None


def recognize(im):
    global ocr
    if ocr is None:
        from rapidocr_onnxruntime import RapidOCR

        ocr = RapidOCR(intra_op_num_threads=2, inter_op_num_threads=1)
    im = im.copy()
    im.thumbnail((2000, 2000))
    rows, _ = ocr(np.asarray(im.convert("RGB"))[:, :, ::-1].copy())
    return "\n".join(r[1] for r in rows or [])


def thumbnail(im):
    im = im.convert("RGB")
    im.thumbnail((650, 700))
    b = io.BytesIO()
    im.save(b, "JPEG", quality=85)
    return base64.b64encode(b.getvalue()).decode()


def extract(p, k):
    thumb = ""
    if k == "Image":
        with Image.open(p) as source:
            if source.width * source.height > 40000000:
                raise ValueError("Image exceeds 40 MP")
            im = ImageOps.exif_transpose(source)
            return recognize(im), thumbnail(im)
    if k == "PDF":
        lines = []
        with pdf.PdfDocument(str(p)) as doc:
            for i in range(min(len(doc), 80)):
                page = doc[i]
                tp = page.get_textpage()
                s = tp.get_text_bounded()
                tp.close()
                if i == 0 or (i < 6 and not s.strip()):
                    bmp = page.render(scale=min(2, 1800 / max(page.get_size())))
                    im = bmp.to_pil().copy()
                    bmp.close()
                    if i == 0:
                        thumb = thumbnail(im)
                    if not s.strip():
                        s = recognize(im)
                page.close()
                lines.append(s)
        return "\n".join(lines), thumb
    if k == "Office":
        lines = []
        with zipfile.ZipFile(p) as z:
            budget = 24000000
            for f in z.infolist():
                if re.fullmatch(
                    r"(word/document|ppt/slides/slide\d+|xl/sharedStrings|xl/worksheets/sheet\d+)\.xml",
                    f.filename,
                ):
                    budget -= f.file_size
                    if budget < 0:
                        break
                    lines.extend(
                        e.text
                        for e in fromstring(z.read(f)).iter()
                        if e.text and e.tag.split("}")[-1] in ("t", "v")
                    )
        return " ".join(lines), ""
    with p.open("rb") as source:
        return source.read(300000).decode("utf8", "replace"), ""


def words(s):
    return re.findall(r"[^\W_]+", s.lower())


def summary(s):
    # Rejoin soft wraps such as those introduced by PDF extraction.
    s = re.sub(r"(?<=\w)-?\r?\n(?=[a-z])", " ", s)
    s = s.replace("\r", "")
    lines = [
        x.strip() for x in re.split(r"(?<=[.!?])\s+|\n+", s) if len(x.strip()) > 25
    ]
    prose = [line for line in lines if not line.isupper()]
    if prose:
        lines = prose
    if len(lines) <= 4 and lines and sum(map(len, lines)) < 600:
        return " ".join(lines)
    freq = Counter(w for w in words(s) if len(w) > 4)
    best = sorted(
        range(len(lines)),
        key=lambda i: (
            sum(freq[w] for w in set(words(lines[i]))) / (1 + len(lines[i]) ** 0.6)
            + 0.35 / (1 + i)
        ),
        reverse=True,
    )[:3]
    return (" ".join(lines[i] for i in sorted(best)) or s)[:650]


def parse(q):
    q = q.lower()
    today = date.today()
    start = end = None
    for i, d in enumerate(
        ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
    ):
        if re.search(r"\b(last )?" + d + r"\b", q):
            start = today - timedelta(days=(today.weekday() - i) % 7 or 7)
            q = re.sub(r"\b(last )?" + d + r"\b", "", q)
    for name, delta in [
        ("yesterday", 1),
        ("today", 0),
        ("last week", 7),
        ("this week", 0),
        ("last month", 30),
    ]:
        if name in q:
            q = q.replace(name, "")
            start = today - timedelta(days=delta)
            if "week" in name:
                start -= timedelta(days=today.weekday())
                end = start + timedelta(days=7)
            if "month" in name:
                end = today.replace(day=1)
                start = (end - timedelta(days=1)).replace(day=1)
    m = re.search(r"\b\d{4}-\d\d-\d\d\b", q)
    if m:
        start = date.fromisoformat(m[0])
        q = q.replace(m[0], "")
    opened = bool(re.search(r"\b(opened|viewed|read)\b", q))
    kind = ""
    for token, k in [
        ("pdfs?", "PDF"),
        ("screenshots?|images?|photos?|pictures?", "Image"),
    ]:
        if re.search(r"\b(" + token + r")\b", q):
            kind = k
            q = re.sub(r"\b(" + token + r")\b", "", q)
    stop = set(
        [
            "find",
            "where",
            "did",
            "save",
            "saved",
            "show",
            "me",
            "my",
            "i",
            "the",
            "that",
            "a",
            "an",
            "of",
            "about",
            "on",
            "for",
            "in",
            "was",
            "is",
            "from",
            "with",
            "containing",
            "opened",
            "viewed",
            "modified",
            "edited",
            "files",
            "file",
            "please",
            "all",
        ]
    )
    return (
        " ".join(w for w in words(q) if w not in stop),
        kind,
        start,
        (end or start + timedelta(days=1) if start else None),
        opened,
    )


class Library:
    def __init__(self):
        HOME.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.db = sqlite3.connect(HOME / "index.sqlite", check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
  create table if not exists roots(path text primary key);
  create table if not exists docs(id integer primary key autoincrement,root text,path text unique,kind text,size integer,stamp integer,hash text,body text,thumb text,v blob,star integer default 0,issue text);
  create table if not exists events(doc integer,at real);
  create index if not exists bydoc on events(doc);
  """)
        self.encoder = Encoder()
        self.state = dict(busy=False, done=0, total=0, errors=[], current="")
        self.index = None
        self.cancel = threading.Event()

    def roots(self):
        return [x[0] for x in self.db.execute("select path from roots")]

    def get(self, id):
        row = self.db.execute("select * from docs where id=?", (id,)).fetchone()
        if row is None:
            raise ValueError("File no longer indexed")
        return row

    def forget(self, root):
        if self.state["busy"]:
            raise ValueError("Stop indexing first")
        with self.db:
            self.db.execute("delete from roots where path=?", (root,))
            self.db.execute("delete from docs where root=?", (root,))
            self.cleanup()

    def cleanup(self):
        self.db.execute("delete from events where doc not in (select id from docs)")
        self.index = None

    def scan(self, folder=None):
        with self.lock:
            if self.state["busy"]:
                raise ValueError("Indexing already in progress")
            if folder:
                p = Path(folder).expanduser().resolve()
                if not p.is_dir() or p == HOME or HOME in p.parents:
                    raise ValueError("Choose an accessible folder outside the index")
                if any(
                    p.is_relative_to(r) or Path(r).is_relative_to(p)
                    for r in self.roots()
                ):
                    raise ValueError("This folder overlaps a linked folder")
                with self.db:
                    self.db.execute("insert into roots values(?)", (str(p),))
            self.cancel.clear()
            self.state = dict(
                busy=True, done=0, total=0, errors=[], current="Finding files…"
            )
            threading.Thread(
                target=self.worker, args=(self.roots(),), daemon=True
            ).start()

    def worker(self, roots):
        s = self.state
        try:
            for root in roots:
                seen = set()
                errors = []
                for folder, dirs, files in os.walk(root, onerror=errors.append):
                    if self.cancel.is_set():
                        return
                    d = Path(folder)
                    dirs[:] = [
                        n
                        for n in dirs
                        if not n.startswith(".")
                        and n.lower() not in SKIP
                        and not (d / n).is_symlink()
                        and not getattr(d / n, "is_junction", lambda: False)()
                        and (d / n) != HOME
                    ]
                    for n in files:
                        p = d / n
                        if (
                            not n.startswith((".", "~$"))
                            and ext(p) in TYPES
                            and not p.is_symlink()
                        ):
                            seen.add(str(p))
                s["total"] += len(seen)
                with self.lock, self.db:
                    old = {
                        r["path"]: (r["stamp"], r["size"])
                        for r in self.db.execute(
                            "select path,stamp,size from docs where root=?", (root,)
                        )
                    }
                    if errors:
                        s["errors"].append("Some folders unavailable in " + root)
                    else:
                        self.db.executemany(
                            "delete from docs where path=?",
                            [(x,) for x in old.keys() - seen],
                        )
                        self.cleanup()
                for path in sorted(seen):
                    if self.cancel.is_set():
                        return
                    p = Path(path)
                    s["current"] = p.name
                    try:
                        st = p.stat()
                        if old.get(path) == (st.st_mtime_ns, st.st_size):
                            continue
                        if st.st_size > 100 * 1024**2:
                            s["errors"].append(p.name + " exceeds 100 MiB")
                            with self.lock, self.db:
                                self.db.execute(
                                    "delete from docs where path=?", (path,)
                                )
                                self.cleanup()
                            continue
                        k = TYPES[ext(p)]
                        with p.open("rb") as f:
                            h = hashlib.file_digest(f, "sha256").hexdigest()
                        issue = ""
                        try:
                            body, thumb = extract(p, k)
                        except Exception as e:
                            body, thumb, issue = (
                                "",
                                "",
                                "Filename only • " + type(e).__name__,
                            )
                        body = body[:120000].replace("\0", " ")
                        tokens = body.split()
                        chunks = [p.stem.replace("_", " ")] + [
                            " ".join(tokens[i : i + 125])
                            for i in range(0, min(len(tokens), 2880), 100)
                        ]
                        v = self.encoder.encode(chunks).tobytes()
                        with self.lock, self.db:
                            self.db.execute(
                                """insert into docs(root,path,kind,size,stamp,hash,body,thumb,v,issue) values(?,?,?,?,?,?,?,?,?,?)
       on conflict(path) do update set size=excluded.size,stamp=excluded.stamp,hash=excluded.hash,body=excluded.body,thumb=excluded.thumb,v=excluded.v,issue=excluded.issue""",
                                (
                                    root,
                                    path,
                                    k,
                                    st.st_size,
                                    st.st_mtime_ns,
                                    h,
                                    body,
                                    thumb,
                                    v,
                                    issue,
                                ),
                            )
                            self.index = None
                    except Exception as e:
                        s["errors"].append(p.name + " • " + str(e)[:100])
                    finally:
                        s["done"] += 1
        except Exception as e:
            s["errors"].append(str(e))
        finally:
            s.update(busy=False, current="")

    def scores(self, q):
        if self.index is None:
            idx = faiss.IndexFlatIP(384)
            ids = []
            for r in self.db.execute("select id,v from docs"):
                a = np.frombuffer(r["v"], dtype="float32").reshape(-1, 384)
                idx.add(a)
                ids.extend([r["id"]] * len(a))
            self.index = idx, ids
        idx, ids = self.index
        if not ids:
            return {}
        ds, ii = idx.search(
            self.encoder.encode([q]) if isinstance(q, str) else q, len(ids)
        )
        scores = {}
        for d, i in zip(ds[0], ii[0]):
            scores.setdefault(ids[i], float(d))
        return scores

    def related(self, row):
        # Compare the mean of the document's passages against the same FAISS index.
        vectors = np.frombuffer(row["v"], dtype=np.float32).reshape(-1, 384)
        v = (vectors[1:] if len(vectors) > 1 else vectors).mean(axis=0, keepdims=True)
        faiss.normalize_L2(v)
        scores = self.scores(v)
        matches = []
        for key, score in scores.items():
            if score < 0.38 or len(matches) == 3:
                break
            candidate = self.db.execute(
                "select hash,path from docs where id=?", (key,)
            ).fetchone()
            if candidate["hash"] != row["hash"]:
                matches.append({"id": key, "name": Path(candidate["path"]).name})
        return matches

    def search(self, q="", page="Explore", kind="", sort="", limit=60):
        term, auto, start, end, opened = parse(q)
        scores = self.scores(term) if term else {}
        results = []
        rows = self.db.execute("""select id,path,kind,size,stamp,star,hash,issue,substr(body,1,160) snippet,
  count(*) over(partition by hash) copies,(select max(at) from events where doc=id) opened from docs""")
        for r in rows:
            item = dict(r)
            p = Path(r["path"])
            item.update(name=p.name, modified=r["stamp"] // 1000000000)
            if kind and kind != r["kind"] or auto and auto != r["kind"]:
                continue
            if (
                page == "Pinned"
                and not r["star"]
                or page == "Duplicates"
                and r["copies"] < 2
            ):
                continue
            if opened and not r["opened"]:
                continue
            at = r["opened"] if opened else item["modified"]
            if opened and start:
                times = [
                    t[0]
                    for t in self.db.execute(
                        "select at from events where doc=?", (r["id"],)
                    )
                    if start <= date.fromtimestamp(t[0]) < end
                ]
                if not times:
                    continue
                at = max(times)
            if start and not start <= date.fromtimestamp(at) < end:
                continue
            item["at"] = at
            if term:
                content = (
                    self.db.execute("select body from docs where id=?", (r["id"],))
                    .fetchone()[0]
                    .lower()
                )
                name = " ".join(words(p.name))
                hit = sum(w in content or w in name for w in term.split()) / len(
                    term.split()
                )
                sim = scores[r["id"]]
                if sim < 0.31 and hit < 0.5:
                    continue
                item.update(
                    score=sim + 0.38 * hit + 0.35 * (term in name),
                    match="Filename"
                    if term in name
                    else "Text match"
                    if hit == 1
                    else "Similar meaning",
                )
            results.append(item)
        results.sort(
            key=lambda x: (
                x["hash"] if page == "Duplicates" else "",
                x["size"]
                if sort == "Largest"
                else x.get("score", 0)
                if not sort
                else 0,
                x["at"],
            ),
            reverse=True,
        )
        return dict(files=results[:limit], count=len(results))
