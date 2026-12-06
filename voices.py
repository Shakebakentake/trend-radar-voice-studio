"""Voice engine: pluggable TTS adapters, character voice profiles, FFmpeg voice processing.

An engine is three functions in ENGINES:
  missing() -> None if usable, else a human-readable reason
  voices()  -> list of voice ids
  synth(text, voice, speed, out_path) -> word timings [{text, start_ms, end_ms}] or None; writes any
                                         audio container FFmpeg can read to out_path
To add one (e.g. chatterbox), write those three and register it. edge-tts is the always-on fallback.
"""
import asyncio
import importlib.util
import subprocess
import threading
import wave
from functools import lru_cache
from pathlib import Path

import radar

MODELS = radar.ROOT / "models"
AUDIO = radar.HOME / "data" / "audio"
SR = 48000
FALLBACK = "edge-tts"

# ---------- kokoro (local, via kokoro-onnx) ----------

KOKORO_FILES = [MODELS / "kokoro-v1.0.onnx", MODELS / "voices-v1.0.bin"]


def kokoro_missing():
    if not importlib.util.find_spec("kokoro_onnx"):
        return "package not installed (pip install -r requirements-kokoro.txt)"
    if not all(f.exists() for f in KOKORO_FILES):
        return "model files not found: put kokoro-v1.0.onnx and voices-v1.0.bin in the models folder"
    return None


@lru_cache(1)
def _kokoro():
    from kokoro_onnx import Kokoro
    return Kokoro(*map(str, KOKORO_FILES))


@lru_cache(None)
def _espeak(lang):
    _kokoro()  # its tokenizer points phonemizer at the bundled espeak-ng library
    from phonemizer.backend import EspeakBackend
    return EspeakBackend(lang, preserve_punctuation=True, with_stress=True)


ESPEAK_LOCK = threading.Lock()  # espeak-ng keeps global state


def kokoro_phonemes(text, lang):
    """Same output as kokoro-onnx's own tokenizer.phonemize(), which rebuilds the espeak backend on every
    call (measured 5-8 s per line here, vs under 1 s of actual inference). This builds it once per language."""
    with ESPEAK_LOCK:
        raw = _espeak(lang).phonemize([text.strip()])[0]
    return "".join(p for p in raw if p in _kokoro().tokenizer.vocab).strip()


def write_wav(path, samples, sr=SR):
    """Float samples in -1..1 -> mono 16-bit WAV."""
    import numpy as np
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes((np.clip(samples, -1, 1) * 32767).astype("<i2").tobytes())


def kokoro_synth(text, voice, speed, out_path):
    lang = "en-gb" if voice.startswith("b") else "en-us"
    samples, sr = _kokoro().create(kokoro_phonemes(text, lang), voice=voice, speed=speed, is_phonemes=True)
    write_wav(out_path, samples, sr)
    return None  # kokoro-onnx gives no word timings; the mixer estimates them


# ---------- edge-tts (Microsoft's online voices: no key, no GPU, needs internet) ----------

def edge_missing():
    return None if importlib.util.find_spec("edge_tts") else "package not installed (pip install edge-tts)"


@lru_cache(1)
def edge_voices():
    import edge_tts
    return sorted(v["ShortName"] for v in asyncio.run(edge_tts.list_voices()))


def edge_synth(text, voice, speed, out_path):
    import edge_tts

    async def run():
        words = []
        com = edge_tts.Communicate(text, voice, rate=f"{round((speed - 1) * 100):+d}%", boundary="WordBoundary")
        with open(out_path, "wb") as f:
            async for chunk in com.stream():
                if chunk["type"] == "audio":
                    f.write(chunk["data"])
                elif chunk["type"] == "WordBoundary":  # offsets are in 100 ns ticks
                    words.append({"text": chunk["text"], "start_ms": round(chunk["offset"] / 10000),
                                  "end_ms": round((chunk["offset"] + chunk["duration"]) / 10000)})
        return words

    return asyncio.run(run())


def kokoro_voices():
    import numpy as np
    return sorted(np.load(KOKORO_FILES[1]).files)  # read names from the voice pack; no 12 s model load just to list


ENGINES = {
    "kokoro": {"missing": kokoro_missing, "voices": kokoro_voices, "synth": kokoro_synth},
    "edge-tts": {"missing": edge_missing, "voices": edge_voices, "synth": edge_synth},
}


def engine_status():
    out = []
    for name, eng in ENGINES.items():
        missing, note, voice_ids = eng["missing"](), "", []
        if not missing:
            try:
                voice_ids = eng["voices"]()
            except Exception as e:  # e.g. offline: the engine may still work later, just no suggestions
                note = f"could not list voices ({type(e).__name__}: {e})"
        out.append({"name": name, "available": not missing, "reason": missing or note, "voices": voice_ids})
    return out


