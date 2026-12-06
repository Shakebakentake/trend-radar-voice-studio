"""Phase 2 checks. Run: python tests/test_voices.py  (also works under pytest).
Offline tests need only FFmpeg. The two live tests skip themselves when their engine can't run."""
import sys
import tempfile
import wave
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent.parent))
import radar
import voices

TMP = Path(tempfile.mkdtemp())
PROFILE = {"engine": "kokoro", "voice_id": "am_michael", "fallback_voice": "en-US-GuyNeural", "speed": 1.0,
           "pitch": 0.0, "pause_before_ms": 400, "pause_after_ms": 250, "eq": "none"}


def tone(path, hz, ms=1000, sr=24000):
    t = np.arange(int(sr * ms / 1000)) / sr
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes((np.sin(2 * np.pi * hz * t) * 0.5 * 32767).astype("<i2").tobytes())
    return path


def read(path):
    with wave.open(str(path)) as w:
        assert (w.getframerate(), w.getnchannels(), w.getsampwidth()) == (48000, 1, 2)
        return np.frombuffer(w.readframes(w.getnframes()), "<i2") / 32768


def peak_hz(x):
    return np.argmax(np.abs(np.fft.rfft(x))) * 48000 / len(x)


def rms(x):
    return float(np.sqrt(np.mean(x ** 2)))


def test_pitch_shift_changes_pitch_not_length():
    src = tone(TMP / "a220.wav", 220)
    for semitones, expected in ((12, 440), (-12, 110), (0, 220)):
        voices.process(src, TMP / "p.wav", pitch=semitones)
        x = read(TMP / "p.wav")
        assert abs(peak_hz(x) - expected) < 3, (semitones, peak_hz(x))
        assert abs(len(x) / 48 - 1000) < 25, (semitones, len(x) / 48)  # atempo may clip <=20 ms of tail at +12


def test_pauses_are_exact_silence():
    voices.process(tone(TMP / "a220.wav", 220), TMP / "pad.wav", pad_before_ms=300, pad_after_ms=200)
    x = read(TMP / "pad.wav")
    assert abs(len(x) / 48 - 1500) < 3, len(x) / 48
    assert rms(x[: 48 * 295]) < 1e-4 and rms(x[-48 * 195:]) < 1e-4  # the pauses
    assert rms(x[48 * 320: 48 * 1280]) > 0.3  # the tone, untouched


def test_eq_presets():
    low, mid = tone(TMP / "a100.wav", 100), tone(TMP / "a1000.wav", 1000)
    for name in voices.EQ:  # every preset is a valid FFmpeg chain and keeps the length
        voices.process(mid, TMP / "eq.wav", eq=name)
        assert abs(len(read(TMP / "eq.wav")) / 48 - 1000) < 15, name
    voices.process(low, TMP / "low.wav", eq="phone")
    voices.process(mid, TMP / "mid.wav", eq="phone")
    assert rms(read(TMP / "low.wav")) < 0.5 * rms(read(TMP / "mid.wav"))  # phone band cuts the bass


def with_fake_engines(kokoro_missing=None, kokoro_fails=False, edge_fails=False):
    """Swap in engines that write a tone instead of calling a model. Returns (calls, restore)."""
    calls, real = [], dict(voices.ENGINES)

    def make(name, fails):
        def synth(text, voice, speed, out):
            if fails:
                raise RuntimeError("boom")
            calls.append((name, voice))
            tone(out, 220, 500)
            return [{"text": "hi", "start_ms": 100, "end_ms": 400}]
        return synth

    voices.ENGINES.update({
        "kokoro": {"missing": lambda: kokoro_missing, "voices": list, "synth": make("kokoro", kokoro_fails)},
        "edge-tts": {"missing": lambda: None, "voices": list, "synth": make("edge-tts", edge_fails)}})
    return calls, lambda: voices.ENGINES.update(real)


