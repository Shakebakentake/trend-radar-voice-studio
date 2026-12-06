"""Dialogue mixer: script -> one WAV per line at -14 LUFS -> master track + timeline.json.

Script, text form (one line per turn; blank lines and # comments are ignored):
    ALEX [deadpan]: A goose has shut down an airport.
    SAM [excited, interrupt]: One goose?
    ALEX [deadpan, punchline]: It has not apologized.
The first tag is the emotion; `punchline` adds the character's comic pauses, `interrupt` talks over the
previous line. JSON form: a list (or {"lines": [...]}) of
    {"character", "text", "emotion"?, "punchline"?, "interrupt"?, "gap_ms"?}   (gap_ms < 0 overlaps)

CLI:  python mixer.py script.txt [output_folder]
"""
import json
import math
import re
import subprocess
import sys
import time
import wave
from pathlib import Path

import numpy as np

import radar
import voices

SR = voices.SR
TARGET_LUFS = -14.0
LIMIT_DB = -2.5  # limiter ceiling. Inter-sample peaks overshoot it by up to ~1 dB (measured), so true peak stays under -1 dBTP
RENDERS = voices.AUDIO / "renders"

# Timing and delivery knobs. emotion: (speed multiplier, pitch offset in semitones, gap before the line in ms).
# A negative gap starts the line before the previous one has finished: overlapping banter.
EMOTIONS = {
    "neutral": (1.00, 0.0, 180),
    "deadpan": (0.93, -0.5, 450),  # the beat
    "excited": (1.08, 1.0, -120),
    "confused": (0.96, 0.6, 320),
    "smug": (0.95, -0.3, 260),
    "angry": (1.05, -0.6, 60),
    "panicked": (1.14, 1.2, -200),
    "sad": (0.92, -0.8, 380),
}
INTERRUPT_MS = -350     # an `interrupt` line starts this long before the previous one ends
SAME_SPEAKER_MS = 120   # a character can't talk over themself
PUNCTUATION = set(",;:—.!?…")  # marks a voice usually pauses at

LINE = re.compile(r"([A-Z][A-Z0-9_]{0,23})\s*(?:\[([^\]]*)\])?\s*:\s*(\S.*)")
MODIFIERS = {"punchline", "interrupt"}


def parse_script(src):
    """Text or JSON script -> [{character, text, emotion, punchline, interrupt, gap_ms}]. Raises ValueError with the reason."""
    src = src.strip()
    lines = []
    if src[:1] in ("[", "{"):
        try:
            data = json.loads(src)
            for r in data["lines"] if isinstance(data, dict) else data:
                gap = r.get("gap_ms")
                lines.append({"character": str(r["character"]).strip().upper(), "text": str(r["text"]).strip(),
                              "emotion": str(r.get("emotion") or "neutral").strip().lower(),
                              "punchline": bool(r.get("punchline")), "interrupt": bool(r.get("interrupt")),
                              "gap_ms": None if gap is None else int(gap)})
        except (KeyError, TypeError, AttributeError) as e:
            raise ValueError(f"JSON script: every line needs \"character\" and \"text\" ({type(e).__name__}: {e})")
    else:
        for n, raw in enumerate(src.splitlines(), 1):
            raw = raw.strip()
            if not raw or raw.startswith("#"):
                continue
            m = LINE.fullmatch(raw)
            if not m:
                raise ValueError(f"Line {n}: expected `CHARACTER [emotion]: dialogue`, got `{raw[:60]}`")
            tags = [t.strip().lower() for t in (m[2] or "").split(",") if t.strip()]
            lines.append({"character": m[1], "text": m[3],
                          "emotion": next((t for t in tags if t not in MODIFIERS), "neutral"),
                          "punchline": "punchline" in tags, "interrupt": "interrupt" in tags, "gap_ms": None})
    if not lines or any(not l["text"] for l in lines):
        raise ValueError("The script has no dialogue, or a line with empty text")
    return lines


# ---------- audio helpers ----------

def read_wav(path):
    with wave.open(str(path)) as w:
        return np.frombuffer(w.readframes(w.getnframes()), "<i2") / 32768


