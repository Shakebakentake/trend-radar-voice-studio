"""Phase 1 checks, offline. Run: python tests/test_radar.py  (also works under pytest)."""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
import radar

RSS = b"""<?xml version="1.0"?><rss version="2.0" xmlns:content="http://purl.org/rss/1.0/modules/content/"><channel>
<item><title>Goose &amp; Co. shuts airport</title><link>https://example.com/a?utm_source=rss</link>
<description>&lt;p&gt;A &lt;b&gt;goose&lt;/b&gt; did it.&lt;/p&gt;</description><pubDate>Sat, 28 Nov 2026 10:00:00 GMT</pubDate></item>
<item><title>Bad link</title><link>javascript:alert(1)</link></item></channel></rss>"""

ATOM = b"""<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>Atom story</title>
<link rel="self" href="https://example.com/self.xml"/><link rel="alternate" href="https://example.com/b"/>
<summary>Sum</summary><updated>2026-11-28T10:00:00Z</updated></entry></feed>"""

RDF = b"""<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" xmlns="http://purl.org/rss/1.0/"
xmlns:dc="http://purl.org/dc/elements/1.1/"><item><title>RDF story</title><link>https://example.com/c</link>
<dc:date>2026-11-28T10:00:00+00:00</dc:date></item></rdf:RDF>"""

EXPECTED_TS = 1795860000.0  # 2026-11-28T10:00:00Z


def test_parse_three_feed_dialects():
    rss, atom, rdf = radar.parse_feed(RSS), radar.parse_feed(ATOM), radar.parse_feed(RDF)
    assert rss[0]["title"] == "Goose & Co. shuts airport"
    assert rss[0]["summary"] == "A goose did it."
    assert atom[0]["url"] == "https://example.com/b" and atom[0]["summary"] == "Sum"
    assert rdf[0]["url"] == "https://example.com/c"
    assert rss[0]["published_ts"] == atom[0]["published_ts"] == rdf[0]["published_ts"] == EXPECTED_TS


def test_dedup_and_unsafe_urls():
    con = radar.connect(":memory:")
    assert radar.ingest(con, "A", radar.parse_feed(RSS)) == 1  # javascript: link dropped
    # same URL minus tracking params, then same headline at a different URL -> sightings, not new rows
    assert radar.ingest(con, "B", [{"title": "Other words entirely here", "url": "http://www.example.com/a/"}]) == 0
    assert radar.ingest(con, "C", [{"title": "Goose & Co. Shuts Airport!", "url": "https://other.com/x"}]) == 0
    assert con.execute("SELECT count(*) FROM items").fetchone()[0] == 1
    assert con.execute("SELECT count(*) FROM sightings").fetchone()[0] == 3


def test_tagging():
    con = radar.connect(":memory:")
    res = radar.compile_niches({"tech": ["ai"], "weird": ["goose"]})
    radar.ingest(con, "A", [{"title": "Goose trained by AI startup", "url": "https://e.com/1"},
                            {"title": "Mountain air is good for you", "url": "https://e.com/2"}], res, ["world"])
    tags = [r[0] for r in con.execute("SELECT tags FROM items ORDER BY id")]
    assert tags == ["tech,weird,world", "world"]  # "air" must not match the keyword "ai"


def test_velocity_rewards_cross_source_and_freshness():
    con, now = radar.connect(":memory:"), time.time()
    def add(src, title, n, age_h=1):
        radar.ingest(con, src, [{"title": title, "url": f"https://{src}.com/{n}", "published_ts": now - age_h * 3600}], now=now)
    add("bbc", "Nintendo announces Switch 3 console launch date", 1)
    add("verge", "Switch 3 launch date announced by Nintendo", 2)
    add("polygon", "Nintendo's Switch 3 console launches in March", 3)
    add("bbc", "Central bank holds interest rates steady", 4)
    add("verge", "Old senator retires quietly from parliament", 5, age_h=40)
    radar.score_velocity(con, now=now)
    v = {r["id"]: dict(r) for r in con.execute("SELECT * FROM items")}
    assert v[1]["cluster_id"] == v[2]["cluster_id"] == v[3]["cluster_id"] == 1
    assert v[1]["cluster_n"] == 3 and v[1]["cluster_sources"] == 3
    assert v[4]["cluster_id"] == 4 and v[4]["cluster_n"] == 1
    assert v[1]["velocity"] > 5 * v[4]["velocity"] > 0  # 3 sources x 3 mentions vs a lone story
    assert v[4]["velocity"] > 10 * v[5]["velocity"]  # same shape, 40h old: decayed


def test_story_roundtrip():
    con = radar.connect(":memory:")
    radar.ingest(con, "A", radar.parse_feed(RSS))
    sid = radar.bookmark(con, [1], "Goose saga")
    con.execute("UPDATE stories SET angle=?, script=? WHERE id=?", ("Birds are winning", "ALEX [deadpan]: Honk.", sid))
    story = next(s for s in radar.list_stories(con) if s["id"] == sid)
    assert [i["title"] for i in story["items"]] == ["Goose & Co. shuts airport"] and story["script"].startswith("ALEX")
    text = radar.brief(con, sid)
    for needle in ("Goose saga", "Birds are winning", "Goose & Co. shuts airport", "https://example.com/a",
                   "CHARACTER [emotion]: dialogue"):
        assert needle in text, needle
    assert radar.bookmark(con, [1]) == 1  # re-bookmark moves it back to Unsorted
    assert con.execute("SELECT count(*) FROM bookmarks").fetchone()[0] == 1


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok ", name)