def test_fallback_switching():
    out = TMP / "raw.wav"
    calls, restore = with_fake_engines()  # preferred engine works: no fallback
    try:
        assert voices.synthesize(PROFILE, "hi", out)[::2] == ("kokoro", "") and calls == [("kokoro", "am_michael")]
    finally:
        restore()
    calls, restore = with_fake_engines(kokoro_missing="no model files")  # preferred engine absent
    try:
        engine, words, note = voices.synthesize(PROFILE, "hi", out)
        assert engine == "edge-tts" and calls == [("edge-tts", "en-US-GuyNeural")] and "no model files" in note
    finally:
        restore()
    calls, restore = with_fake_engines(kokoro_fails=True)  # preferred engine crashes mid-render
    try:
        engine, words, note = voices.synthesize(PROFILE, "hi", out)
        assert engine == "edge-tts" and "boom" in note and words
        edge_only = {**PROFILE, "engine": "edge-tts", "voice_id": "en-GB-RyanNeural"}  # no double attempt
        assert voices.synthesize(edge_only, "hi", out)[0] == "edge-tts" and calls[-1] == ("edge-tts", "en-GB-RyanNeural")
    finally:
        restore()
    calls, restore = with_fake_engines(kokoro_fails=True, edge_fails=True)  # nothing works: say so
    try:
        try:
            voices.synthesize(PROFILE, "hi", out)
            raise AssertionError("expected RuntimeError")
        except RuntimeError as e:
            assert "kokoro" in str(e) and "edge-tts" in str(e)
    finally:
        restore()


def test_render_line_bakes_punchline_pauses():
    calls, restore = with_fake_engines()
    try:
        plain = voices.render_line(PROFILE, "hi", TMP / "plain.wav")
        punch = voices.render_line(PROFILE, "hi", TMP / "punch.wav", punchline=True)
    finally:
        restore()
    assert plain["speech_start_ms"] == 0 and plain["words"][0]["start_ms"] == 100
    assert abs(punch["duration_ms"] - plain["duration_ms"] - 650) < 3  # 400 before + 250 after
    assert punch["speech_start_ms"] == 400 and punch["words"][0] == {"text": "hi", "start_ms": 500, "end_ms": 800}
    assert punch["speech_end_ms"] == punch["duration_ms"] - 250 and not (TMP / "punch.raw").exists()


def test_profiles_persist():
    con = radar.connect(":memory:")
    assert [p["name"] for p in voices.list_profiles(con)] == ["ALEX", "SAM"]  # seeded defaults
    voices.save_profile(con, "NARRATOR", **PROFILE)
    voices.save_profile(con, "NARRATOR", **{**PROFILE, "pitch": -3.0, "eq": "radio"})  # upsert, not duplicate
    got = voices.get_profile(con, "NARRATOR")
    assert got["pitch"] == -3.0 and got["eq"] == "radio" and got["pause_before_ms"] == 400
    assert len(voices.list_profiles(con)) == 3 and voices.get_profile(con, "NOBODY") is None


def live(engine, voice):
    """Real synthesis through one engine, no fallback allowed."""
    if voices.ENGINES[engine]["missing"]():
        return f"skipped: {voices.ENGINES[engine]['missing']()}"
    profile = {**PROFILE, "engine": engine, "voice_id": voice, "eq": "studio"}
    real_fallback, voices.FALLBACK = voices.FALLBACK, engine
    try:
        meta = voices.render_line(profile, "Well, that escalated quickly.", TMP / f"live-{engine}.wav", punchline=True)
    except Exception as e:
        if engine == "edge-tts" and ("connect" in str(e).lower() or "timeout" in str(e).lower()):
            return f"skipped: offline ({e})"
        raise
    finally:
        voices.FALLBACK = real_fallback
    x = read(TMP / f"live-{engine}.wav")
    assert meta["engine"] == engine and 1200 < meta["duration_ms"] < 8000, meta
    assert rms(x[: 48 * 390]) < 1e-3 and rms(x[48 * 400: -48 * 250]) > 0.01  # pause, then actual speech
    return meta


def test_edge_tts_live():
    meta = live("edge-tts", "en-US-GuyNeural")
    if isinstance(meta, str):
        return meta
    words = meta["words"]
    assert [w["text"].strip(".,").lower() for w in words] == ["well", "that", "escalated", "quickly"], words
    assert all(a["start_ms"] < a["end_ms"] <= b["start_ms"] + 50 for a, b in zip(words, words[1:])), words
    assert words[0]["start_ms"] >= 400 and words[-1]["end_ms"] <= meta["speech_end_ms"], (words, meta)


def test_kokoro_live():
    meta = live("kokoro", "am_michael")
    if isinstance(meta, str):
        return meta
    for lang, text in (("en-us", "Well, that escalated quickly."), ("en-gb", "The court said no; it's 2026, after all!")):
        # our cached phonemizer must stay identical to the library's slow per-call one
        assert voices.kokoro_phonemes(text, lang) == voices._kokoro().tokenizer.phonemize(text, lang), (lang, text)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            print("ok ", name, fn() or "")
