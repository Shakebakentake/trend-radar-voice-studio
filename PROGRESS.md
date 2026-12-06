# Trend Radar & Multi-Voice Audio Studio — Progress

Last updated: 2026-11-28

## Status

| Phase | What | Status |
|---|---|---|
| 1 | Local Trend & Absurdity Radar | **Done, tested** (Reddit sources blocked — see Known issues) |
| 2 | Multi-character local voice engine | **Done, tested** with Kokoro (local, CPU) and edge-tts (fallback) |
| 3 | Dialogue mixer & timing export | **Done, tested** |
| 4 | Full WebUI, end-to-end tests, QUICKSTART.md | **Done, tested**: 20 of 20 automated tests pass, every tab clicked through in a browser |

All four phases are built. What is still rough is under Known issues. `QUICKSTART.md` is the user guide.

## Run it

```
pip install -r requirements.txt
python app.py            # http://127.0.0.1:8765
python radar.py fetch    # fetch from the command line instead of the Refresh button
python mixer.py tests/sample_script.txt   # script -> data/audio/renders/<time>/master.wav + timeline.json
python tests/run_all.py                   # all 20 tests, about 3 minutes
```

`TREND_RADAR_PORT` changes the port. `TREND_RADAR_HOME` moves `config.json` and `data/` to another folder
(the end-to-end test uses it to run against a throwaway copy).

## Phase 1 — what exists

| File | Role |
|---|---|
| `radar.py` | Everything non-web: fetchers (RSS/Atom/RDF, Hacker News, Reddit), SQLite schema, dedup, tagging, velocity, stories, prompt brief. Stdlib only. |
| `app.py` | FastAPI app: JSON API + serves the page. Binds to 127.0.0.1 only. |
| `static/index.html` | Single-page UI, no build step. Tabs: Trend Feed, Story Angles. |
| `config.json` | Sources (26) and niche keyword lists. Edit this to add/remove feeds or tags. |
| `tests/test_radar.py` | 5 offline checks. |
| `data/radar.db` | Created on first run. |

How the pieces behave:

- **Sources** — `config.json` entries of type `rss` (any RSS 2.0 / Atom / RDF URL), `hn` (front page via Algolia),
  or `reddit` (`sub`, optional `sort`). Each has `tags`, optional `limit` and `"enabled": false`.
- **Dedup** — one row per story. Same link (tracking parameters stripped) or same headline within 3 days
  from another source adds a *sighting* instead of a new row. Non-http(s) links are dropped.
- **Tags** — a source's own tags plus any niche whose keyword appears as a whole word in the title or summary.
- **Velocity** — headlines from the last 48h are clustered into topics by shared significant words, then
  `velocity = distinct sources × mentions weighted by recency (6h half-life)`. A lone fresh story ≈ 1.
- **Story Angles** — star a headline (goes to "Unsorted") or "Bookmark all N as one story" on a topic.
  Move headlines between stories, write an angle, copy/download the prompt brief, paste the finished
  `CHARACTER [emotion]: dialogue` script back; it is stored on the story for Phase 3.
- Unbookmarked items older than `retain_days` (14) are pruned on each fetch.

## Phase 1 — test results (2026-11-28)

- Offline tests: 5/5 pass — three feed dialects, dedup + unsafe URL rejection, tagging, velocity
  (cross-source and decay), story/brief round trip.
- Live fetch: 20 of 26 sources returned data, 577 stories, 21 topics covered by more than one source.
  Top topics were correct groupings (e.g. 5 headlines from 4 outlets on one event). Refresh takes ~18s.
- API: every endpoint exercised over HTTP, including the error cases (duplicate story name → 409,
  deleting Unsorted → 400, unknown story → 404).
- Browser: feed renders, tag/search/sort controls load, star, bookmark-all, story tab, angle + script
  save, brief content all confirmed in the page.

## Phase 2 — what exists

| File | Role |
|---|---|
| `voices.py` | TTS adapters (`kokoro`, `edge-tts`), fallback logic, FFmpeg processing, profile storage. |
| `app.py` | Added `/api/voices` (list, save, delete, preview) and serves rendered audio from `/audio`. |
| `static/index.html` | Added the Character Voices tab. |
| `tests/test_voices.py` | 6 offline checks + 2 live engine checks that skip when the engine can't run. |

