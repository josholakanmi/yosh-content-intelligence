"""Transactional niche catalog with rebuildable, atomic JSON files."""
import hashlib
import json
import os
import re
import sqlite3
import tempfile
import uuid
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

from .media import now_iso
from .social.adapters import platform_of, facebook_id


def encode(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False)


def slugify(name):
    name = " ".join(name.casefold().split())
    if len(name) > 80 or not re.fullmatch(r"[\w -]+", name):
        raise ValueError("Use a niche name with letters, digits, spaces or hyphens.")
    slug = re.sub(r"[-_ ]+", "-", name).strip("-")
    if not slug or re.fullmatch(r"con|prn|aux|nul|com\d|lpt\d", slug):
        raise ValueError("Invalid Windows file name")
    return slug


def source(url):
    u = urlsplit(url.strip())
    platform = platform_of(url.strip())
    if not platform or u.scheme != "https" or u.username is not None or u.port:
        raise ValueError("Use a public HTTPS YouTube, TikTok, Instagram or Facebook link.")
    host = u.hostname
    path = u.path.rstrip("/")
    query = parse_qs(u.query)
    keep = {k: query[k][0] for k in ("v", "id", "story_fbid", "fbid") if k in query}
    clean = f"https://{host}{path}" + ("?" + urlencode(keep) if keep else "")
    native = None
    canonical = clean
    if platform == "youtube":
        native = (path.split("/")[-1] if host == "youtu.be" or
                  path.startswith(("/shorts/", "/live/", "/embed/")) else keep.get("v"))
        if not native or not re.fullmatch(r"[\w-]+", native):
            raise ValueError("Use a video or Shorts link")
        canonical = "https://www.youtube.com/watch?v=" + native
    else:
        match = re.search(r"/(?:reels?|p|tv|videos?|posts|photo)/([\w-]+)", path)
        native = match[1] if match else next((keep[k] for k in ("v","story_fbid","fbid") if k in keep), None)
        if platform == "facebook":
            native = facebook_id(clean)[0] or native
        if not native and not (path and host in ("fb.watch", "vm.tiktok.com", "vt.tiktok.com")):
            raise ValueError("Use the individual post URL, not a profile.")
    return dict(id=platform + ":" + (native or hashlib.sha256(clean.encode()).hexdigest()[:20]),
                platform=platform, content_url=clean, canonical_url=canonical, native_id=native)


def digest(path):
    if path.is_symlink():
        raise ValueError("Symlinked research file refused")
    if path.exists():
        with path.open("rb") as stream:
            return hashlib.file_digest(stream, "sha256").hexdigest()


