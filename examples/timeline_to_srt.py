"""Turn a timeline.json into .srt captions, one caption per spoken line.

Usage:  python examples/timeline_to_srt.py examples/goose_airport.timeline.json > captions.srt
"""
import json
import sys


def stamp(ms):
    hours, rest = divmod(ms, 3_600_000)
    minutes, rest = divmod(rest, 60_000)
    seconds, millis = divmod(rest, 1000)
    return f"{hours:02}:{minutes:02}:{seconds:02},{millis:03}"


with open(sys.argv[1], encoding="utf-8") as f:
    timeline = json.load(f)
for number, line in enumerate(timeline["lines"], 1):
    print(f"{number}\n{stamp(line['start_ms'])} --> {stamp(line['end_ms'])}\n{line['character']}: {line['text']}\n")
