# Quick start

Trend Radar & Voice Studio runs on your own PC. It collects news headlines, shows which stories are
spreading fastest, and turns a two-character script about one of them into a finished voice track with
word-by-word timing. No paid accounts or API keys.

## 1. What you need

- **Python 3.11 or newer** (3.11 to 3.14 for the local voices in step 3). It was built and tested on Windows 11 with Python 3.14 only.
- **FFmpeg 5.1 or newer.** Check with `ffmpeg -version`.
- **Internet** for the news feeds. Voices need it only if you skip step 3.

Install them on Windows with `winget install -e --id Python.Python.3.12` and
`winget install -e --id Gyan.FFmpeg`, on macOS with `brew install python@3.12 ffmpeg`, on Debian or Ubuntu
with `sudo apt install -y python3 python3-venv python3-pip ffmpeg`. Then open a new terminal.

## 2. Install (once)

Open a terminal in this folder and run:

```
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

On macOS and Linux the first two lines are `python3 -m venv .venv` and `source .venv/bin/activate`.
`README.md` has the same steps in more detail for each system.

## 3. Optional: voices that run on your PC (Kokoro)

Install one more package and put two model files (354 MB together) in a folder named `models`:

```
python -m pip install -r requirements-kokoro.txt
mkdir models
curl.exe -L -o models/kokoro-v1.0.onnx https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/kokoro-v1.0.onnx
curl.exe -L -o models/voices-v1.0.bin https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/voices-v1.0.bin
```

(On macOS and Linux type `curl` instead of `curl.exe`.)

If you skip this, the app uses Microsoft's free online voices (edge-tts) instead, automatically.
Those need internet and send the text of each line to Microsoft. They rely on the read-aloud service built
into the Edge browser, not an official public API, so they can stop working until edge-tts is updated.

## 4. Start it

```
python app.py
```

Open **http://127.0.0.1:8765** in your browser. Press Ctrl+C in the terminal to stop. Next time, activate
the environment again (the second line of step 2) before `python app.py`.
## 5. Make your first clip

1. **Trend Feed** — click **Refresh feeds** (about 20 seconds). The number on the left of each story is its
   *velocity*: higher means more outlets are covering it right now. Filter by topic, search, or sort.
   Click the star to bookmark a headline, or open "N headlines across N sources" and click
   **Bookmark all as one story**.
2. **Story Angles** — your bookmarks are here, grouped into stories. Write one sentence in **Angle** about
   what is funny or interesting. Click **Copy prompt brief** (or **Download .md**) and paste it into any AI
   chat or hand it to a writer. Paste the script you get back into **Finished script**.
3. **Character Voices** — each character in your scripts needs a voice here. ALEX and SAM are ready.
   Change the voice, speed, pitch, EQ and comic pauses, and click **Preview** to hear a test line.
4. **Script to Audio** — click **Render this script →** on the story (or paste a script, or click
   **Load sample script**), then **Render audio**. You get a waveform coloured by speaker, a player, and the
   script with each word lighting up as it is spoken. Click any word or anywhere on the waveform to jump there.
5. **Take the files** — use the two download links, or look in `data/audio/renders/<date-time>/`:
   `master.wav` (the finished track), `timeline.json` (the timing), and `lines/` (one WAV per line).

## Script format

One line per turn. Blank lines and lines starting with `#` are ignored.

```
ALEX [deadpan]: A goose has shut down an entire airport.
SAM [excited, interrupt]: One goose?
ALEX [deadpan, punchline]: It has not apologized.
```

- The name must match a character in **Character Voices** (capital letters, digits, underscores).
- The first word in the brackets is the emotion: `neutral`, `deadpan`, `excited`, `confused`, `smug`, `angry`,
  `panicked`, `sad`. It changes the pace, the pitch, and how long the character waits before speaking.
  `deadpan` leaves a beat; `excited` and `panicked` jump in early.
- `interrupt` makes the line start while the previous one is still finishing.
- `punchline` adds that character's own pauses before and after the line.

## What is in timeline.json

Times are milliseconds from the start of `master.wav`.

```
{ "duration_ms": 20663, "loudness_lufs": -14.1,
  "lines": [ { "character": "ALEX", "emotion": "deadpan", "start_ms": 0, "end_ms": 4212,
               "file": "lines/000_ALEX.wav", "engine": "kokoro",
               "words": [ { "text": "Breaking", "start_ms": 32, "end_ms": 633,
                            "peak": 0.75, "rms": 0.21, "timing": "estimated" } ] } ] }
```

- For captions, use each word's `text`, `start_ms` and `end_ms`.
- For lip-sync, use `rms` as mouth openness. (`peak` is nearly the same for every word.)
- `timing` is `engine` when the voice engine reported the word times (edge-tts) and `estimated` when the app
  worked them out from the audio (Kokoro). Estimates are usually within a video frame or two.

## Changing feeds and topics

Edit `config.json`, then click **Refresh feeds**.

- Add a feed: `{"name": "My Feed", "type": "rss", "url": "https://example.com/feed.xml", "tags": ["tech"]}`
- Turn one off: add `"enabled": false` to it.
- `niches` lists the keywords that put a headline under each topic button.

## Without the browser

```
python radar.py fetch                      # refresh the feeds
python mixer.py my_script.txt              # render a script file
python mixer.py my_script.txt out_folder   # ...into a folder you choose
```

## Check that everything works

```
python tests/run_all.py
```

It takes a few minutes because it renders real speech. The last line should say `20 passed, 0 failed`.

## If something goes wrong

| What you see | What to do |
|---|---|
| Reddit stories never appear | The Reddit sources are switched off in `config.json`: Reddit requires an API account for automated access and refuses requests without one. |
| The first render or preview is slow | Normal with Kokoro: about 30 seconds to load the voice model the first time after starting, then roughly as long as the audio itself. |
| "No TTS engine could render this line" | Kokoro's files are not in `models`, and there is no internet for the online voices. Fix either one. |
| "No voice profile for ..." | The script uses a character that is not in **Character Voices**. Add it there, or fix the name. |
| `ffmpeg` is not recognized | Install FFmpeg (step 1) and open a new terminal. |
| An "ffmpeg failed" error that mentions `latency` | Your FFmpeg is older than 5.1. Install a newer one. |
| The page will not open, or the port is busy | Start on another port: in PowerShell, `$env:TREND_RADAR_PORT = 8800; python app.py` (macOS and Linux: `TREND_RADAR_PORT=8800 python app.py`), then open http://127.0.0.1:8800. |
| "Copy prompt brief" says the clipboard is blocked | Use **Download .md** instead. |
| "The paging file is too small" | The PC is out of memory. Close other heavy programs; Kokoro needs about 1 GB free. |

## Privacy

- The app only listens on your own PC (`127.0.0.1`); nobody else on your network can open it.
- Refreshing feeds contacts the news sites in `config.json` and the Hacker News search service, nothing else.
- Kokoro voices run entirely on your PC.
- edge-tts voices send the text of each line to Microsoft's speech service.

For what was built, what was tested and what is still rough, see `PROGRESS.md`.
