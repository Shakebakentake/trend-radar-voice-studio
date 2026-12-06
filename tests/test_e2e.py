"""End-to-end check: start the real app (python app.py) on a spare port with a throwaway data folder, then
drive the whole pipeline over HTTP: fetch a feed -> bookmark -> brief -> save script -> render -> download.
The feed is a local file, so only the voice step can need the internet (edge-tts, when Kokoro isn't installed).
Run: python tests/test_e2e.py"""
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request as u
import wave
from pathlib import Path

ROOT = Path(__file__).parent.parent
FEED = """<?xml version="1.0"?><rss version="2.0"><channel>
<item><title>Goose shuts down airport runway for three hours</title><link>https://example.com/goose</link>
<description>A single goose refused to leave the runway.</description></item>
<item><title>Airport runway shut down by goose that bit a negotiator</title><link>https://example.com/bite</link></item>
<item><title>Central bank holds interest rates steady</title><link>https://example.com/rates</link></item>
</channel></rss>"""


def test_whole_pipeline_over_http():
    home = Path(tempfile.mkdtemp())
    (home / "feed.xml").write_text(FEED, encoding="utf-8")
    (home / "config.json").write_text(json.dumps({
        "sources": [{"name": "Local Feed", "type": "rss", "url": (home / "feed.xml").as_uri(), "tags": ["weird"]}],
        "niches": {"finance": ["interest rates"]}}), encoding="utf-8")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    base = f"http://127.0.0.1:{port}"
    server = subprocess.Popen([sys.executable, str(ROOT / "app.py")], cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                              env={**os.environ, "TREND_RADAR_HOME": str(home), "TREND_RADAR_PORT": str(port)})

    def call(path, method="GET", body=None, timeout=600):
        req = u.Request(base + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                        headers={"Content-Type": "application/json"} if body is not None else {})
        try:
            with u.urlopen(req, timeout=timeout) as r:
                raw = r.read()
                return r.status, json.loads(raw) if "json" in r.headers["content-type"] else raw
        except u.HTTPError as e:
            return e.code, e.read().decode()

    try:
        for _ in range(60):  # wait for startup
            try:
                u.urlopen(base + "/api/meta", timeout=2)
                break
            except OSError:
                assert server.poll() is None, "app.py exited: " + server.stderr.read().decode()[-500:]
                time.sleep(0.5)
        page = call("/")[1].decode()
        assert all(tab in page for tab in ("Trend Feed", "Story Angles", "Character Voices", "Script to Audio"))

        # 1. radar: fetch -> dedup, tags, a two-headline topic
        status, report = call("/api/fetch", "POST")
        assert status == 200 and report == [{"source": "Local Feed", "fetched": 3, "new": 3, "error": None}], report
        assert call("/api/fetch", "POST")[1][0]["new"] == 0, "second fetch must not duplicate"
        items = call("/api/items")[1]
        goose = [i for i in items if "oose" in i["title"]]
        assert len(items) == 3 and len(goose) == 2 and goose[0]["cluster_id"] == goose[1]["cluster_id"] and goose[0]["cluster_n"] == 2
        assert [i["tags"] for i in items if "bank" in i["title"]] == ["finance,weird"]

        # 2. story angle: bookmark the topic, write the angle, get the brief
        sid = call("/api/bookmarks", "POST", {"item_ids": [i["id"] for i in goose], "story": "Goose vs airport"})[1]["story_id"]
        script = (ROOT / "tests" / "sample_script.txt").read_text(encoding="utf-8")
        assert call(f"/api/stories/{sid}", "PUT", {"name": "Goose vs airport", "angle": "The goose is winning", "script": script})[0] == 200
        brief = call(f"/api/stories/{sid}/brief")[1].decode()
        for needle in ("Goose shuts down airport runway", "The goose is winning", "ALEX, SAM", "punchline", "CHARACTER [emotion]: dialogue"):
            assert needle in brief, needle
        story = next(s for s in call("/api/stories")[1] if s["id"] == sid)
        assert len(story["items"]) == 2 and story["script"] == script

        # 3. voices: seeded profiles, engine report
        voices = call("/api/voices")[1]
        assert [p["name"] for p in voices["profiles"]] == ["ALEX", "SAM"] and {e["name"] for e in voices["engines"]} == {"kokoro", "edge-tts"}

        # 4. render the saved script, then fetch what it produced
        assert call("/api/render", "POST", {"script": "NOBODY: hi"})[0] == 422
        status, t = call("/api/render", "POST", {"script": story["script"]})
        if status == 502 and "No TTS engine" in str(t):
            return "pipeline ok up to rendering; render skipped (no Kokoro files and no internet for edge-tts)"
        assert status == 200, t
        assert len(t["lines"]) == 8 and 14000 < t["duration_ms"] < 30000 and abs(t["loudness_lufs"] + 14) <= 0.5 and t["true_peak_db"] <= -1.0, t
        assert sum(len(l["words"]) for l in t["lines"]) == len(" ".join(l["text"] for l in t["lines"]).split())
        wav = call(t["url"] + "master.wav")[1]
        (home / "master.wav").write_bytes(wav)
        with wave.open(str(home / "master.wav")) as w:
            assert (w.getframerate(), w.getnchannels()) == (48000, 1) and abs(w.getnframes() / 48 - t["duration_ms"]) <= 1
        served = call(t["url"] + "timeline.json")[1]
        assert served == {k: v for k, v in t.items() if k != "url"}
        assert call(t["url"] + t["lines"][3]["file"])[0] == 200
        assert [r["id"] for r in call("/api/renders")[1]] == [t["id"]]
        return f"fetch -> story -> brief -> render ({sorted({l['engine'] for l in t['lines']})}, {t['duration_ms'] / 1000:.1f} s, {t['loudness_lufs']} LUFS) -> download"
    finally:
        server.terminate()
        server.wait(10)


if __name__ == "__main__":
    print("ok  test_whole_pipeline_over_http", test_whole_pipeline_over_http() or "")
