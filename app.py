"""Trend Radar local web app.  Run: python app.py  ->  http://127.0.0.1:8765  (TREND_RADAR_PORT changes the port)"""
import json
import os
import re
import sqlite3
import time

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import mixer
import radar
import voices

app = FastAPI(title="Trend Radar")
voices.AUDIO.mkdir(parents=True, exist_ok=True)
app.mount("/audio", StaticFiles(directory=voices.AUDIO), name="audio")


@app.get("/")
def index():
    return FileResponse(radar.ROOT / "static" / "index.html")


@app.get("/api/meta")
def meta():
    cfg = radar.load_config()
    tags = sorted(set(cfg.get("niches", {})) | {t for s in cfg["sources"] for t in s.get("tags", [])})
    with radar.db() as con:
        n, last = con.execute("SELECT count(*), max(fetched_ts) FROM items").fetchone()
        characters = [p["name"] for p in voices.list_profiles(con)]
    return {"tags": tags, "items": n, "last_fetch": last, "sources": len(cfg["sources"]),
            "characters": characters, "emotions": list(mixer.EMOTIONS)}


@app.get("/api/items")
def items(tag: str = "", q: str = "", sort: str = "velocity", hours: float = 0, limit: int = 300):
    with radar.db() as con:
        return radar.list_items(con, tag, q, sort, hours, limit=min(limit, 1000))


@app.post("/api/fetch")
def fetch():
    with radar.db() as con:
        return radar.fetch_all(con)


class BookmarkIn(BaseModel):
    item_ids: list[int]
    story: str = "Unsorted"


@app.post("/api/bookmarks")
def add_bookmarks(body: BookmarkIn):
    with radar.db() as con:
        return {"story_id": radar.bookmark(con, body.item_ids, body.story)}


@app.delete("/api/bookmarks/{item_id}")
def remove_bookmark(item_id: int):
    with radar.db() as con:
        con.execute("DELETE FROM bookmarks WHERE item_id=?", (item_id,))


@app.get("/api/stories")
def stories():
    with radar.db() as con:
        return radar.list_stories(con)


class StoryIn(BaseModel):
    name: str
    angle: str = ""
    script: str = ""


@app.put("/api/stories/{sid}")
def save_story(sid: int, body: StoryIn):
    name = "Unsorted" if sid == 1 else body.name.strip()
    if not name:
        raise HTTPException(422, "Story name is empty")
    try:
        with radar.db() as con:
            con.execute("UPDATE stories SET name=?, angle=?, script=? WHERE id=?", (name, body.angle, body.script, sid))
    except sqlite3.IntegrityError:
        raise HTTPException(409, f"A story named '{name}' already exists")


@app.delete("/api/stories/{sid}")
def delete_story(sid: int):
    if sid == 1:
        raise HTTPException(400, "The Unsorted story can't be deleted")
    with radar.db() as con:
        con.execute("DELETE FROM stories WHERE id=?", (sid,))


@app.get("/api/stories/{sid}/brief", response_class=PlainTextResponse)
def story_brief(sid: int):
    with radar.db() as con:
        names = [p["name"] for p in voices.list_profiles(con)]  # the brief asks for the characters that have voices
        text = radar.brief(con, sid, names or ("ALEX", "SAM"), list(mixer.EMOTIONS))
    if text is None:
        raise HTTPException(404, "No such story")
    return text


# ---------- character voices ----------

NAME = re.compile(r"[A-Z][A-Z0-9_]{0,23}")


class VoiceIn(BaseModel):
    engine: str
    voice_id: str = Field(min_length=1, max_length=80)
    fallback_voice: str = Field(min_length=1, max_length=80)
    speed: float = Field(1.0, ge=0.5, le=2.0)
    pitch: float = Field(0, ge=-12, le=12)
    pause_before_ms: int = Field(0, ge=0, le=5000)
    pause_after_ms: int = Field(0, ge=0, le=5000)
    eq: str = "studio"


@app.get("/api/voices")
def get_voices():
    with radar.db() as con:
        return {"profiles": voices.list_profiles(con), "engines": voices.engine_status(), "eq": list(voices.EQ)}


@app.put("/api/voices/{name}")
def put_voice(name: str, body: VoiceIn):
    name = name.strip().upper()
    if not NAME.fullmatch(name):
        raise HTTPException(422, "Name must start with a letter and use only letters, digits or underscores (max 24)")
    if body.engine not in voices.ENGINES or body.eq not in voices.EQ:
        raise HTTPException(422, "Unknown engine or EQ preset")
    with radar.db() as con:
        voices.save_profile(con, name, **body.model_dump())
    return {"name": name}


@app.delete("/api/voices/{name}")
def delete_voice(name: str):
    with radar.db() as con:
        con.execute("DELETE FROM voices WHERE name=?", (name,))


class PreviewIn(BaseModel):
    text: str = Field(min_length=1, max_length=500)
    punchline: bool = False


@app.post("/api/voices/{name}/preview")
def preview_voice(name: str, body: PreviewIn):
    with radar.db() as con:
        profile = voices.get_profile(con, name)
    if not profile:
        raise HTTPException(404, "No such character")
    try:
        meta = voices.render_line(profile, body.text, voices.AUDIO / f"preview-{profile['name']}.wav", body.punchline)
    except RuntimeError as e:
        raise HTTPException(502, str(e))
    return {**meta, "url": f"/audio/preview-{profile['name']}.wav?t={time.time_ns()}"}


# ---------- script -> audio ----------

class RenderIn(BaseModel):
    script: str = Field(min_length=1, max_length=20000)


@app.post("/api/render")
def render(body: RenderIn):
    """Render a script. Returns the timeline plus `url`, the folder its master.wav and line files are served from."""
    try:
        timeline = mixer.render(body.script)
    except ValueError as e:  # the script is wrong: say how
        raise HTTPException(422, str(e))
    except RuntimeError as e:  # an engine or FFmpeg failed
        raise HTTPException(502, str(e))
    return {**timeline, "url": f"/audio/renders/{timeline['id']}/"}


@app.get("/api/renders")
def renders():
    """The 30 most recent renders, newest first."""
    out = []
    for path in sorted(mixer.RENDERS.glob("*/timeline.json"), reverse=True)[:30]:
        t = json.loads(path.read_text(encoding="utf-8"))
        out.append({"id": path.parent.name, "url": f"/audio/renders/{path.parent.name}/", "duration_ms": t["duration_ms"],
                    "lines": len(t["lines"]), "first": t["lines"][0]["text"][:60]})
    return out


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=int(os.environ.get("TREND_RADAR_PORT", 8765)))