How the pieces behave:

- **Engines** — each engine is three functions (`missing`, `voices`, `synth`) registered in `voices.ENGINES`.
  `kokoro` runs locally through `kokoro-onnx` once its two model files are in `models/`. `edge-tts` uses
  Microsoft's online voices: no key, no GPU, but it needs internet and sends the line text to Microsoft.
- **Fallback** — a line is rendered with the profile's engine; if that engine is missing or throws, the line
  is rendered with edge-tts and the profile's fallback voice, and the result says why.
- **Profiles** (SQLite table `voices`, keyed by character name as written in scripts) — engine, voice ID,
  fallback voice, speed, pitch (semitones), pause before/after a punchline (ms), EQ preset.
  ALEX and SAM are seeded. Story briefs now list the characters that have profiles.
- **Processing** — every line becomes a 48 kHz mono 16-bit WAV. Speed is applied by the engine; pitch, EQ
  (`none`, `studio`, `radio`, `warm`, `phone`) and pauses by FFmpeg. Pauses are baked into punchline
  lines as silence, and the returned word timings are shifted to match.
- `voices.render_line()` returns engine used, duration, speech start/end and word timings: the hand-off to Phase 3.

## Phase 2 — test results (2026-11-28)

- Offline tests: 6/6 pass — pitch shift (±12 semitones lands on the right frequency, length kept),
  pauses (exact, silent), all EQ presets, fallback switching (engine missing, engine crashing, both failing,
  no double attempt), punchline metadata, profile persistence.
- Live edge-tts test: pass — real speech rendered, four word timings in order and inside the speech window.
- Live Kokoro test: pass (after downloading the two model files into `models/`) — real speech rendered,
  54 voices listed, and the cached phonemizer gives the same phonemes as the library's own for US and UK text.
- Kokoro speed on this CPU: first line after starting the app ~30 s (model + espeak load), then about
  3-4 s for a 2.5 s line. It was 12-15 s per line until the phonemizer was cached (see `kokoro_phonemes`).
- Browser with Kokoro: tab shows "kokoro — ready, 54 voices"; preview reported "Rendered with kokoro" and played.
- API over HTTP: profile save/validation errors/delete, preview with and without punchline (pause added
  exactly 800 ms for a 500 + 300 profile), audio served as WAV.
- Browser: Character Voices tab renders, slider change autosaves, preview renders and loads in the player
  with the fallback reason shown, adding a character works. Deleting a character was not clicked
  (confirm dialog); the delete endpoint was tested over HTTP.

## Phase 3 — what exists

| File | Role |
|---|---|
| `mixer.py` | Script parser, loudness normalizer, line placement, word timing, `timeline.json` export. CLI included. |
| `app.py` | Added `POST /api/render` (`{"script": "..."}` -> timeline + the URL its audio is served from). |
| `tests/test_mixer.py` | 4 offline checks + 2 live checks. `tests/sample_script.txt` is the 20-second, 2-character sample. |

How the pieces behave:

- **Script** — text (`CHARACTER [emotion, punchline, interrupt]: dialogue`, `#` comments allowed) or JSON
  (list of `{character, text, emotion?, punchline?, interrupt?, gap_ms?}`). Errors name the line and the reason.
  Every character needs a voice profile.
- **Emotions** — `neutral, deadpan, excited, confused, smug, angry, panicked, sad`. Each one nudges speed and
  pitch and sets the gap before the line (table `EMOTIONS` at the top of `mixer.py`; unknown emotions = neutral).
  `deadpan` waits 450 ms (the beat); `excited` and `panicked` start before the previous line ends (banter).
  `interrupt` overlaps by 350 ms; `punchline` adds the character's own pauses before and after.
  A line never starts before the previous one is half done, and a character never overlaps themself.