class Library:
    def __init__(self, root=None):
        self.root = Path(root or os.getenv("YCI_RESEARCH_ROOT") or
                         Path.home() / "Documents" / "Yosh Intelligence" / "Research").expanduser().resolve()

    @contextmanager
    def db(self):
        self.root.mkdir(parents=True, exist_ok=True)
        con = sqlite3.connect(self.root / ".yosh.sqlite3", timeout=45)
        try:
            con.executescript("""
            CREATE TABLE IF NOT EXISTS niches(slug TEXT PRIMARY KEY, doc TEXT, hash TEXT, pending INTEGER);
            CREATE TABLE IF NOT EXISTS frames(slug TEXT, version TEXT, idx INTEGER, data TEXT,
                PRIMARY KEY(slug,version,idx));
            PRAGMA user_version=1;
            """)
            with con:
                con.execute("BEGIN IMMEDIATE")
                yield con
        finally:
            con.close()

    def recover(self):
        if not (self.root / ".yosh.sqlite3").exists():
            return []
        with self.db() as con:
            names = [json.loads(row[0])["niche"]["name"] for row in
                     con.execute("SELECT doc FROM niches WHERE pending=1")]
        return [self.sync(name) for name in names]

    def load(self, con, name, create=False):
        slug = slugify(name)
        row = con.execute("SELECT doc FROM niches WHERE slug=?", (slug,)).fetchone()
        if not row:
            if not create:
                raise ValueError("Unknown niche")
            return dict(schema_version="1.0", niche=dict(name=name.strip(), slug=slug),
                        revision=0, runs=[], items=[])
        doc = json.loads(row[0])
        if " ".join(doc["niche"]["name"].casefold().split()) != " ".join(name.casefold().split()):
            raise ValueError("Niche filename collision. Use the original name or a different niche.")
        return doc

    def change(self, name, edit, create=False):
        with self.db() as con:
            doc = self.load(con, name, create)
            result = edit(doc) or {}
            if not result.pop("_unchanged", False):
                doc["revision"] += 1
                doc["updated_at"] = now_iso()
                con.execute("""INSERT INTO niches VALUES(?,?,NULL,1)
                ON CONFLICT(slug) DO UPDATE SET doc=excluded.doc,pending=1""",
                        (slugify(name), encode(doc)))
        return result | self.sync(name)

    def sync(self, name):
        slug = slugify(name)
        path = self.root / (slug + ".json")
        with self.db() as con:
            doc = self.load(con, name)
            info = dict(json_path=str(path), revision=doc["revision"], items=len(doc["items"]),
                        runs=len(doc["runs"]), sync_pending=True)
            old, pending = con.execute("SELECT hash,pending FROM niches WHERE slug=?", (slug,)).fetchone()
            tmp = None
            try:
                if not pending and path.exists() and digest(path) != old:
                    return info | {"error": "External edits detected. Move the edited file aside and retry."}
                if pending or not path.exists():
                    with tempfile.NamedTemporaryFile("w", encoding="utf8", dir=self.root,
                                                     delete=False, suffix=".tmp") as out:
                        tmp = Path(out.name)
                        items = doc.pop("items")
                        out.write(encode(doc)[:-1] + ',\n"items": [')
                        for i, item in enumerate(items):
                            out.write((",\n" if i else "\n") + encode(item)[:-1] + ', "frames": [')
                            version = item["analysis"].get("version")
                            count = 0
                            for idx, data in con.execute("SELECT idx,data FROM frames WHERE slug=? AND version=? ORDER BY idx", (slug, version)):
                                if idx != count:
                                    raise ValueError("Frame sequence gap")
                                out.write((",\n" if count else "\n") + data)
                                count += 1
                            out.write("]}")
                        out.write("]}\n")
                        out.flush()
                        os.fsync(out.fileno())
                    new = digest(tmp)
                    if path.exists() and digest(path) not in (old, new):
                        return info | {"error": "External edits detected. Move the edited file aside and retry."}
                    os.replace(tmp, path)
                    con.execute("UPDATE niches SET hash=?,pending=0 WHERE slug=?", (new, slug))
                return info | {"sync_pending": False}
            except OSError as exc:
                return info | {"error": str(exc)}
            finally:
                if tmp:
                    tmp.unlink(missing_ok=True)

    def capture(self, name, query, urls, observations=(), run_id=None):
        run_id = run_id or uuid.uuid4().hex
        entries = [(source(url), {}) for url in urls]
        for obs in observations:
            if not obs.get("is_post_page"):
                raise ValueError("Select an individual post")
            entries.append((source(obs["url"]), obs))
        def edit(doc):
            prior = next((r for r in doc["runs"] if r["id"] == run_id), None)
            if prior:
                if prior["query"] != query or prior["post_ids"] != list(dict.fromkeys(r["id"] for r, _ in entries)):
                    raise ValueError("run_id already used with different inputs")
                return {"run": prior, "_unchanged": True}
            items = {i["id"]: i for i in doc["items"]}
            ids = []
            stamp = now_iso()
            for ref, obs in entries:
                key = ref["id"]
                item = items.setdefault(key, ref | dict(observations=[], analysis={"status":"media_required"}))
                if key not in ids:
                    ids.append(key)
                snapshot = dict(run_id=run_id, captured_at=obs.get("retrieved_at", stamp),
                                source="selected_tab" if obs else "link", content_url=ref["content_url"])
                if obs:
                    snapshot.update({k: obs[k] for k in ("observation_id","creator","published_at",
                        "post_type","metrics","caption","hashtags","page_title_untrusted") if k in obs})
                if not any(o.get("observation_id") == snapshot.get("observation_id") and
                           (obs or o["run_id"] == run_id) for o in item["observations"]):
                    item["observations"].append(snapshot)
            doc["items"] = list(items.values())
            run = dict(id=run_id, query=query, captured_at=stamp, status="captured", items_found=len(ids), post_ids=ids)
            doc["runs"].append(run)
            return {"run": run}
        return self.change(name, edit, True)

    @staticmethod
    def item(doc, post_id):
        for item in doc["items"]:
            if item["id"] == post_id:
                return item
        raise ValueError("Post not saved in this niche")

    def page(self, name, post_id, start, limit):
        if start < 0 or not 1 <= limit <= 24:
            raise ValueError("Use a nonnegative index and 1–24 frames")
        with self.db() as con:
            analysis = self.item(self.load(con, name), post_id)["analysis"]
            rows = con.execute("SELECT data FROM frames WHERE slug=? AND version=? AND idx>=? ORDER BY idx LIMIT ?",
                               (slugify(name), analysis.get("version"), start, limit+1)).fetchall()
            return dict(version=analysis.get("version"), frames=[json.loads(r[0]) for r in rows[:limit]], status=analysis["status"],
                        next_index=start+limit if len(rows)>limit else None)
