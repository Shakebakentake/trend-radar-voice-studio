# Trend Radar & Voice Studio

Find the stories everyone is covering right now, then turn a short two-character script about one of them
into a finished voice track with word-by-word timing. It all runs on your own PC, in your browser, with no
paid accounts and no API keys.

![Trend Feed: stories ranked by how fast they are spreading](docs/screenshots/trend-feed.jpg)

*Screenshots use the bundled [offline demo](examples/demo): invented headlines from invented outlets.*

## Contents

- [What it does](#what-it-does)
- [How it works](#how-it-works)
- [What you need](#what-you-need)
- [Install and run](#install-and-run) — [Windows](#windows), [macOS](#macos), [Linux](#linux-debian-ubuntu-and-relatives)
- [All commands](#all-commands)
- [Walkthrough: your first clip](#walkthrough-your-first-clip)
- [Script format](#script-format)
- [Example output](#example-output)
- [Using timeline.json](#using-timelinejson)
- [Voices](#voices)
- [Configuration](#configuration)
- [HTTP API](#http-api)
- [Project layout](#project-layout)
- [Tests](#tests)
- [Accuracy and limits](#accuracy-and-limits)
- [Troubleshooting](#troubleshooting)
- [Privacy](#privacy)
- [Third-party software](#third-party-software)
- [Licence](#licence)

## What it does

**Trend radar**

- Pulls headlines from any RSS, Atom or RDF feed, plus the Hacker News front page. Twenty feeds across tech,
  gaming, finance, consumer, world and odd news are set up out of the box.
- Stores them in SQLite and removes duplicates: the same link, or the same headline from another outlet,
  is kept once and counted as another sighting.
- Groups related headlines into topics and gives each a **velocity** score: how many different sources are
  covering it, weighted by how recent the coverage is.
- Tags stories by topic using keyword lists you can edit.

**Story angles**

- Bookmark a headline, or a whole topic in one click, into a named story.
- Write the angle, then export a ready-made writing brief (headlines, sources, links and the exact script
  format) to give to a writer or paste into a chatbot. Paste the finished script back in.

**Voice studio**

- Give each character a voice: engine, voice, speed, pitch, EQ preset and comic pauses.
- Local voices with [Kokoro](https://github.com/thewh1teagle/kokoro-onnx). If Kokoro is not installed, or a
  line fails, the app falls back to Microsoft's free online voices (edge-tts) automatically.
- Renders one WAV per line, normalizes loudness to -14 LUFS, and mixes a master track with overlapping
  banter, interruptions and deadpan beats.
- Exports `timeline.json`: millisecond start and end for every line and every word, with amplitude per word,
  ready for captions or lip-sync in any video tool.
- Plays the result in the browser on a waveform coloured by speaker, with each word lighting up as it is spoken.

## How it works

```mermaid
flowchart LR
  A[RSS and Atom feeds<br>Hacker News] --> B[(SQLite<br>dedup and tags)]
  B --> C[Topic grouping<br>velocity score]
  C --> D[Story and angle<br>writing brief]
  D --> E[Script]
  E --> F[Voice engine<br>Kokoro or edge-tts]
  F --> G[Mixer<br>-14 LUFS, overlaps, beats]
  G --> H[master.wav<br>timeline.json]
```

## What you need

| | Needed for | Notes |
|---|---|---|
| **Python 3.11 or newer** | everything | Developed and tested on Windows 11 with Python 3.14. Local voices need Python 3.11 to 3.14: their packages do not install on 3.15 yet. |
| **FFmpeg 5.1 or newer** on your PATH | all audio | Older versions lack a limiter option the mixer relies on. Ubuntu 22.04 ships 4.4, which is too old. |
| **Git** | downloading the code | Optional: you can download a ZIP from GitHub instead. |
| **Python packages** | everything | Four packages in `requirements.txt`; pip installs them and their dependencies. |
| **Internet** | news feeds, online voices | Not needed for rendering once Kokoro is installed. |
| **Kokoro package and model files** (354 MB) | local voices | Optional: `requirements-kokoro.txt` plus two downloaded files. Without them the app uses the online voices. |

No GPU is needed. Kokoro runs on the CPU and uses about 1 GB of memory while rendering. Disk: about 200 MB for all the Python packages, 354 MB for the optional model files, and about 11 MB per minute of rendered audio (the app keeps every render until you delete it).

## Install and run

Pick your system. Every command is typed into a terminal: **PowerShell** on Windows, **Terminal** on macOS
and Linux. The macOS and Linux steps use standard commands but have not been tested by the author; the
Windows steps have.

### Windows

**1. Install Python, FFmpeg and Git** (skip any you already have):

```powershell
winget install -e --id Python.Python.3.12
winget install -e --id Gyan.FFmpeg
winget install -e --id Git.Git
```

Close the terminal and open a new one, then check that all three answer:

```powershell
python --version
ffmpeg -version
git --version
```

**2. Download the project:**

```powershell
git clone https://github.com/Shakebakentake/trend-radar-voice-studio.git
cd trend-radar-voice-studio
```

No Git? On the GitHub page click **Code → Download ZIP**, unzip it, and `cd` into the unzipped folder.

**3. Create a private Python environment for it and install the packages:**

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

If PowerShell refuses to run `Activate.ps1`, use Command Prompt (`cmd`) instead and type
`.venv\Scripts\activate.bat`. You know the environment is active when the prompt starts with `(.venv)`.

**4. Optional: install the local voices** (354 MB download; skip this to use the online voices):

```powershell
python -m pip install -r requirements-kokoro.txt
mkdir models
curl.exe -L -o models\kokoro-v1.0.onnx https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/kokoro-v1.0.onnx
curl.exe -L -o models\voices-v1.0.bin https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/voices-v1.0.bin
```

**5. Start it:**

```powershell
python app.py
```

Open **http://127.0.0.1:8765** in your browser. Press Ctrl+C in the terminal to stop.

### macOS

**1. Install Python, FFmpeg and Git** with [Homebrew](https://brew.sh):

```bash
brew install python@3.12 ffmpeg git
python3 --version
ffmpeg -version
```

**2. Download the project:**

```bash
git clone https://github.com/Shakebakentake/trend-radar-voice-studio.git
cd trend-radar-voice-studio
```

**3. Create an environment and install the packages:**

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

**4. Optional: install the local voices** (354 MB download):

```bash
python -m pip install -r requirements-kokoro.txt
mkdir models
curl -L -o models/kokoro-v1.0.onnx https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/kokoro-v1.0.onnx
curl -L -o models/voices-v1.0.bin https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/voices-v1.0.bin
```

**5. Start it:**

```bash
python app.py
```

Open **http://127.0.0.1:8765**. Press Ctrl+C to stop.

### Linux (Debian, Ubuntu and relatives)

**1. Install Python, FFmpeg and Git:**

```bash
sudo apt update
sudo apt install -y python3 python3-venv python3-pip ffmpeg git curl
python3 --version     # needs 3.11 or newer (3.11 to 3.14 for local voices)
ffmpeg -version       # needs 5.1 or newer
```

Ubuntu 24.04 and Debian 12 are new enough. Ubuntu 22.04 is not (Python 3.10, FFmpeg 4.4); upgrade the
system or install newer versions of both first.

**2 to 5** are the same as macOS: clone, `python3 -m venv .venv`, `source .venv/bin/activate`,
`python -m pip install -r requirements.txt`, optionally install the local voices, then `python app.py`.

### Check that it works

With the app's environment active:

```bash
python tests/run_all.py
```

It takes about three minutes and should end with `20 passed, 0 failed`. In the app, open
**Character Voices**: the top lines tell you which voice engines are ready.

### Starting it again later

```powershell
cd trend-radar-voice-studio
.venv\Scripts\Activate.ps1        # macOS and Linux: source .venv/bin/activate
python app.py
```

### Updating and removing

```bash
git pull                                     # get the latest code
python -m pip install -r requirements.txt    # pick up any new packages
```

To remove everything, delete the project folder. Nothing is installed outside it except Python, FFmpeg and
Git themselves.

## All commands

Run these from the project folder with the environment active.

| Command | What it does |
|---|---|
| `python app.py` | start the app at http://127.0.0.1:8765 |
| `$env:TREND_RADAR_PORT = 8800; python app.py` | start on another port (PowerShell) |
| `TREND_RADAR_PORT=8800 python app.py` | start on another port (macOS, Linux) |
| `python -m pip install -r requirements.txt` | install or update the required packages |
| `python -m pip install -r requirements-kokoro.txt` | install the optional local-voice package |
| `python radar.py fetch` | refresh the feeds without opening the browser |
| `python mixer.py my_script.txt` | render a script file into `data/audio/renders/<date-time>/` |
| `python mixer.py my_script.txt out_folder` | render a script file into a folder you choose |
| `python mixer.py examples/goose_airport.txt` | render the bundled sample script |
| `$env:TREND_RADAR_HOME = "examples/demo"; python app.py` | run the offline demo with invented headlines (PowerShell) |
| `TREND_RADAR_HOME=examples/demo python app.py` | run the offline demo (macOS, Linux) |
| `python examples/timeline_to_srt.py timeline.json > captions.srt` | turn a timeline into captions |
| `python tests/run_all.py` | run all 20 tests (about 3 minutes) |
| `python tests/test_radar.py` | run only the feed tests (instant, offline) |
| `python tests/test_voices.py` | run only the voice tests |
| `python tests/test_mixer.py` | run only the mixer and timing tests |
| `python tests/test_e2e.py` | run only the whole-pipeline test |
| `.venv\Scripts\Activate.ps1` | activate the environment (Windows PowerShell) |
| `source .venv/bin/activate` | activate the environment (macOS, Linux) |
| `deactivate` | leave the environment |

Calls to the running app are listed under [HTTP API](#http-api).

## Walkthrough: your first clip

**1. Trend Feed.** Click **Refresh feeds** (about 20 seconds). The number on the left of each story is its
velocity. Filter by topic, search, or change the sort order and time window. Open "N headlines across N
sources" to see every outlet covering a topic. Click a star to bookmark one headline, or
**Bookmark all as one story** to take the whole topic.

**2. Story Angles.** Your bookmarks appear here, grouped into stories. Write a sentence about what is funny
or interesting, then click **Copy prompt brief** or **Download .md**. Give the brief to whoever writes your
script, and paste the result into **Finished script**.

![Story Angles: grouped headlines, the angle, and the finished script](docs/screenshots/story-angles.jpg)

**3. Character Voices.** Every character named in a script needs a voice here. ALEX and SAM are ready to
use. Pick an engine and voice, adjust speed, pitch, EQ and the pauses around punchlines, and click
**Preview** to hear a test line.

![Character Voices: one card per character](docs/screenshots/character-voices.jpg)

**4. Script to Audio.** Click **Render this script →** on a story, paste a script, or click
**Load sample script**. Then click **Render audio**.

![Script to Audio: the script editor](docs/screenshots/script-editor.jpg)

You get a waveform coloured by speaker, a player, the loudness figures, and the script with the current
word highlighted as it plays. Darker patches on the waveform are two characters talking at once; the gaps
are beats. Click any word, or anywhere on the waveform, to jump there.

![The waveform player with the current word highlighted](docs/screenshots/waveform-player.jpg)

**5. Take the files.** Use the download links, or look in `data/audio/renders/<date-time>/`:

```
master.wav        the finished track, 48 kHz mono
timeline.json     timing for every line and word
lines/            one WAV per line, e.g. 000_ALEX.wav
```

## Script format

One line per turn. Blank lines and lines starting with `#` are ignored.

```
ALEX [deadpan]: Breaking news. A goose has shut down an entire airport.
SAM [excited]: One goose? Against a whole airport?
ALEX [deadpan]: They sent a negotiator. The goose bit him.
SAM [excited, interrupt]: It bit the negotiator!
SAM [deadpan, punchline]: The goose has not apologized.
```

- The **name** must match a character in Character Voices: capital letters, digits and underscores.
- The first word in the brackets is the **emotion**. Leave the brackets out for neutral.
- `interrupt` starts the line 350 ms before the previous one has finished.
- `punchline` adds that character's own pauses before and after the line.

| Emotion | Speed | Pitch | Gap before the line |
|---|---|---|---|
| `neutral` | 1.00× | 0 | 180 ms |
| `deadpan` | 0.93× | -0.5 semitones | 450 ms (the beat) |
| `excited` | 1.08× | +1.0 | starts 120 ms early |
| `confused` | 0.96× | +0.6 | 320 ms |
| `smug` | 0.95× | -0.3 | 260 ms |
| `angry` | 1.05× | -0.6 | 60 ms |
| `panicked` | 1.14× | +1.2 | starts 200 ms early |
| `sad` | 0.92× | -0.8 | 380 ms |

A line never starts before the previous one is half finished, and a character never talks over themself.
The table lives at the top of `mixer.py` if you want to tune it or add emotions.

Scripts can also be JSON, which additionally lets you set an exact gap:

```json
[
  {"character": "ALEX", "emotion": "deadpan", "text": "A goose has shut down an airport."},
  {"character": "SAM", "emotion": "excited", "text": "One goose?", "interrupt": true},
  {"character": "ALEX", "text": "It has not apologized.", "punchline": true, "gap_ms": 600}
]
```

## Example output

The [`examples`](examples) folder holds a real render of an eight-line script:

| File | What it is |
|---|---|
| [`goose_airport.txt`](examples/goose_airport.txt) | the script |
| [`goose_airport.mp3`](examples/goose_airport.mp3) | the rendered track (20.7 s, -14.1 LUFS, Kokoro voices), converted to MP3 to keep the repository small |
| [`goose_airport.timeline.json`](examples/goose_airport.timeline.json) | its timeline |
| [`timeline_to_srt.py`](examples/timeline_to_srt.py) | a 20-line example that turns a timeline into `.srt` captions |
| [`demo/`](examples/demo) | an offline demo: five invented news feeds, so you can try the whole app without the internet |

Reproduce it with `python mixer.py examples/goose_airport.txt`.

## Using timeline.json

All times are whole milliseconds from the start of `master.wav`.

```json
{
  "duration_ms": 20663,
  "loudness_lufs": -14.1,
  "true_peak_db": -1.5,
  "lines": [
    {
      "index": 0, "character": "ALEX", "emotion": "deadpan", "punchline": false, "interrupt": false,
      "text": "Breaking news. A goose has shut down an entire airport.",
      "engine": "kokoro", "file": "lines/000_ALEX.wav",
      "start_ms": 0, "end_ms": 4212, "peak": 0.75,
      "words": [
        {"text": "Breaking", "start_ms": 32, "end_ms": 633, "timing": "estimated", "peak": 0.75, "rms": 0.246}
      ]
    }
  ]
}
```

| Field | Meaning |
|---|---|
| `start_ms`, `end_ms` | when the line or word is heard in the master track |
| `rms` | average loudness of the word, 0 to 1. Use this for mouth openness. |
| `peak` | loudest sample in the word, 0 to 1. Nearly constant, because the limiter holds peaks at its ceiling. |
| `timing` | `engine`: reported by the voice engine (edge-tts). `estimated`: worked out from the audio (Kokoro). |
| `engine` | which voice engine actually rendered the line |
| `file` | that line on its own, already trimmed and normalized |

**Captions.** One caption per line:

```bash
python examples/timeline_to_srt.py examples/goose_airport.timeline.json > captions.srt
```

```
1
00:00:00,000 --> 00:00:04,212
ALEX: Breaking news. A goose has shut down an entire airport.

2
00:00:04,092 --> 00:00:05,988
SAM: One goose? Against a whole airport?
```

**Lip-sync.** Walk the words and drive a mouth with `rms`:

```python
import json

timeline = json.load(open("timeline.json", encoding="utf-8"))
for line in timeline["lines"]:
    for word in line["words"]:
        # between start_ms and end_ms, open this character's mouth by word["rms"]
        print(line["character"], word["start_ms"], word["end_ms"], word["rms"], word["text"])
```

## Voices

| | Kokoro | edge-tts |
|---|---|---|
| Runs | on your PC | on Microsoft's servers |
| Needs | the two model files in `models/` | internet |
| Voices | 54 (for example `am_michael`, `af_heart`, `bf_emma`) | about 300, in many languages (for example `en-US-GuyNeural`) |
| Speed | first line after starting takes about 30 s; after that roughly as long as the audio | a few seconds per line |
| Word timing | estimated from the audio | reported by the engine |

Each character has a main engine and voice, plus a fallback edge-tts voice. A line that the main engine
cannot render is rendered with the fallback, and the result says why.

EQ presets: `none`, `studio` (gentle clean-up and compression), `radio` (narrower and punchier), `warm`
(more low end) and `phone` (a telephone effect).

To add another engine, write three functions (`missing`, `voices`, `synth`) and register them in
`ENGINES` in `voices.py`.

## Configuration

**Feeds and topics** are in `config.json`. Edit it, then click Refresh feeds.

```json
{"name": "My Feed", "type": "rss", "url": "https://example.com/feed.xml", "tags": ["tech"]}
```

- `type` is `rss` (also reads Atom and RDF), `hn` (Hacker News front page) or `reddit`.
- Add `"enabled": false` to switch a source off, and `"limit": 20` to take fewer items.
- `niches` maps each topic button to the keywords that put a headline under it.
- `retain_days` (14) is how long unbookmarked stories are kept.

The six Reddit sources are switched off. Reddit's terms require an API account for automated access and it
refuses requests that come without one, so they are left in only as a starting point if you add your own
authorised access.

**Environment variables**

| Variable | Effect |
|---|---|
| `TREND_RADAR_PORT` | port to listen on (default 8765) |
| `TREND_RADAR_HOME` | folder that holds `config.json` and `data/` (default: the project folder) |

## HTTP API

The page is a thin client over a JSON API, so everything can be scripted. Interactive documentation is at
`http://127.0.0.1:8765/docs` while the app is running.

| Method and path | What it does |
|---|---|
| `GET /api/items?tag=&q=&sort=&hours=` | stories; `sort` is `velocity`, `new` or `engagement` |
| `POST /api/fetch` | refresh every enabled source; returns a per-source report |
| `POST /api/bookmarks` | `{"item_ids": [1, 2], "story": "Name"}` |
| `DELETE /api/bookmarks/{item_id}` | remove a bookmark |
| `GET /api/stories` | stories with their headlines, angle and script |
| `PUT /api/stories/{id}` | save name, angle and script |
| `GET /api/stories/{id}/brief` | the writing brief as text |
| `GET /api/voices` | character profiles, engine status, EQ presets |
| `PUT /api/voices/{NAME}` | create or update a character |
| `POST /api/voices/{NAME}/preview` | render one test line |
| `POST /api/render` | `{"script": "..."}` → the timeline plus the URL of its audio |
| `GET /api/renders` | the 30 most recent renders |

```bash
curl -X POST http://127.0.0.1:8765/api/render -H "Content-Type: application/json" \
  -d '{"script": "ALEX [deadpan]: So that happened.\nSAM [excited]: Oh, it gets better."}'
```

## Project layout

| File | Role |
|---|---|
| `app.py` | the web server and JSON API |
| `radar.py` | feed fetching and parsing, SQLite storage, dedup, tagging, velocity, stories, briefs |
| `voices.py` | voice engines, fallback, character profiles, FFmpeg voice processing |
| `mixer.py` | script parser, loudness, line placement, word timing, `timeline.json` |
| `static/index.html` | the whole user interface, one file, no build step |
| `config.json` | feeds and topic keywords |
| `tests/` | the test suite |
| `examples/` | a sample script with its rendered audio and timeline |
| `QUICKSTART.md` | a shorter guide for non-technical users |
| `PROGRESS.md` | development notes: what was built, measured and left out |

`radar.py` uses only the Python standard library. Nothing is fetched from a CDN; the page works offline.

## Tests

```bash
python tests/run_all.py
```

Twenty tests, about three minutes, because the live ones render real speech. They need FFmpeg, write their scratch files to your temp folder, and the live ones need internet. Tests that cannot run on your
machine (no internet, or no Kokoro files) report `skipped` and say why.

| Area | What is checked |
|---|---|
| Feeds | RSS 2.0, Atom and RDF parsing, dedup, unsafe links, tagging, velocity |
| Voices | fallback when an engine is missing or crashes, pitch shift, pauses, EQ presets, profiles, live engines |
| Loudness | -14 LUFS reached on quiet and spiky signals, cross-checked against an independent ITU-R BS.1770 meter written in the test |
| Timing | the timeline compared with the audio itself, using test engines that emit tone bursts at known times |
| Whole pipeline | starts the real server and goes from a feed to a downloaded WAV over HTTP |

## Accuracy and limits

Measured on the 20-second sample script:

- **Loudness:** -14.1 LUFS with both engines; true peak below -1 dBTP.
- **Line timing:** exact to the millisecond. Each line's own file matches the master at its `start_ms`.
- **Word timing, edge-tts:** as reported by the engine. After a pause it marks a word roughly 90 ms before it
  is audible; the app pulls those word edges in to where the sound starts.
- **Word timing, Kokoro:** estimated, because the model outputs audio only. Compared with edge-tts's own
  boundaries on the same sentences, the estimate was 26 to 36 ms off on average and 144 ms at worst.
- **Pitch-shifted lines** can have a word onset smeared up to about 30 ms early.

Known limits:

- A render blocks until it finishes; there is no progress bar, and changing one line re-renders all of them.
- The master is mono speech only: no music, sound effects or stereo placement.
- Topic grouping compares headline words with a simple stemmer. It is good at "same event, different
  outlet" and will sometimes miss or over-group.
- Reddit sources are off by default (see [Configuration](#configuration)).

## Troubleshooting

| What you see | What to do |
|---|---|
| The first render or preview is slow | Normal with Kokoro: about 30 seconds to load the model after starting. |
| "No TTS engine could render this line" | Kokoro's files are not in `models/` and there is no internet for the online voices. Fix either one. |
| "No voice profile for ..." | The script uses a character that is not in Character Voices. Add it, or fix the name. |
| `ffmpeg` is not recognized | Install FFmpeg and open a new terminal. |
| An "ffmpeg failed" error that mentions `latency` | Your FFmpeg is older than 5.1. Install a newer one. |
| pip says "externally-managed-environment" | You skipped the environment step. Run `python3 -m venv .venv` and activate it first. |
| `python` is not recognized (macOS, Linux) | Activate the environment, or type `python3`. |
| The port is busy | Pick another: `TREND_RADAR_PORT=8800 python app.py` (PowerShell: `$env:TREND_RADAR_PORT = 8800; python app.py`). |
| "Copy prompt brief" says the clipboard is blocked | Use **Download .md** instead. |
| Out-of-memory errors while rendering | Close other heavy programs; Kokoro needs about 1 GB free. |

## Privacy

- The server listens on `127.0.0.1` only, so nothing else on your network can open it.
- Refreshing contacts the feed sites in `config.json` and the Hacker News search service, and nothing else.
- Kokoro voices run entirely on your PC.
- edge-tts voices send the text of each line to Microsoft's speech service. With the basic install these
  are the only voices, so every rendered line goes there until you install the local voices.
- Opening Character Voices asks Microsoft's service for its list of voices, once per run, even if you only
  use Kokoro.
- The app itself has no telemetry and no accounts. (ONNX Runtime, which runs Kokoro, documents its own
  telemetry behaviour on Windows in its `Privacy.md`.)

### Things to know before you publish what you make

- **edge-tts is unofficial.** It uses the read-aloud voice service built into the Microsoft Edge browser,
  not a public API. Microsoft has changed it several times, which breaks the library until it is updated
  (`python -m pip install -U edge-tts`), and Microsoft's terms do not clearly cover using that audio in
  published or commercial work. For anything commercial, use the Kokoro voices or a paid speech service.
- **Kokoro** and its voices are published under the Apache-2.0 licence.
- **Feeds.** Publishers offer their feeds for personal, non-commercial reading with a link back, which is what this app
  does. Using their headlines commercially, or republishing them in bulk, needs their permission.

## Third-party software

This repository contains only its own source code. It relies on the following, which you install yourself
and which keep their own licences:

| Software | Used for | Licence |
|---|---|---|
| [FastAPI](https://github.com/fastapi/fastapi), [Uvicorn](https://github.com/encode/uvicorn) | web server | MIT, BSD-3-Clause |
| [NumPy](https://numpy.org) | audio maths | BSD-3-Clause |
| [edge-tts](https://github.com/rany2/edge-tts) | online voices | LGPL-3.0 |
| [kokoro-onnx](https://github.com/thewh1teagle/kokoro-onnx), [ONNX Runtime](https://onnxruntime.ai) | local voices | MIT |
| [phonemizer-fork](https://pypi.org/project/phonemizer-fork/), [espeak-ng](https://github.com/espeak-ng/espeak-ng) | text to phonemes for Kokoro; installed only with `requirements-kokoro.txt` | GPL-3.0 |
| [Kokoro-82M](https://huggingface.co/hexgrad/Kokoro-82M) model and voices | local voices | Apache-2.0 |
| [FFmpeg](https://ffmpeg.org) | audio processing | LGPL or GPL, depending on the build |

Headlines belong to their publishers. The app stores them on your PC for your own reading and links back
to the source; please do not redistribute a database of them.

## Licence

[MIT](LICENSE). You can use, change and share this code, including commercially, as long as the copyright
notice stays with it. The third-party software listed above keeps its own licences.