def synthesize(profile, text, out_path):
    """Run the profile's engine; if it is missing or fails, fall back to edge-tts with the profile's
    fallback voice. Returns (engine_used, words, note-about-what-failed)."""
    tried = []
    for name in dict.fromkeys([profile["engine"], FALLBACK]):
        eng = ENGINES.get(name)
        reason = eng["missing"]() if eng else "unknown engine"
        if not reason:
            voice = profile["voice_id"] if name == profile["engine"] else profile["fallback_voice"]
            try:
                return name, eng["synth"](text, voice, profile["speed"], out_path), "; ".join(tried)
            except Exception as e:
                reason = f"{type(e).__name__}: {e}"
        tried.append(f"{name}: {reason}")
    raise RuntimeError("No TTS engine could render this line. " + "; ".join(tried))


# ---------- FFmpeg voice processing ----------

EQ = {  # subtle on purpose; "phone" is the one deliberate effect
    "none": "",
    "studio": "highpass=f=80,equalizer=f=250:t=q:w=1.2:g=-2,equalizer=f=4500:t=q:w=1.5:g=2,highshelf=f=10000:g=1.5,"
              "acompressor=threshold=-20dB:ratio=2.5:attack=8:release=120:makeup=2",
    "radio": "highpass=f=150,lowpass=f=6500,equalizer=f=2800:t=q:w=1:g=4,"
             "acompressor=threshold=-22dB:ratio=4:attack=4:release=80:makeup=3",
    "warm": "highpass=f=70,lowshelf=f=200:g=3,highshelf=f=7000:g=-2",
    "phone": "highpass=f=350,lowpass=f=3200,acompressor=threshold=-20dB:ratio=5:makeup=4",
}


def process(src, out_wav, pitch=0.0, eq="none", pad_before_ms=0, pad_after_ms=0):
    """Any audio file -> 48 kHz mono 16-bit WAV with pitch shift (semitones, length preserved), EQ and silence padding."""
    f = [f"aresample={SR}"]
    if pitch:
        # Resample trick: shift pitch, then atempo restores the length. Measured: timing drift stays under
        # 10 ms even at +/-12 st (rubberband drifted up to 30 ms); atempo may clip <=20 ms of tail at +12 st.
        rate = round(SR * 2 ** (pitch / 12))
        f += [f"asetrate={rate}", f"aresample={SR}", f"atempo={SR / rate:.6f}"]
    if EQ[eq]:
        f.append(EQ[eq])
    if pad_before_ms:
        f.append(f"adelay={int(pad_before_ms)}:all=1")
    if pad_after_ms:
        f.append(f"apad=pad_dur={pad_after_ms / 1000}")
    r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(src), "-af", ",".join(f),
                        "-ac", "1", "-ar", str(SR), "-c:a", "pcm_s16le", str(out_wav)], capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    if r.returncode:
        raise RuntimeError("ffmpeg failed: " + r.stderr.strip()[-400:])


def wav_ms(path):
    with wave.open(str(path)) as w:
        return round(w.getnframes() / w.getframerate() * 1000)


def render_line(profile, text, out_wav, punchline=False):
    """One spoken line -> processed WAV. A punchline gets the profile's comic pauses baked in as silence.
    Returns what the mixer needs: which engine ran, duration, where speech sits, word timings if known."""
    out_wav = Path(out_wav)
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    raw = out_wav.with_suffix(".raw")
    before, after = (profile["pause_before_ms"], profile["pause_after_ms"]) if punchline else (0, 0)
    try:
        engine, words, note = synthesize(profile, text, raw)
        process(raw, out_wav, profile["pitch"], profile["eq"], before, after)
    finally:
        raw.unlink(missing_ok=True)
    dur = wav_ms(out_wav)
    return {"engine": engine, "fallback_note": note, "duration_ms": dur,
            "speech_start_ms": before, "speech_end_ms": dur - after,
            "words": words and [{**w, "start_ms": w["start_ms"] + before, "end_ms": w["end_ms"] + before} for w in words]}


# ---------- profiles ----------

FIELDS = ("engine", "voice_id", "fallback_voice", "speed", "pitch", "pause_before_ms", "pause_after_ms", "eq")


def list_profiles(con):
    return [dict(r) for r in con.execute("SELECT * FROM voices ORDER BY rowid")]


def get_profile(con, name):
    r = con.execute("SELECT * FROM voices WHERE name=?", (name,)).fetchone()
    return dict(r) if r else None


def save_profile(con, name, **p):
    con.execute(f"INSERT INTO voices(name, {', '.join(FIELDS)}) VALUES(?{',?' * len(FIELDS)})"
                f" ON CONFLICT(name) DO UPDATE SET {', '.join(f'{k}=excluded.{k}' for k in FIELDS)}",
                (name, *(p[k] for k in FIELDS)))