def _ffmpeg(*args):
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-y", *map(str, args)], capture_output=True, text=True,
                       encoding="utf-8", errors="replace")  # FFmpeg prints UTF-8; the Windows default codec chokes on non-Latin paths
    if r.returncode:
        raise RuntimeError("ffmpeg failed: " + r.stderr.strip()[-400:])
    return r.stderr


def loudness(path):
    """(integrated LUFS, true peak dBFS) from FFmpeg's EBU R128 meter. Clips under 1 s are looped: the meter
    needs 400 ms blocks and reads -70 on anything shorter."""
    loops = max(0, math.ceil(1000 / max(voices.wav_ms(path), 1)) - 1)
    log = _ffmpeg("-stream_loop", loops, "-i", path, "-af", "ebur128=peak=true:framelog=verbose", "-f", "null", "-")
    lufs, peak = re.findall(r"I:\s+(\S+) LUFS", log), re.findall(r"Peak:\s+(\S+) dBFS", log)
    return float(lufs[-1]), float(peak[-1])  # "-inf" parses to float -inf


def normalize(src, dst, target=TARGET_LUFS, passes=5):
    """Gain to the target loudness with a limiter catching the peaks (speech at -14 LUFS would clip without one).
    The limiter costs a little loudness, so re-measure and correct; usually one or two passes. Audio whose
    loudness is mostly peaks may still land low: the returned (LUFS, true peak) of dst is the truth."""
    before = loudness(src)[0]
    if before < -60:
        raise RuntimeError(f"{Path(src).name} is silent; nothing to normalize")
    gain = target - before
    for _ in range(passes):
        # latency=true matters: without it alimiter delays the audio by its 5 ms attack and the timeline drifts
        _ffmpeg("-i", src, "-af", f"volume={gain:.2f}dB,alimiter=limit={10 ** (LIMIT_DB / 20):.4f}:level=false:latency=true",
                "-ar", SR, "-c:a", "pcm_s16le", dst)
        got = loudness(dst)
        if abs(got[0] - target) <= 0.15:
            break
        gain += target - got[0]
    return got