- **Per line** — render through the voice engine, trim the engine's silence padding, normalize to -14 LUFS.
- **Loudness** — measured with FFmpeg's EBU R128 meter, gained to -14 LUFS, peaks caught by a limiter, then
  re-measured and corrected until within 0.15 LU. The master goes through the same step after mixing.
- **Word timing** — edge-tts lines use the engine's word boundaries; Kokoro lines are estimated: pauses found
  in the audio anchor each phrase, and words share the time between anchors by length. All word edges are
  pulled in to where their own audio stops being silent.
- **Output** — `data/audio/renders/<time>/`: `master.wav` (48 kHz mono), `lines/NNN_NAME.wav`, `timeline.json`
  with, per line: character, emotion, engine, file, start/end ms; per word: text, start/end ms, peak, rms,
  and whether the timing is `engine` or `estimated`. Times are whole milliseconds from the start of the master.

## Phase 3 — test results (2026-11-28)

- Offline, 4/4: parser (text + JSON + six kinds of bad input); normalizer hits -14 LUFS on a quiet and a
  spiky signal; **timeline checked against the audio** using fake engines that emit tone bursts at known times
  (line starts exact, word windows contain sound, the deadpan beat is silent, overlap and pause sizes as designed).
- FFmpeg's loudness reading is cross-checked by an independent BS.1770 meter written in the test: they agree
  to within 0.01 LU.
- Live 20-second sample, both engines:
  - Kokoro: 20.7 s, -14.1 LUFS, true peak -1.5 dBTP, 53 words, all estimated.
  - edge-tts: 22.3 s, -14.1 LUFS, true peak -2.1 dBTP, 53 words, all engine-timed.
  - Each non-overlapping line's own file matches the master at its `start_ms` (correlation 1.0).
- Estimated word timing vs edge-tts's own boundaries on a real 17-word line: 26 ms average difference once
  edge-tts's constant lead is removed, worst 62 ms. Across 16 other lines the average was 36 ms, worst 144 ms.
- `POST /api/render` over HTTP: bad format, unknown character and empty script each return 422 with the
  reason; a JSON script rendered in 17 s and its files were served.
- Not done: nobody has listened to the result. All checks are numeric.

## Phase 4 — what exists

| File | Role |
|---|---|
| `static/index.html` | Added the **Script to Audio** tab; Story Angles got a "Render this script" button. |
| `app.py` | Added `GET /api/renders` (the 30 latest); `/api/meta` now lists characters and emotions. |
| `tests/test_e2e.py` | Starts the real app on a spare port with a throwaway data folder and drives it over HTTP. |
| `tests/run_all.py` | Runs all four test files and prints one summary. |
| `QUICKSTART.md` | Plain-English guide: install, first clip, script format, timeline fields, troubleshooting. |

The Script to Audio tab: script editor (draft kept in the browser), **Render audio** with an elapsed-time
readout, a waveform drawn from the WAV itself and coloured by speaker (overlaps show as mixed patches),
the browser's audio player, loudness figures, download links, and the script with each word highlighted as
it plays. Clicking a word or the waveform seeks. Previous renders can be reopened from a list.

## Phase 4 — test results (2026-11-28)

`python tests/run_all.py`: **20 passed, 0 failed, none skipped.** By requested area:

| Area | Tests | Result |
|---|---|---|
| Feed parsing | RSS 2.0, Atom and RDF parsing; dedup; unsafe links; tagging; velocity | 5 pass |
| Voice fallback switching | engine missing, engine crashing, both failing, no double attempt; live edge-tts and Kokoro | 8 pass |
| Loudness normalization | -14 LUFS on quiet and spiky signals, cross-checked by an independent meter; sample at -14.1 LUFS on both engines | pass |
| Timestamp JSON accuracy | timeline checked against tone bursts at known times; the 20-second, 2-character sample: every line found in the master at its `start_ms`, 53 of 53 words timed | pass |
| Whole pipeline | fetch a feed -> topic grouping -> bookmark -> brief -> save script -> render -> download WAV and timeline, over HTTP against `python app.py` | pass |

Browser, Script to Audio tab: sample rendered in 37 s; waveform painted from 991,814 samples; 8 caption
lines and 53 words; clicking a word started playback there and the highlighted word matched the playhead at
two later checks; an unknown character produced a readable error; an earlier render reopened from the list;
"Render this script" on a story carried its script across.

