"""Phase 3 checks. Run: python tests/test_mixer.py  (also works under pytest).
Offline tests use fake engines that emit tone bursts at known times, so the timeline can be checked against
the audio itself. Live tests use the real engines and skip themselves when none can run."""
import json
import sys
import tempfile
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent.parent))
import mixer
import radar
import voices

TMP = Path(tempfile.mkdtemp())
SR = 48000
BASE = {"speed": 1.0, "pitch": 0.0, "pause_before_ms": 0, "pause_after_ms": 0, "eq": "none", "fallback_voice": "low"}
PROFILES = {"A": {**BASE, "name": "A", "engine": "edge-tts", "voice_id": "low", "pause_before_ms": 400, "pause_after_ms": 250},
            "B": {**BASE, "name": "B", "engine": "kokoro", "voice_id": "high"}}


def at(x, start_ms, end_ms):
    return x[int(start_ms * 48):int(end_ms * 48)]


def rms(x):
    return float(np.sqrt(np.mean(x ** 2))) if len(x) else 0.0


def lufs_numpy(x):
    """Independent ITU-R BS.1770 integrated loudness (K-weighting, 400 ms blocks, both gates), to cross-check FFmpeg's meter."""
    def biquad(x, b, a):
        y, x1, x2, y1, y2 = [], 0.0, 0.0, 0.0, 0.0
        for v in x.tolist():
            o = b[0] * v + b[1] * x1 + b[2] * x2 - a[1] * y1 - a[2] * y2
            x2, x1, y2, y1 = x1, v, y1, o
            y.append(o)
        return np.array(y)
    x = biquad(x, [1.53512485958697, -2.69169618940638, 1.19839281085285], [1.0, -1.69065929318241, 0.73248077421585])
    x = biquad(x, [1.0, -2.0, 1.0], [1.0, -1.99004745483398, 0.99007225036621])
    power = np.array([np.mean(x[i:i + 19200] ** 2) for i in range(0, len(x) - 19200 + 1, 4800)])
    level = lambda p: -0.691 + 10 * np.log10(p)
    power = power[level(power + 1e-12) > -70]
    return float(level(power[level(power) > level(power.mean()) - 10].mean()))


