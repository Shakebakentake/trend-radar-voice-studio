"""Trend Radar core: fetch feeds -> SQLite (dedup) -> tag -> velocity -> stories. Stdlib only.

CLI:  python radar.py fetch
"""
import html
import json
import os
import re
import sqlite3
import sys
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from itertools import combinations
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit
from urllib.request import Request, urlopen
from xml.etree import ElementTree as ET

ROOT = Path(__file__).parent
HOME = Path(os.environ.get("TREND_RADAR_HOME") or ROOT)  # holds config.json and data/; the end-to-end test points it at a temp folder
CONFIG_PATH = HOME / "config.json"
DB_PATH = HOME / "data" / "radar.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS items(
  id INTEGER PRIMARY KEY,
  url TEXT NOT NULL, url_norm TEXT NOT NULL UNIQUE,
  title TEXT NOT NULL, title_norm TEXT NOT NULL,
  summary TEXT NOT NULL DEFAULT '',
  published_ts REAL NOT NULL, fetched_ts REAL NOT NULL,
  engagement INTEGER NOT NULL DEFAULT 0,
  tags TEXT NOT NULL DEFAULT '',
  velocity REAL NOT NULL DEFAULT 0,
  cluster_id INTEGER, cluster_n INTEGER NOT NULL DEFAULT 1, cluster_sources INTEGER NOT NULL DEFAULT 1);
CREATE INDEX IF NOT EXISTS items_title ON items(title_norm);
CREATE INDEX IF NOT EXISTS items_published ON items(published_ts);
CREATE TABLE IF NOT EXISTS sightings(
  item_id INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE,
  source TEXT NOT NULL, discussion_url TEXT,
  PRIMARY KEY(item_id, source));