Issues found and fixed in this phase: a test fixture whose headlines did not actually form one topic.
Issues found and fixed in earlier phases are listed under each phase's results.

## Known issues

- **Reddit: 0 of 6 subs fetched.** From this machine Reddit answers keyless requests with 403 (JSON) and
  429/404 (RSS), even one request at a time. The fetcher tries JSON, then RSS, then backs off for 10 minutes
  so it cannot slow a refresh. It may work on another network or later; reliable access needs a free Reddit
  API app (a key), which this project is avoiding. Not fixed; the six Reddit sources ship switched off in
  `config.json`.
- **Nobody has listened to the audio.** Every check is numeric or structural. Whether the voices, pacing and
  pauses sound good is still to be judged by ear.
- **"Copy prompt brief" not confirmed.** The test browser blocked clipboard writes, so only the
  fallback message was seen. Expected to work in Chrome/Edge on localhost; "Download .md" is the fallback.
- **Download links and the Delete buttons were not clicked** in the browser (downloads need approval, deletes
  open a confirm dialog). The files and endpoints behind them were tested over HTTP.
- Only tested on Windows 11 with Python 3.14 in a dark-themed browser pane.
- Dropped during setup: Yahoo Finance RSS (404), HuffPost Weird News (empty), Dawn (timed out).
- **Kokoro runs on CPU, not the GPU.** The installed onnxruntime has no CUDA provider; speed is roughly
  1-2.7x realtime depending on what else the machine is doing. Its model files (`kokoro-v1.0.onnx` 326 MB,
  `voices-v1.0.bin` 28 MB, from `github.com/thewh1teagle/kokoro-onnx/releases/tag/model-files-v1.0`) live in
  `models/`; on another machine, download them again or every line falls back to edge-tts.
- **Kokoro word times are estimates** (the model file outputs audio only). Expect about one video frame of
  error on average and up to ~150 ms on an unlucky word. Phrase starts and ends are tied to the audio.
- **edge-tts marks words about 90 ms before they are audible** after a pause (measured). The mixer corrects
  word edges that fall in silence; boundaries inside continuous speech are left as the engine reports them.
- Per-word `peak` is nearly constant (the limiter's ceiling, 0.75) because -14 LUFS speech needs 4-5 dB of
  limiting. Use `rms` for mouth openness.
- Pitch shifting smears a hard onset up to ~30 ms early (measured 26 ms) and at +12 semitones can clip 20 ms
  off a line's tail. Lines with no pitch offset are sample-accurate.
- A render blocks until it is finished (about 1x the audio length with Kokoro, plus ~30 s on the first one
  after starting the app). There is no progress report or cache: changing one line re-renders all of them.
- This machine ran out of memory once during testing ("paging file too small") while other programs
  held ~16 GB. Kokoro needs roughly 1 GB free.
- Deleting every voice profile brings ALEX and SAM back (defaults are seeded whenever the table is empty).

## Deliberately left out

- Auto-refresh on a timer — Refresh button / `python radar.py fetch` only.
- Editing sources from the UI — edit `config.json`.
- Deleting old renders from the UI — remove folders under `data/audio/renders/` by hand.
- Stereo placement of speakers, background music, sound effects — the master is mono speech only.
- Line cache and render progress — add when re-renders feel slow.
- Topic clustering uses a naive word stem (marked `NOTE:` in `radar.py`); upgrade if groupings get noisy.
- `chatterbox` (voice cloning) — needs PyTorch and an older Python than the 3.14 here. Add it as a fourth
  entry in `voices.ENGINES` when cloning is wanted.
- `pydub` — FFmpeg is called directly, which covers the same filters with one less dependency.

## Environment notes

- Python 3.14.6, FFmpeg 9.1 on PATH, numpy and onnxruntime 1.29 (CPU). No GPU is used.
- Package versions used: `fastapi` 0.165, `uvicorn` 0.55, `edge-tts` 7.3.1,
  `kokoro-onnx` 0.4.7.
