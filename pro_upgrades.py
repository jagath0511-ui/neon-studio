"""Neon Studio — Minimal Drop-In Pro Upgrades (Zero External Dependencies).
All 5 high-impact editor upgrades in one lightweight, stdlib-only module:
  1. image_to_mcp_content()  — Returns contact-sheet JPEGs as MCP ImageContent (base64)
  2. VOICE_CLEANUP_FILTER    — 1-line broadcast voice cleanup chain for FFmpeg
  3. motion_and_xfade()      — Smooth push-in zoom & native FFmpeg xfade transitions
  4. detect_beats() & split_cue_to_words() — Raw PCM beat detector & word-level timing
  5. load_series_style()     — Plain JSON series style preset loader
"""
import base64
import json
import math
import struct
import subprocess
from pathlib import Path
from typing import Any, Dict, List


# 1. Give Gemini Eyes: attach any JPEG/PNG contact sheet directly to MCP tools/call content
def image_to_mcp_content(image_path: Path, mime_type: str = "image/jpeg") -> Dict[str, str]:
    raw = Path(image_path).read_bytes()
    return {
        "type": "image",
        "data": base64.b64encode(raw).decode("ascii"),
        "mimeType": mime_type,
    }


# 2. Studio-Clean Dialogue Audio Chain (prepend to speech clips before BGM ducking)
VOICE_CLEANUP_FILTER = "highpass=f=80,afftdn=nf=-25,acompressor=threshold=-18dB:ratio=3:attack=10:release=120"


# 3. Smooth Keyframed Push-In Zoom & Native xfade Transition Helpers
def push_in_filter(width: int, height: int, fps: int = 30, max_zoom: float = 1.12) -> str:
    """Subtle slow push-in (1.0x -> max_zoom) without building a keyframe engine."""
    step = round((max_zoom - 1.0) / (fps * 4), 5)
    return (
        f"zoompan=z='min(zoom+{step},{max_zoom})':d=1:fps={fps}:s={width}x{height}:"
        f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
    )


def xfade_filter(left_tag: str, right_tag: str, out_tag: str, offset_sec: float, transition: str = "dissolve", duration: float = 0.25) -> str:
    """Build a native FFmpeg xfade filter between two video streams."""
    allowed = {"dissolve", "fadewhite", "fadeblack", "wipeleft", "wiperight", "slideleft", "smoothleft"}
    tr = transition if transition in allowed else "dissolve"
    return f"{left_tag}{right_tag}xfade=transition={tr}:duration={duration:.2f}:offset={max(0.0, offset_sec):.3f}{out_tag}"


# 4A. Zero-Dependency BGM Beat / Onset Detector (FFmpeg raw PCM -> 50ms RMS energy spikes)
def detect_beats(audio_path: Path, threshold_ratio: float = 1.6, min_gap_sec: float = 0.30) -> List[float]:
    """Return beat/drop timestamps in seconds using 50ms RMS loudness spikes."""
    sr = 8000
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(audio_path), "-ac", "1", "-ar", str(sr), "-f", "s16le", "-"]
    pcm = subprocess.run(cmd, capture_output=True, check=True).stdout
    win_samples = int(sr * 0.05)  # 50ms window
    win_bytes = win_samples * 2
    energies: List[float] = []
    for i in range(0, len(pcm) - win_bytes + 1, win_bytes):
        samples = struct.unpack(f"<{win_samples}h", pcm[i : i + win_bytes])
        energies.append(math.sqrt(sum(s * s for s in samples) / win_samples))

    beats: List[float] = []
    last_beat = -min_gap_sec
    for idx, rms in enumerate(energies):
        local = energies[max(0, idx - 10) : min(len(energies), idx + 11)]
        avg = sum(local) / max(1, len(local))
        t = round(idx * 0.05, 2)
        if avg > 50 and rms >= avg * threshold_ratio and (t - last_beat) >= min_gap_sec:
            beats.append(t)
            last_beat = t
    return beats


# 4B. Proportional Word-Level Timing Splitter (for tight karaoke captions)
def split_cue_to_words(cue: Dict[str, Any]) -> List[Dict[str, Any]]:
    words = str(cue.get("text", "")).split()
    if not words:
        return []
    start, end = float(cue["start"]), float(cue["end"])
    total_chars = sum(len(w) for w in words) or 1
    dur = max(0.1, end - start)
    cursor = start
    out: List[Dict[str, Any]] = []
    for w in words:
        w_dur = dur * (len(w) / total_chars)
        out.append({"word": w, "start": round(cursor, 3), "end": round(cursor + w_dur, 3)})
        cursor += w_dur
    return out


# 5. Plain JSON Series Style Preset Loader
DEFAULT_STYLE: Dict[str, Any] = {
    "font": "DejaVu Sans",
    "margin_v_ratio": 0.14,
    "color_grade": {"brightness": 0.02, "contrast": 1.08, "saturation": 1.10},
    "bgm_volume": 0.16,
    "target_lufs": -14.0,
}


def load_series_style(style_path: Path) -> Dict[str, Any]:
    """Load series_style.json (creates a default one if missing) so every episode matches."""
    if not style_path.is_file():
        style_path.parent.mkdir(parents=True, exist_ok=True)
        style_path.write_text(json.dumps(DEFAULT_STYLE, indent=2), encoding="utf-8")
        return dict(DEFAULT_STYLE)
    return {**DEFAULT_STYLE, **json.loads(style_path.read_text(encoding="utf-8"))}


def resolve_drawtext_fontfile() -> str:
    """Return an FFmpeg-escaped fontfile= option for drawtext across Windows and Linux."""
    candidates = (
        Path("C:/Windows/Fonts/arial.ttf"),
        Path("C:/Windows/Fonts/segoeui.ttf"),
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
        Path("/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"),
    )
    for p in candidates:
        if p.is_file():
            escaped = p.as_posix().replace(":", "\\:")
            return f"fontfile='{escaped}':"
    return ""