def fake_engines():
    """edge-tts and kokoro replaced by tone-burst generators: 150 ms silence, then 200 ms of tone per word with
    100 ms between, then 300 ms silence. 'edge-tts' reports the word times, 'kokoro' reports none."""
    real = dict(voices.ENGINES)

    def make(reports_words):
        def synth(text, voice, speed, out):
            t = np.arange(SR // 5) / SR
            burst = np.sin(2 * np.pi * (220 if voice == "low" else 660) * t) * 0.5
            parts, words, now = [np.zeros(SR * 150 // 1000)], [], 150
            for w in text.split():
                parts += [burst, np.zeros(SR // 10)]
                words.append({"text": w.strip(".,!?"), "start_ms": now, "end_ms": now + 200})
                now += 300
            voices.write_wav(out, np.concatenate(parts + [np.zeros(SR * 200 // 1000)]))
            return words if reports_words else None
        return {"missing": lambda: None, "voices": list, "synth": synth}

    voices.ENGINES.update({"edge-tts": make(True), "kokoro": make(False)})
    return lambda: voices.ENGINES.update(real)


def test_parse_text_and_json():
    text = mixer.parse_script("""
        # a comment
        ALEX [deadpan]: A goose: it has shut down an airport.
        SAM [excited, interrupt]: One goose?
        ALEX [Punchline, smug]: Yes.
        SAM: Wow.""")
    assert [l["character"] for l in text] == ["ALEX", "SAM", "ALEX", "SAM"]
    assert text[0] == {"character": "ALEX", "text": "A goose: it has shut down an airport.", "emotion": "deadpan",
                       "punchline": False, "interrupt": False, "gap_ms": None}
    assert (text[1]["emotion"], text[1]["interrupt"]) == ("excited", True)
    assert (text[2]["emotion"], text[2]["punchline"]) == ("smug", True) and text[3]["emotion"] == "neutral"
    as_json = mixer.parse_script(json.dumps({"lines": [
        {"character": "alex", "text": " Hi. ", "emotion": "Deadpan", "punchline": True, "gap_ms": -200},
        {"character": "SAM", "text": "Hey."}]}))
    assert as_json[0] == {"character": "ALEX", "text": "Hi.", "emotion": "deadpan", "punchline": True,
                          "interrupt": False, "gap_ms": -200}
    assert as_json[1]["emotion"] == "neutral" and mixer.parse_script('[{"character": "A", "text": "x"}]')[0]["character"] == "A"


def test_parse_errors_say_what_is_wrong():
    for bad, needle in (("ALEX [deadpan]: fine\nthis is not a line", "Line 2"), ("", "no dialogue"), ("# only a comment", "no dialogue"),
                        ('[{"character": "A"}]', "text"), ('[{"character": "A", "text": ""}]', "empty"), ("[1, 2", "")):
        try:
            mixer.parse_script(bad)
            raise AssertionError(f"accepted: {bad!r}")
        except ValueError as e:
            assert needle in str(e), (bad, str(e))
    try:
        mixer.render("ZED: hello", TMP / "unknown", PROFILES)
        raise AssertionError("rendered an unknown character")
    except ValueError as e:
        assert "ZED" in str(e) and "A, B" in str(e)


def test_normalize_hits_minus_14_lufs():
    t = np.arange(SR * 3) / SR
    quiet = np.sin(2 * np.pi * 440 * t) * 0.01
    peaky = np.sin(2 * np.pi * 300 * t) * 0.05
    peaky[(np.arange(len(t)) % 12000) < 480] *= 6  # 10 ms spikes, speech-like 15 dB crest: the limiter has to work
    folder = TMP / "папка Á"  # non-Latin folder names once broke FFmpeg output decoding on Windows
    folder.mkdir(exist_ok=True)
    for name, x in (("quiet", quiet), ("peaky", peaky)):
        voices.write_wav(folder / f"{name}.wav", x)
        lufs, peak = mixer.normalize(folder / f"{name}.wav", folder / f"{name}-14.wav")
        y = mixer.read_wav(folder / f"{name}-14.wav")
        assert abs(lufs + 14) <= 0.3 and abs(lufs_numpy(y) + 14) <= 0.5, (name, lufs, lufs_numpy(y))
        assert peak <= -1.0 and len(y) == len(x), (name, peak, len(y), len(x))


def test_timeline_matches_the_audio():
    restore = fake_engines()
    try:
        t = mixer.render("A: one two three\nB [neutral, interrupt]: four five\nA [deadpan, punchline]: six\nB: seven eight",
                         TMP / "fake", PROFILES)
    finally:
        restore()
    lines, master = t["lines"], mixer.read_wav(TMP / "fake" / "master.wav")
    # placement: interrupt overlaps by 350 ms; deadpan beat (450) + A's pause before a punchline (400);
    # then neutral gap (180) + A's pause after the punchline (250)
    assert [l["start_ms"] for l in lines][:2] == [0, 550] and lines[0]["end_ms"] == 900, lines[:2]
    assert abs(lines[2]["start_ms"] - max(lines[0]["end_ms"], lines[1]["end_ms"]) - 850) <= 15, lines[2]
    assert abs(lines[3]["start_ms"] - lines[2]["end_ms"] - 430) <= 15, lines[3]
    assert [w["timing"] for w in lines[0]["words"]] == ["engine"] * 3 and lines[1]["words"][0]["timing"] == "estimated"
    assert [(w["start_ms"], w["end_ms"]) for w in lines[0]["words"]] == [(40, 240), (340, 540), (640, 840)], lines[0]["words"]
    for line in lines:
        assert [w["text"] for w in line["words"]] == line["text"].split()
        assert abs(voices.wav_ms(TMP / "fake" / line["file"]) - (line["end_ms"] - line["start_ms"])) <= 1
        for w, nxt in zip(line["words"], line["words"][1:] + [None]):
            assert line["start_ms"] <= w["start_ms"] < w["end_ms"] <= line["end_ms"] and (not nxt or w["end_ms"] <= nxt["start_ms"]), w
            assert rms(at(master, w["start_ms"] + 20, w["end_ms"] - 20)) > 0.03 and 0.05 < w["peak"] <= 1, w  # the word is audible there
    # Onsets, where nothing overlaps: exact on plain lines. Line 2 is pitch-shifted (deadpan), and FFmpeg's
    # atempo smears a hard onset up to ~30 ms early (measured 26 ms), so that is its tolerance.
    for w, tol in ((lines[0]["words"][0], 5), (lines[0]["words"][1], 5), (lines[2]["words"][0], 35)):
        assert rms(at(master, w["start_ms"] - tol - 20, w["start_ms"] - tol)) < 0.01, w
        assert rms(at(master, w["start_ms"] + tol, w["start_ms"] + tol + 20)) > 0.05, w
    assert rms(at(master, lines[1]["end_ms"] + 20, lines[2]["start_ms"] - 20)) < 0.003  # the deadpan beat is silent
    # master + file on disk
    assert abs(len(master) / 48 - t["duration_ms"]) <= 1 and t["duration_ms"] == lines[3]["end_ms"]
    assert abs(t["loudness_lufs"] + 14) <= 0.5 and abs(lufs_numpy(master) + 14) <= 0.7, (t["loudness_lufs"], lufs_numpy(master))
    assert json.loads((TMP / "fake" / "timeline.json").read_text(encoding="utf-8")) == t
    assert not list((TMP / "fake").rglob("*.raw*"))  # no temp files left behind


def edge_profile():
    return {**BASE, "engine": "edge-tts", "voice_id": "en-US-GuyNeural", "fallback_voice": "en-US-GuyNeural", "eq": "studio"}


def test_estimator_error_live():
    """How far off are estimated word times? Estimate on a real edge-tts line and compare with the engine's own."""
    if voices.edge_missing():
        return "skipped: " + voices.edge_missing()
    text = "They sent a negotiator, but the goose bit him. Flights resumed after three hours, and nobody apologized."
    try:
        meta = voices.render_line(edge_profile(), text, TMP / "est.wav")
    except RuntimeError as e:
        return f"skipped: {e}"
    real = mixer.engine_words(meta["words"], text, 0, meta["duration_ms"])
    est = mixer.estimate_words(text, mixer.read_wav(TMP / "est.wav"))
    assert len(est) == len(real) == len(text.split()), (len(est), len(real))
    diff = np.array([a["start_ms"] - b["start_ms"] for a, b in zip(est, real)])
    # edge-tts marks a word ~70-100 ms before it is audible; that constant lead is not estimator error
    jitter = np.abs(diff - np.median(diff))
    assert np.abs(diff).mean() < 120 and jitter.mean() < 70 and jitter.max() < 200, diff.tolist()
    return (f"estimated vs engine word starts: {np.abs(diff).mean():.0f} ms apart on average, "
            f"{jitter.mean():.0f} ms once the engine's constant lead ({np.median(diff):.0f} ms) is removed, worst {jitter.max():.0f} ms")


def test_sample_script_live():
    """The 20-second, 2-character sample through the real engines: Kokoro (if installed) and edge-tts."""
    script = (Path(__file__).parent / "sample_script.txt").read_text(encoding="utf-8")
    seeded = {p["name"]: p for p in voices.list_profiles(radar.connect(":memory:"))}  # ALEX + SAM defaults
    report = []
    for engine in ("kokoro", "edge-tts"):
        if voices.ENGINES[engine]["missing"]():
            report.append(f"{engine} skipped ({voices.ENGINES[engine]['missing']()})")
            continue
        profiles = {n: {**p, "engine": engine, "voice_id": p["voice_id"] if engine == "kokoro" else p["fallback_voice"]}
                    for n, p in seeded.items()}
        try:
            t = mixer.render(script, TMP / f"sample-{engine}", profiles)
        except RuntimeError as e:
            if "No TTS engine" in str(e):
                report.append(f"{engine} skipped (offline)")
                continue
            raise
        master, lines = mixer.read_wav(TMP / f"sample-{engine}" / "master.wav"), t["lines"]
        assert len(lines) == 8 and {l["character"] for l in lines} == {"ALEX", "SAM"} and {l["engine"] for l in lines} == {engine}
        assert 14000 < t["duration_ms"] < 30000 and abs(len(master) / 48 - t["duration_ms"]) <= 1, t["duration_ms"]
        assert abs(t["loudness_lufs"] + 14) <= 0.5 and abs(lufs_numpy(master) + 14) <= 0.7, (t["loudness_lufs"], lufs_numpy(master))
        assert t["true_peak_db"] <= -1.0, t["true_peak_db"]
        assert lines[5]["start_ms"] < lines[4]["end_ms"], "the interrupt should talk over the line before it"
        assert lines[7]["start_ms"] - lines[6]["end_ms"] >= 450 + profiles["SAM"]["pause_before_ms"] - 5, "deadpan beat + punchline pause"
        words, matches = [w for l in lines for w in l["words"]], []
        assert len(words) == len(" ".join(l["text"] for l in lines).split()), "one timeline entry per script word"
        for line in lines:
            assert [w["text"] for w in line["words"]] == line["text"].split(), line["words"]
            for w, nxt in zip(line["words"], line["words"][1:] + [None]):
                assert line["start_ms"] <= w["start_ms"] < w["end_ms"] <= line["end_ms"], (line["text"], w)
                assert not nxt or w["start_ms"] < nxt["start_ms"], (w, nxt)
            assert line["words"][0]["start_ms"] - line["start_ms"] <= 250, "first word should start with the line"
            own = mixer.read_wav(TMP / f"sample-{engine}" / line["file"])
            others = [o for o in lines if o is not line and o["start_ms"] < line["end_ms"] and line["start_ms"] < o["end_ms"]]
            if not others:  # the line's own audio must sit in the master exactly at start_ms
                seg = at(master, line["start_ms"], line["end_ms"])[:len(own)]
                match = float(np.dot(seg, own[:len(seg)]) / (np.linalg.norm(seg) * np.linalg.norm(own[:len(seg)])))
                matches.append(round(match, 3))
                assert match > 0.98, (line["text"], match)
        audible = sum(w["peak"] > 0.02 and 0 < w["rms"] <= w["peak"] for w in words) / len(words)
        assert audible >= 0.95, f"only {audible:.0%} of word windows contain speech"
        assert len({w["rms"] for w in words}) > len(words) // 2, "rms should vary from word to word"
        report.append(f"{engine}: {t['duration_ms'] / 1000:.1f} s, {t['loudness_lufs']} LUFS, peak {t['true_peak_db']} dBTP, "
                      f"{len(words)} words ({sum(w['timing'] == 'engine' for w in words)} engine-timed), "
                      f"line-vs-master match {min(matches)}-{max(matches)}")
    return "; ".join(report)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            print("ok ", name, fn() or "")