def speech_bounds(x, floor_db=-50, pre_ms=40, post_ms=60):
    """Sample range that holds the speech, with a little air. TTS engines pad lines with up to 1 s of silence."""
    loud = np.flatnonzero(np.abs(x) > 10 ** (floor_db / 20))
    if not len(loud):
        return 0, len(x)
    return max(int(loud[0]) - pre_ms * SR // 1000, 0), min(int(loud[-1]) + post_ms * SR // 1000, len(x))


# ---------- word timing ----------

def voiced_spans(x, min_gap_ms=100, floor_db=-35):
    """[start_ms, end_ms] runs of speech in a line, split wherever it goes quiet for at least min_gap_ms."""
    n = len(x) // 480
    frames = np.sqrt(np.mean(x[:n * 480].reshape(n, 480) ** 2, axis=1))  # RMS per 10 ms
    spans = []
    for i in map(int, np.flatnonzero(frames > frames.max() * 10 ** (floor_db / 20))):
        if spans and i - spans[-1][1] < min_gap_ms // 10:
            spans[-1][1] = i + 1
        else:
            spans.append([i, i + 1])
    return [[s * 10, e * 10] for s, e in spans]


def word_weight(word, last_in_phrase):
    """Relative speaking time of a word. Voices stretch the last word before a pause; x1.4 was the best fit of
    seven rules tried against 16 real edge-tts lines (worst error 208 -> 144 ms)."""
    return (len(re.sub(r"\W", "", word)) + 0.5) * (1.4 if last_in_phrase else 1)


def estimate_words(text, x, weight=word_weight):
    """Word timings for engines that report none (Kokoro). The pauses a voice makes at punctuation are found
    in the audio and used as anchors; between anchors, words share the time in proportion to their length.
    NOTE: within a phrase this is a proportional guess (error measured in tests/test_mixer.py); for
    frame-tight lip-sync swap in a timestamped Kokoro export or forced alignment."""
    words = text.split()
    spans = voiced_spans(x) or [[0, round(len(x) * 1000 / SR)]]
    breaks = [i + 1 for i, w in enumerate(words[:-1]) if w[-1] in PUNCTUATION]  # word indexes that follow a pause mark
    while len(spans) - 1 > len(breaks):  # more silences than punctuation: the shortest are just stop consonants
        i = min(range(len(spans) - 1), key=lambda i: spans[i + 1][0] - spans[i][1])
        spans[i:i + 2] = [[spans[i][0], spans[i + 1][1]]]
    if len(spans) - 1 < len(breaks):  # the voice ran through some commas: match each silence to the nearest mark
        size = [len(w) for w in words]
        voiced = sum(e - s for s, e in spans)
        chosen, spoken, lo = [], 0, 0
        for k, (s, e) in enumerate(spans[:-1]):
            spoken += e - s
            options = breaks[lo:len(breaks) - (len(spans) - 2 - k)]  # leave enough marks for the silences still to come
            pick = min(options, key=lambda b: abs(sum(size[:b]) / sum(size) - spoken / voiced))
            chosen.append(pick)
            lo = breaks.index(pick) + 1
        breaks = chosen
    out = []
    for (start, end), a, b in zip(spans, [0] + breaks, breaks + [len(words)]):
        weights = [weight(w, i == b - 1) for i, w in enumerate(words[a:b], a)]
        unit, t = (end - start) / sum(weights), float(start)
        for word, wt in zip(words[a:b], weights):
            out.append({"text": word, "start_ms": round(t), "end_ms": round(t + wt * unit), "timing": "estimated"})
            t += wt * unit
    return out


def engine_words(words, text, shift_ms, dur_ms):
    """Clean up an engine's word boundaries: one entry per word, on the trimmed line's clock, spelled as in the script."""
    out = []
    for w in words:
        parts = w["text"].split()  # edge-tts sometimes reports two words as one boundary ("The court")
        span, chars, t = w["end_ms"] - w["start_ms"], sum(map(len, parts)), w["start_ms"] - shift_ms
        for p in parts:
            d = span * len(p) / chars
            out.append({"text": p, "start_ms": round(min(max(t, 0), dur_ms)), "end_ms": round(min(max(t + d, 0), dur_ms)),
                        "timing": "engine" if len(parts) == 1 else "estimated"})
            t += d
    tokens = text.split()
    if len(tokens) == len(out):  # keep the script's punctuation and capitals for captions
        for w, token in zip(out, tokens):
            w["text"] = token
    return out


def snap_to_sound(words, x, floor_db=-50):
    """A word can't start while the audio is silent. edge-tts marks words from ~100 ms inside the pause before
    them (measured), so pull each word's edges in to the first and last non-silent sample of its own window."""
    loud = np.abs(x) > np.abs(x).max() * 10 ** (floor_db / 20)
    for w in words:
        first = int(w["start_ms"] * SR / 1000)
        hits = np.flatnonzero(loud[first:int(w["end_ms"] * SR / 1000)])
        if len(hits):
            w["start_ms"], w["end_ms"] = round((first + hits[0]) * 1000 / SR), round((first + hits[-1] + 1) * 1000 / SR)
    return words


# ---------- render ----------

def render(script, out_dir=None, profiles=None):
    """Render a script. Writes lines/NNN_NAME.wav, master.wav and timeline.json into out_dir; returns the timeline."""
    lines = parse_script(script)
    if profiles is None:
        with radar.db() as con:
            profiles = {p["name"]: p for p in voices.list_profiles(con)}
    unknown = sorted({l["character"] for l in lines} - set(profiles))
    if unknown:
        raise ValueError(f"No voice profile for {', '.join(unknown)}. Characters with voices: {', '.join(profiles)}")
    out = Path(out_dir or RENDERS / time.strftime("%Y%m%d-%H%M%S"))
    (out / "lines").mkdir(parents=True, exist_ok=True)
    to_samples = lambda ms: int(ms * SR / 1000)
    to_ms = lambda samples: round(samples * 1000 / SR)

    placed, timeline_lines = [], []
    cursor = prev_start = prev_len = owed_ms = 0  # end of speech so far; previous line's span; pause owed after a punchline
    prev_char = None
    for n, line in enumerate(lines):
        prof = profiles[line["character"]]
        speed_x, pitch_add, gap_ms = EMOTIONS.get(line["emotion"], EMOTIONS["neutral"])
        rel = f"lines/{n:03d}_{line['character']}.wav"
        raw = out / "lines" / f"{n:03d}.raw.wav"
        meta = voices.render_line({**prof, "speed": min(max(prof["speed"] * speed_x, 0.5), 2.0), "pitch": min(max(prof["pitch"] + pitch_add, -12), 12)},  # beyond an octave FFmpeg's atempo refuses
                                  line["text"], raw)
        x = read_wav(raw)
        a, b = speech_bounds(x)
        voices.write_wav(raw, x[a:b])
        normalize(raw, out / rel)
        raw.unlink()
        x = read_wav(out / rel)
        dur_ms = to_ms(len(x))
        words = snap_to_sound(engine_words(meta["words"], line["text"], to_ms(a), dur_ms) if meta["words"]
                              else estimate_words(line["text"], x), x)

        if line["gap_ms"] is not None:
            gap_ms = line["gap_ms"]
        elif line["interrupt"]:
            gap_ms = INTERRUPT_MS
        if line["character"] == prev_char:
            gap_ms = max(gap_ms, SAME_SPEAKER_MS)
        gap_ms += owed_ms + (prof["pause_before_ms"] if line["punchline"] else 0)
        # never start before the previous line is half done, however eager the interruption
        start = max(cursor + to_samples(gap_ms), prev_start + prev_len // 2, 0) if n else 0
        start = to_samples(to_ms(start))  # land on a whole millisecond so the timeline's times are exact, not rounded
        owed_ms = prof["pause_after_ms"] if line["punchline"] else 0
        placed.append((start, x))
        prev_start, prev_len, prev_char, cursor = start, len(x), line["character"], max(cursor, start + len(x))

        start_ms = to_ms(start)
        for w in words:
            seg = x[to_samples(w["start_ms"]):to_samples(w["end_ms"])]
            w.update(start_ms=w["start_ms"] + start_ms, end_ms=w["end_ms"] + start_ms,
                     peak=round(float(np.abs(seg).max()), 3) if len(seg) else 0.0,
                     rms=round(float(np.sqrt(np.mean(seg ** 2))), 3) if len(seg) else 0.0)
        timeline_lines.append({"index": n, "character": line["character"], "emotion": line["emotion"],
                               "punchline": line["punchline"], "interrupt": line["interrupt"], "text": line["text"],
                               "engine": meta["engine"], "fallback_note": meta["fallback_note"], "file": rel,
                               "start_ms": start_ms, "end_ms": start_ms + dur_ms,
                               "peak": round(float(np.abs(x).max()), 3), "words": words})

    mix = np.zeros(max(s + len(x) for s, x in placed))
    for s, x in placed:
        mix[s:s + len(x)] += x
    raw = out / "master.raw.wav"
    voices.write_wav(raw, mix / max(1.0, np.abs(mix).max() / 0.9))  # overlaps can sum past full scale
    lufs, peak = normalize(raw, out / "master.wav")
    raw.unlink()

    timeline = {"version": 1, "id": out.name, "audio": "master.wav", "sample_rate": SR, "duration_ms": to_ms(len(mix)),
                "loudness_lufs": lufs, "true_peak_db": peak,
                "notes": "Times are milliseconds from the start of master.wav. peak and rms are 0..1 amplitudes of that "
                         "speaker's own normalized line over the word; the limiter holds most peaks at its ceiling, "
                         "so rms is the better mouth-openness signal. timing is 'engine' (reported by the TTS "
                         "engine) or 'estimated' (anchored to pauses in the audio).",
                "lines": timeline_lines}
    (out / "timeline.json").write_text(json.dumps(timeline, indent=1, ensure_ascii=False), encoding="utf-8")
    return timeline


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    t = render(Path(sys.argv[1]).read_text(encoding="utf-8"), *sys.argv[2:3])
    print(f"{len(t['lines'])} lines, {t['duration_ms'] / 1000:.1f} s, {t['loudness_lufs']} LUFS, peak {t['true_peak_db']} dBTP")
    print("engines:", sorted({l["engine"] for l in t["lines"]}), "->", (Path(sys.argv[2]) if len(sys.argv) > 2 else RENDERS / t["id"]))
