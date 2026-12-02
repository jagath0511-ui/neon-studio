"""Drop-in Module 2: Pure-Python SRT/VTT Transcript Parser & Dialogue Hook Auto-Clipper.
Zero external packages — parses .srt / .vtt subtitles into timed captions and
groups high-density dialogue into 15-55s short-form highlight candidates for Gemini to rank.
"""
import re
from pathlib import Path
from typing import Any, Dict, List

TS_RE = re.compile(
    r"(?:(\d{1,2}):)?(\d{2}):(\d{2})[,.](\d{3})\s*-->\s*(?:(\d{1,2}):)?(\d{2}):(\d{2})[,.](\d{3})"
)


def _to_sec(h: str, m: str, s: str, ms: str) -> float:
    return int(h or 0) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000.0


def parse_subtitle_file(path: Path) -> List[Dict[str, Any]]:
    """Parse an .srt or .vtt file into normalized caption cues [{start, end, text}]."""
    raw = path.read_text(encoding="utf-8-sig")
    blocks = re.split(r"\r?\n\r?\n+", raw.strip())
    cues: List[Dict[str, Any]] = []
    for block in blocks:
        lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
        if not lines:
            continue
        ts_idx = next((i for i, ln in enumerate(lines) if TS_RE.search(ln)), None)
        if ts_idx is None:
            continue
        m = TS_RE.search(lines[ts_idx])
        if not m:
            continue
        start = round(_to_sec(m.group(1), m.group(2), m.group(3), m.group(4)), 3)
        end = round(_to_sec(m.group(5), m.group(6), m.group(7), m.group(8)), 3)
        text = " ".join(lines[ts_idx + 1 :])
        text = re.sub(r"<[^>]+>", "", text).strip()
        if text and end > start:
            cues.append({"start": start, "end": end, "text": text})
    return cues


def build_dialogue_clip_candidates(
    cues: List[Dict[str, Any]],
    source_file: str,
    min_sec: float = 15.0,
    max_sec: float = 45.0,
    max_pause_sec: float = 2.0,
) -> List[Dict[str, Any]]:
    """Group consecutive dialogue cues into coherent short-form clip candidates with word-rate density scores."""
    if not cues:
        return []
    candidates: List[Dict[str, Any]] = []
    cur_cues: List[Dict[str, Any]] = []

    def _flush() -> None:
        if not cur_cues:
            return
        start = cur_cues[0]["start"]
        end = cur_cues[-1]["end"]
        dur = round(end - start, 2)
        if dur < min_sec:
            return
        full_text = " ".join(c["text"] for c in cur_cues)
        word_count = len(full_text.split())
        words_per_sec = round(word_count / max(0.1, dur), 2)
        # Heuristic hook score: rewards punchy speech density & question/exclamation hooks
        hook_bonus = 0.15 if any(ch in full_text[:120] for ch in ("?", "!")) else 0.0
        score = round(min(1.0, (words_per_sec / 3.5) * 0.85 + hook_bonus), 2)
        candidates.append(
            {
                "source_file": source_file,
                "start": start,
                "end": end,
                "duration": dur,
                "word_count": word_count,
                "words_per_sec": words_per_sec,
                "score": score,
                "preview_text": full_text[:220],
                "captions": [
                    {
                        "start": round(c["start"] - start, 3),
                        "end": round(c["end"] - start, 3),
                        "text": c["text"],
                    }
                    for c in cur_cues
                ],
            }
        )

    for cue in cues:
        if not cur_cues:
            cur_cues.append(cue)
            continue
        gap = cue["start"] - cur_cues[-1]["end"]
        span = cue["end"] - cur_cues[0]["start"]
        if gap > max_pause_sec or span > max_sec:
            _flush()
            cur_cues = [cue]
        else:
            cur_cues.append(cue)
    _flush()

    candidates.sort(key=lambda x: x["score"], reverse=True)
    return candidates
