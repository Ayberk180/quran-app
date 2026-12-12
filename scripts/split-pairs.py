"""
split-pairs.py
==============
Some lesson pages pair two tiles: the separated letters (e.g. ك ت ب) and the
joined word (كَتَبَ). For some pairs the reciter recorded one combined clip:
the letters one by one, a pause, then the word. This script cuts that clip in
two so each tile plays only its own part:

    first tile  -> letters (everything before the last sound burst)
    second tile -> word    (the last sound burst)

Pairs are listed in scripts/audio-splits.json as [source clip, first tile,
second tile]. The reciter recorded one combined clip per pair in sequence, so
the source is usually not the first tile's own clip. Output goes to public/audio/phrases/<lesson>/split/<phrase>.mp3;
the originals are never modified. build-manifest.py prefers split/ files when
they exist.

A clip that doesn't have the expected number of sound bursts is reported and
skipped (not guessed at), so the tile keeps its original audio.

Usage:
    python scripts/split-pairs.py          # then: python scripts/build-manifest.py

Needs ffmpeg on PATH. No Python packages beyond the standard library.
"""

from __future__ import annotations

import array
import json
import math
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
AUDIO_ROOT = REPO_ROOT / "public" / "audio" / "phrases"
SPLITS_PATH = REPO_ROOT / "scripts" / "audio-splits.json"

SAMPLE_RATE = 8000      # analysis only; output is cut from the original file
WINDOW_S = 0.02         # loudness window
THRESHOLD_DB = -40.0    # louder than this = sound
MERGE_GAP_S = 0.2       # quieter dips shorter than this stay inside one burst
MIN_BURST_S = 0.08      # ignore clicks shorter than this
PAD_AFTER_S = 0.25      # silence kept after the letters
PAD_BEFORE_S = 0.15     # silence kept before the word


def loudness_db(path: Path) -> list[float]:
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(path), "-ac", "1", "-ar", str(SAMPLE_RATE),
         "-f", "s16le", "-"],
        capture_output=True, check=True,
    ).stdout
    samples = array.array("h")
    samples.frombytes(raw)
    n = int(WINDOW_S * SAMPLE_RATE)
    out = []
    for i in range(0, len(samples) - n, n):
        power = sum(x * x for x in samples[i:i + n]) / n / 32768 ** 2
        out.append(10 * math.log10(power + 1e-12))
    return out


def find_bursts(db: list[float]) -> list[tuple[float, float]]:
    """Return (start_s, end_s) of each stretch of sound."""
    segs: list[list[int]] = []
    i = 0
    while i < len(db):
        if db[i] > THRESHOLD_DB:
            j = i
            while j < len(db) and db[j] > THRESHOLD_DB:
                j += 1
            if segs and (i - segs[-1][1]) * WINDOW_S < MERGE_GAP_S:
                segs[-1][1] = j
            else:
                segs.append([i, j])
            i = j
        else:
            i += 1
    return [(a * WINDOW_S, b * WINDOW_S) for a, b in segs if (b - a) * WINDOW_S >= MIN_BURST_S]


def cut(src: Path, dest: Path, start: float, end: float | None) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    cmd = ["ffmpeg", "-v", "error", "-y", "-i", str(src), "-ss", f"{start:.3f}"]
    if end is not None:
        cmd += ["-to", f"{end:.3f}"]
    cmd += ["-ac", "1", "-b:a", "64k", str(dest)]
    subprocess.run(cmd, check=True)


def main() -> int:
    config = json.loads(SPLITS_PATH.read_text(encoding="utf-8"))
    expected = config.get("_expected_bursts", 4)
    ok = skipped = 0

    for lesson_id, pairs in config.items():
        if lesson_id.startswith("_"):
            continue
        lesson_dir = AUDIO_ROOT / lesson_id
        for stale in (lesson_dir / "split").glob("*.mp3"):
            stale.unlink()
        for source_id, first_id, second_id in pairs:
            src = lesson_dir / f"{source_id}.mp3"
            if not src.exists():
                print(f"WARN: {lesson_id}/{source_id}: no source clip; skipped", file=sys.stderr)
                skipped += 1
                continue
            bursts = find_bursts(loudness_db(src))
            if len(bursts) != expected:
                print(
                    f"WARN: {lesson_id}/{source_id}: found {len(bursts)} sound bursts, "
                    f"expected {expected}; skipped (tiles keep their original audio)",
                    file=sys.stderr,
                )
                skipped += 1
                continue
            letters_end = bursts[-2][1]
            word_start = bursts[-1][0]
            cut(src, lesson_dir / "split" / f"{first_id}.mp3", 0.0,
                min(letters_end + PAD_AFTER_S, word_start))
            cut(src, lesson_dir / "split" / f"{second_id}.mp3",
                max(word_start - PAD_BEFORE_S, letters_end), None)
            print(f"  {lesson_id}: {source_id} -> {first_id} letters 0–{letters_end:.2f}s, "
                  f"{second_id} word {word_start:.2f}s–end")
            ok += 1

    print(f"split {ok} pair(s), skipped {skipped}", file=sys.stderr)
    return 1 if skipped else 0


if __name__ == "__main__":
    sys.exit(main())
