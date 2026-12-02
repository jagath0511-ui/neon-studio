"""Unified ProjectDocument schema for Neon Studio (AI-First Video, Image & Clipper).
100% Python standard library.
"""
from datetime import datetime, timezone
from typing import Any, Dict
import uuid

ASPECT_DIMENSIONS = {
    "9:16": (1080, 1920),
    "16:9": (1920, 1080),
    "4:5": (1080, 1350),
    "1:1": (1080, 1080),
}


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:10]}"


def create_empty_document(project_id: str, name: str, aspect_ratio: str = "9:16") -> Dict[str, Any]:
    ar = aspect_ratio if aspect_ratio in ASPECT_DIMENSIONS else "9:16"
    w, h = ASPECT_DIMENSIONS[ar]
    return {
        "schema_version": "2.1",
        "project_id": project_id,
        "name": name.strip() or "Untitled Project",
        "aspect_ratio": ar,
        "resolution": {"width": w, "height": h},
        "fps": 30,
        "color_grade": {"brightness": 0.0, "contrast": 1.0, "saturation": 1.0},
        "audio_mix": {"bgm_file": "", "bgm_volume": 0.18, "duck_under_speech": True, "voice_cleanup": True, "target_lufs": -14.0},
        "created_at": now_iso(),
        "updated_at": now_iso(),
        "assets": [],
        "video_tracks": {"video": [], "sfx": [], "captions": []},
        "canvas_layers": [],
        "clip_candidates": [],
        "renders": [],
    }
