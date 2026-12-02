"""Drop-in Module 3: MCP Bearer-Token Auth Guard & Raw Binary Browser Upload Handler.
100% Python standard library — plug directly into server.py for safe HTTPS tunneling
to Gemini Connected Apps and drag-and-drop uploads straight into ./media/.
"""
import hmac
import os
import re
from pathlib import Path
from typing import Dict, Mapping, Tuple
from urllib.parse import parse_qs, urlparse

SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9._-]+")
ALLOWED_EXTS = {".mp4", ".mov", ".webm", ".mkv", ".mp3", ".wav", ".m4a", ".png", ".jpg", ".jpeg", ".webp", ".srt", ".vtt"}


def verify_mcp_bearer_token(headers: Mapping[str, str], env_var: str = "NEON_MCP_TOKEN") -> Tuple[bool, str]:
    """Check Authorization: Bearer <token> when NEON_MCP_TOKEN is configured.
    If NEON_MCP_TOKEN is unset (local dev), access is allowed automatically.
    """
    expected = os.environ.get(env_var, "").strip()
    if not expected:
        return True, "open_local_mode"
    auth = headers.get("Authorization", "").strip()
    if not auth.startswith("Bearer "):
        return False, "Missing Authorization: Bearer <token> header"
    provided = auth[7:].strip()
    if not hmac.compare_digest(provided, expected):
        return False, "Invalid Bearer token"
    return True, "authorized"


def save_streamed_media_upload(
    request_path: str,
    rfile,
    content_length: int,
    media_dir: Path,
    max_bytes: int = 500 * 1024 * 1024,
) -> Dict[str, object]:
    """Stream a raw binary upload from POST /api/upload?filename=clip.mp4 directly into ./media/.
    Zero multipart-parser dependencies; streams in 64 KB chunks so RAM stays flat.
    """
    if content_length <= 0:
        raise ValueError("Empty upload body")
    if content_length > max_bytes:
        raise ValueError(f"File exceeds limit ({max_bytes // (1024 * 1024)} MB)")

    qs = parse_qs(urlparse(request_path).query)
    raw_name = (qs.get("filename") or ["upload.mp4"])[0]
    clean_name = SAFE_NAME_RE.sub("_", Path(raw_name).name).strip("._") or "upload.mp4"
    ext = Path(clean_name).suffix.lower()
    if ext not in ALLOWED_EXTS:
        raise ValueError(f"Unsupported extension: {ext}")

    media_dir.mkdir(parents=True, exist_ok=True)
    dest = (media_dir / clean_name).resolve()
    if media_dir.resolve() not in dest.parents:
        raise ValueError("Invalid destination path")

    written = 0
    with dest.open("wb") as out:
        remaining = content_length
        while remaining > 0:
            chunk = rfile.read(min(65536, remaining))
            if not chunk:
                break
            out.write(chunk)
            written += len(chunk)
            remaining -= len(chunk)

    return {"uploaded": True, "filename": dest.name, "bytes": written}