CREATE TABLE IF NOT EXISTS stories(
  id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE,
  angle TEXT NOT NULL DEFAULT '', script TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS bookmarks(
  item_id INTEGER PRIMARY KEY REFERENCES items(id) ON DELETE CASCADE,
  story_id INTEGER NOT NULL REFERENCES stories(id) ON DELETE CASCADE);
INSERT OR IGNORE INTO stories(id, name) VALUES (1, 'Unsorted');
CREATE TABLE IF NOT EXISTS voices(
  name TEXT PRIMARY KEY,                       -- character name as written in scripts, e.g. ALEX
  engine TEXT NOT NULL, voice_id TEXT NOT NULL,
  fallback_voice TEXT NOT NULL,                -- edge-tts voice used when `engine` can't run
  speed REAL NOT NULL DEFAULT 1.0,
  pitch REAL NOT NULL DEFAULT 0,               -- semitones
  pause_before_ms INTEGER NOT NULL DEFAULT 0,  -- comic pause around punchlines
  pause_after_ms INTEGER NOT NULL DEFAULT 0,
  eq TEXT NOT NULL DEFAULT 'studio');
INSERT INTO voices SELECT * FROM (VALUES
  ('ALEX', 'kokoro', 'am_michael', 'en-US-GuyNeural', 0.95, -1.0, 450, 300, 'studio'),
  ('SAM', 'kokoro', 'af_heart', 'en-US-AriaNeural', 1.08, 0.5, 200, 150, 'studio'))
  WHERE NOT EXISTS (SELECT 1 FROM voices);
"""


def connect(path=None):
    path = path or DB_PATH
    if str(path) != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path, timeout=30)
    con.row_factory = sqlite3.Row
    con.executescript("PRAGMA journal_mode=WAL; PRAGMA foreign_keys=ON;" + SCHEMA)
    return con


@contextmanager
def db(path=None):
    """One connection per unit of work: commits on success, rolls back on error."""
    con = connect(path)
    try:
        with con:
            yield con
    finally:
        con.close()


def load_config():
    return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))


# ---------- fetching & parsing ----------

def http_get(url, ua, timeout=20):
    with urlopen(Request(url, headers={"User-Agent": ua, "Accept": "*/*"}), timeout=timeout) as r:
        return r.read(8_000_000)  # feeds are untrusted: cap the read


def parse_date(s):
    s = (s or "").strip()
    for parse in (parsedate_to_datetime, datetime.fromisoformat):  # RFC 822 (RSS), ISO 8601 (Atom/RDF)
        try:
            d = parse(s)
            return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).timestamp()
        except (ValueError, TypeError):
            pass
    return None


def clean(s, limit=400):
    """Feed HTML -> plain text."""
    s = html.unescape(re.sub(r"<[^>]+>", " ", s or ""))
    return re.sub(r"\s+", " ", s).strip()[:limit]


def parse_feed(xml_bytes):
    """RSS 2.0 / Atom / RDF -> entry dicts. Namespace-agnostic: matches on local tag names."""
    def local(el):
        return el.tag.rsplit("}", 1)[-1].lower() if isinstance(el.tag, str) else ""

    out = []
    for el in ET.fromstring(xml_bytes).iter():
        if local(el) not in ("item", "entry"):
            continue
        f = {}
        for c in el:
            name = local(c)
            if name == "link":  # Atom: href attr, prefer rel=alternate; RSS: text
                href = (c.get("href") or c.text or "").strip()
                if href and (c.get("rel") in (None, "alternate") or "link" not in f):
                    f["link"] = href
            else:
                f.setdefault(name, "".join(c.itertext()))
        ts = next((t for k in ("pubdate", "published", "updated", "date") if (t := parse_date(f.get(k)))), None)
        out.append({
            "title": clean(f.get("title"), 300),
            "url": f.get("link") or f.get("guid") or f.get("id") or "",
            "summary": clean(f.get("description") or f.get("summary") or f.get("content") or f.get("encoded")),
            "published_ts": ts,
        })
    return out


def fetch_rss(src, ua):
    if "://" not in src["url"]:  # a local feed file, relative to the folder holding config.json (the offline demo)
        return parse_feed((HOME / src["url"]).read_bytes())
    return parse_feed(http_get(src["url"], ua))


def fetch_hn(src, ua):
    hits = json.loads(http_get(
        f"https://hn.algolia.com/api/v1/search?tags=front_page&hitsPerPage={int(src.get('limit', 30))}", ua))["hits"]
    out = []
    for h in hits:
        disc = f"https://news.ycombinator.com/item?id={h['objectID']}"
        out.append({"title": h.get("title") or "", "url": h.get("url") or disc, "summary": "",
                    "published_ts": h.get("created_at_i"), "discussion_url": disc,
                    "engagement": (h.get("points") or 0) + (h.get("num_comments") or 0)})
    return out


REDDIT_GATE = threading.Lock()  # Reddit rate-limits anonymous clients hard: one sub at a time, spaced out
reddit = {"json_ok": True, "blocked_until": 0.0}  # skip JSON once refused; back off entirely once RSS is refused too


def fetch_reddit(src, ua):
    sub, sort, limit = src["sub"], src.get("sort", "hot"), int(src.get("limit", 25))
    with REDDIT_GATE:
        if time.time() < reddit["blocked_until"]:
            raise RuntimeError("skipped: Reddit refused keyless access a moment ago; will retry after a 10 min cooldown")
        time.sleep(2)
        try:
            if not reddit["json_ok"]:
                raise OSError("json refused earlier")
            children = json.loads(http_get(
                f"https://www.reddit.com/r/{sub}/{sort}.json?limit={limit}&raw_json=1", ua, timeout=8))["data"]["children"]
        except Exception:  # Reddit often refuses anonymous JSON; its public RSS is the keyless fallback
            if reddit["json_ok"]:
                reddit["json_ok"] = False
                time.sleep(2)
            try:
                return parse_feed(http_get(f"https://www.reddit.com/r/{sub}/{sort}/.rss?limit={limit}", ua, timeout=8))
            except Exception:
                reddit["blocked_until"] = time.time() + 600  # don't let a blocked Reddit stall every refresh
                raise
    out = []
    for p in (c["data"] for c in children):
        if p.get("stickied"):
            continue
        disc = "https://www.reddit.com" + p["permalink"]
        out.append({"title": p["title"], "url": p.get("url") or disc, "summary": clean(p.get("selftext")),
                    "published_ts": p.get("created_utc"), "discussion_url": disc,
                    "engagement": (p.get("score") or 0) + (p.get("num_comments") or 0)})
    return out


FETCHERS = {"rss": fetch_rss, "hn": fetch_hn, "reddit": fetch_reddit}


# ---------- dedup, tagging, ingest ----------

TRACKING = re.compile(r"^(utm_|at_|mc_|fbclid$|gclid$|ref$|ref_src$|cmpid$|ocid$|smid$|taid$)", re.I)


def norm_url(url):
    """Dedup key for a link; None for anything that isn't a plain http(s) URL."""
    p = urlsplit(url.strip())
    if p.scheme not in ("http", "https") or not p.netloc:
        return None
    q = urlencode([(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True) if not TRACKING.match(k)])
    return p.netloc.lower().removeprefix("www.") + p.path.rstrip("/") + ("?" + q if q else "")


def norm_title(title):
    return re.sub(r"[^a-z0-9]+", " ", title.lower()).strip()


def compile_niches(niches):
    return {tag: re.compile(r"\b(?:%s)\b" % "|".join(map(re.escape, kws)), re.I)
            for tag, kws in niches.items() if kws}


def ingest(con, source, entries, niche_res=None, base_tags=(), now=None):
    """Insert entries. A duplicate (same URL, or same headline seen in the last 3 days) only
    adds a sighting for `source`, which is what cross-source velocity counts. Returns new-item count."""
    now = now or time.time()
    new = 0
    for e in entries:
        url, title = (e.get("url") or "").strip(), (e.get("title") or "").strip()
        un = norm_url(url)
        if not un or not title:
            continue
        tn = norm_title(title)
        row = con.execute(
            "SELECT id FROM items WHERE url_norm=? OR (title_norm=? AND length(title_norm)>=20 AND fetched_ts>?)"
            " ORDER BY id LIMIT 1", (un, tn, now - 3 * 86400)).fetchone()
        engagement = int(e.get("engagement") or 0)
        if row:
            item_id = row[0]
            con.execute("UPDATE items SET engagement=MAX(engagement, ?) WHERE id=?", (engagement, item_id))
        else:
            summary = e.get("summary") or ""
            tags = set(base_tags) | {t for t, rx in (niche_res or {}).items() if rx.search(title + " " + summary)}
            item_id = con.execute(
                "INSERT INTO items(url, url_norm, title, title_norm, summary, published_ts, fetched_ts, engagement, tags)"
                " VALUES(?,?,?,?,?,?,?,?,?)",
                (url, un, title, tn, summary, min(e.get("published_ts") or now, now), now, engagement,
                 ",".join(sorted(tags)))).lastrowid
            new += 1
        con.execute("INSERT OR IGNORE INTO sightings VALUES(?,?,?)", (item_id, source, e.get("discussion_url")))
    return new


# ---------- velocity ----------

STOP = set("""the and for with from that this these those are was were been being has have had will would could
should can may might must not but you your his her its their our they them she him who whom what when where why how
all any each more most some such than then too very just also into onto over under after before about above below
between through during again once here there out off own same both few other only now new news says said say report
reports reported amid year years day days week weeks month months first one two three back still even get gets got
make makes made take takes took going goes went come comes came want wants need needs like know could does did doing
live update updates video watch photos review best top latest today here why how""".split())


def tokens(title):
    """Significant title words, crudely stemmed.
    NOTE: naive stem (drop plural 's', keep first 6 chars); swap in a real stemmer or
    embeddings if topic clusters get noisy."""
    out = set()
    for w in re.findall(r"[a-z0-9]+", title.lower()):
        if len(w) >= 3 and w not in STOP:
            out.add((w[:-1] if w.endswith("s") and not w.endswith("ss") else w)[:6])
    return out


def score_velocity(con, now=None, window_h=48, half_life_h=6):
    """Cluster recent headlines into topics, then velocity = distinct sources x recency-weighted mentions.
    A lone fresh story scores ~1; five outlets covering one topic in the last few hours score ~20+."""
    now = now or time.time()
    cutoff = now - window_h * 3600
    rows = con.execute("SELECT id, title, published_ts FROM items WHERE published_ts > ?", (cutoff,)).fetchall()
    toks = {r["id"]: tokens(r["title"]) for r in rows}

    index = {}
    for i, ts in toks.items():
        for t in ts:
            index.setdefault(t, []).append(i)
    cap = max(8, len(rows) // 20)  # words in >5% of headlines don't discriminate topics
    shared = Counter()
    for ids in index.values():
        if 1 < len(ids) <= cap:
            shared.update(combinations(sorted(ids), 2))

    parent = {i: i for i in toks}

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for (a, b), n in shared.items():
        if n >= 3 or (n >= 2 and n / len(toks[a] | toks[b]) >= 0.3):
            ra, rb = find(a), find(b)
            if ra != rb:
                parent[max(ra, rb)] = min(ra, rb)  # cluster id = its oldest item id

    age_weight = {r["id"]: 0.5 ** (max(now - r["published_ts"], 0) / 3600 / half_life_h) for r in rows}
    members, sources, mentions = Counter(find(i) for i in toks), {}, Counter()
    for item_id, source in con.execute(
            "SELECT s.item_id, s.source FROM sightings s JOIN items i ON i.id=s.item_id WHERE i.published_ts > ?",
            (cutoff,)):
        root = find(item_id)
        sources.setdefault(root, set()).add(source)
        mentions[root] += age_weight[item_id]

    con.execute("UPDATE items SET velocity=0 WHERE published_ts <= ?", (cutoff,))
    con.executemany(
        "UPDATE items SET velocity=?, cluster_id=?, cluster_n=?, cluster_sources=? WHERE id=?",
        [(round(len(sources.get(r, ())) * mentions[r], 2), r, members[r], len(sources.get(r, ())), i)
         for i in toks for r in [find(i)]])


def fetch_all(con, cfg=None):
    """Pull every enabled source (in parallel), ingest, prune, re-score. One bad source never sinks the rest."""
    cfg = cfg or load_config()
    ua = cfg.get("user_agent", "TrendRadar/0.1")
    niche_res = compile_niches(cfg.get("niches", {}))

    def one(src):
        try:
            return src, FETCHERS[src["type"]](src, ua)[: int(src.get("limit", 40))], None
        except Exception as e:
            return src, [], f"{type(e).__name__}: {e}"

    report = []
    with ThreadPoolExecutor(8) as pool:
        for src, entries, err in pool.map(one, [s for s in cfg["sources"] if s.get("enabled", True)]):
            new = ingest(con, src["name"], entries, niche_res, src.get("tags", ()))
            report.append({"source": src["name"], "fetched": len(entries), "new": new, "error": err})
    con.execute("DELETE FROM items WHERE fetched_ts < ? AND id NOT IN (SELECT item_id FROM bookmarks)",
                (time.time() - cfg.get("retain_days", 14) * 86400,))
    score_velocity(con)
    return report


# ---------- queries, stories, briefs ----------

def list_items(con, tag="", q="", sort="velocity", hours=0, story_id=None, limit=300):
    where, args = ["1"], []
    if tag:
        where.append("(',' || i.tags || ',') LIKE ?")
        args.append(f"%,{tag},%")
    if q:
        where.append("(i.title LIKE ? OR i.summary LIKE ?)")
        args += [f"%{q}%"] * 2
    if hours:
        where.append("i.published_ts > ?")
        args.append(time.time() - hours * 3600)
    if story_id:
        where.append("b.story_id = ?")
        args.append(story_id)
    order = {"new": "i.published_ts DESC", "engagement": "i.engagement DESC, i.published_ts DESC"}.get(
        sort, "i.velocity DESC, i.cluster_id, i.published_ts DESC")
    return [dict(r) for r in con.execute(f"""
        SELECT i.id, i.url, i.title, i.summary, i.published_ts, i.engagement, i.tags, i.velocity,
               i.cluster_id, i.cluster_n, i.cluster_sources, b.story_id, s.name AS story,
               (SELECT group_concat(source, ', ') FROM sightings WHERE item_id=i.id) AS sources,
               (SELECT max(discussion_url) FROM sightings WHERE item_id=i.id) AS discussion_url
        FROM items i LEFT JOIN bookmarks b ON b.item_id=i.id LEFT JOIN stories s ON s.id=b.story_id
        WHERE {' AND '.join(where)} ORDER BY {order} LIMIT ?""", (*args, int(limit)))]


def bookmark(con, item_ids, story="Unsorted"):
    """Bookmark items into a story (created on demand); re-bookmarking moves them. Returns story id."""
    name = (story or "").strip() or "Unsorted"
    con.execute("INSERT OR IGNORE INTO stories(name) VALUES(?)", (name,))
    sid = con.execute("SELECT id FROM stories WHERE name=?", (name,)).fetchone()[0]
    con.executemany(
        "INSERT INTO bookmarks(item_id, story_id) VALUES(?,?)"
        " ON CONFLICT(item_id) DO UPDATE SET story_id=excluded.story_id", [(i, sid) for i in item_ids])
    return sid


def list_stories(con):
    return [{**dict(s), "items": list_items(con, story_id=s["id"], sort="new")}
            for s in con.execute("SELECT * FROM stories ORDER BY id")]


def brief(con, story_id, characters=("ALEX", "SAM"), emotions=("neutral", "deadpan", "excited")):
    """Prompt brief for an LLM/writer; its output format is the script format the voice engine reads."""
    s = con.execute("SELECT * FROM stories WHERE id=?", (story_id,)).fetchone()
    if not s:
        return None
    lines = [f"# Story brief: {s['name']}", ""]
    if s["angle"].strip():
        lines += [f"Angle: {s['angle'].strip()}", ""]
    lines.append("## Source headlines")
    for n, i in enumerate(list_items(con, story_id=story_id, sort="new"), 1):
        day = datetime.fromtimestamp(i["published_ts"], timezone.utc).strftime("%Y-%m-%d")
        lines.append(f"{n}. {i['title']} ({i['sources']}, {day})")
        if i["summary"]:
            lines.append(f"   {i['summary']}")
        lines.append(f"   {i['url']}")
    a, b = characters[0], characters[-1]
    lines += [
        "", "## Task",
        f"Write a short comedic dialogue between {' and '.join(characters) if len(characters) < 3 else ', '.join(characters)}"
        " reacting to the story above "
        "(8-14 lines, about 20-40 seconds spoken). Stick to the facts in the headlines; "
        "the humor comes from how the characters react.",
        "", "Format, one line per turn, exactly:", "CHARACTER [emotion]: dialogue",
        "", "Example:", f"{a} [deadpan]: So that happened.", f"{b} [excited]: Oh, it gets better.",
        "", "Rules:",
        f"- Only these character names: {', '.join(characters)}.",
        f"- One emotion per line in square brackets, from: {', '.join(emotions)}.",
        "- Add `punchline` to the tag of the one or two funniest lines, e.g. [deadpan, punchline]: it gets a comic pause.",
        "- Add `interrupt` when a character cuts in on the previous speaker, e.g. [excited, interrupt].",
        "- Plain spoken text only: no stage directions, sound effects, markdown or emoji.",
        "- Return only the script lines.",
    ]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    if sys.argv[1:] == ["fetch"]:
        with db() as con:
            for r in fetch_all(con):
                print(f"{r['new']:4d} new / {r['fetched']:3d}  {r['source']}" + (f"  !! {r['error']}" if r["error"] else ""))
            print("total items:", con.execute("SELECT count(*) FROM items").fetchone()[0])
    else:
        print(__doc__)
