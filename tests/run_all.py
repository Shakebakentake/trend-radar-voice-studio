"""Run every test and print a summary.  python tests/run_all.py
Takes a few minutes: the live tests synthesize real speech. Tests that can't run here (no internet, no
Kokoro model files) report "skipped" and why."""
import importlib
import sys
import time
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
passed, skipped, failed = 0, [], []
for module in ("test_radar", "test_voices", "test_mixer", "test_e2e"):
    for name, fn in vars(importlib.import_module(module)).items():
        if not name.startswith("test_") or not callable(fn):
            continue
        began = time.time()
        try:
            note = fn() or ""
        except Exception:
            failed.append(f"{module}.{name}")
            print(f"FAIL {module}.{name}\n{traceback.format_exc()}")
            continue
        passed += 1
        if "skipped" in note:
            skipped.append(f"{module}.{name}: {note}")
        print(f"ok   {module}.{name} ({time.time() - began:.0f}s) {note}")
print(f"\n{passed} passed, {len(failed)} failed" + (f", {len(skipped)} with skipped parts:" if skipped else ""))
for s in skipped:
    print("  -", s)
sys.exit(1 if failed else 0)
