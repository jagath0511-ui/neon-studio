"""Drop-in Module 1: Multi-Layer Real-Photo Image & Cover Compositor.
Pure Python standard library + native FFmpeg CLI (zero Pillow/ImageMagick required).

Supports stacking:
  - Base layer: video frame at timestamp OR local real photo (`type`: "video_frame" | "image")
  - Overlay layers: additional real photos / PNG cutouts / logos (`type`: "overlay", x, y, w, h, opacity)
  - Global look: brightness, contrast, saturation, optional vignette
  - Text layers: centered or positioned cover titles with box/outline (`type`: "text")
"""
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Tuple

from pro_upgrades import resolve_drawtext_fontfile

ASPECT_DIMS: Dict[str, Tuple[int, int]] = {
    "9:16": (1080, 1920),
    "4:5": (1080, 1350),
    "16:9": (1920, 1080),
    "1:1": (1080, 1080),
}


def render_multilayer_image(
    layers: List[Dict[str, Any]],
    media_dir: Path,
    out_path: Path,
    aspect: str = "4:5",
    vignette: bool = False,
) -> Dict[str, Any]:
    """Composite multiple real-photo, logo, and text layers into a single PNG via native FFmpeg."""
    w, h = ASPECT_DIMS.get(aspect, (1080, 1350))
    base = next((l for l in layers if l.get("type") in ("video_frame", "image")), None)
    if not base:
        raise ValueError("Provide a base layer with type='video_frame' or type='image'")

    def _resolve(name: str) -> Path:
        p = Path(name)
        if p.is_file():
            return p.resolve()
        cand = (media_dir / p.name).resolve()
        if cand.is_file():
            return cand
        raise FileNotFoundError(f"Image/video layer file not found: {name}")

    inputs: List[str] = []
    graph: List[str] = []
    idx = 0

    # 1. Base input
    base_src = _resolve(base["source_file"])
    if base["type"] == "video_frame":
        inputs.extend(["-ss", f"{float(base.get('timestamp_sec', 0.0)):.3f}", "-i", str(base_src)])
    else:
        inputs.extend(["-i", str(base_src)])

    cx = max(0.0, min(1.0, float(base.get("crop_x", 0.5))))
    cy = max(0.0, min(1.0, float(base.get("crop_y", 0.5))))
    br = float(base.get("brightness", 0.0))
    ct = float(base.get("contrast", 1.0))
    sat = float(base.get("saturation", 1.0))
    vig = ",vignette=PI/5" if vignette else ""

    graph.append(
        f"[{idx}:v]scale={w}:{h}:force_original_aspect_ratio=increase,"
        f"crop={w}:{h}:(iw-ow)*{cx:.3f}:(ih-oh)*{cy:.3f},"
        f"eq=brightness={br:.2f}:contrast={ct:.2f}:saturation={sat:.2f}{vig},format=rgba[base0]"
    )
    current = "[base0]"
    idx += 1

    # 2. Stacked real-photo / PNG logo overlay layers
    ov_count = 0
    for layer in layers:
        if layer.get("type") != "overlay":
            continue
        ov_src = _resolve(layer["source_file"])
        inputs.extend(["-i", str(ov_src)])
        ow = int(layer.get("w", int(w * 0.35)))
        oh = int(layer.get("h", -1))
        ox = str(layer.get("x", "(W-w)/2"))
        oy = str(layer.get("y", "(H-h)/2"))
        alpha = max(0.0, min(1.0, float(layer.get("opacity", 1.0))))

        graph.append(f"[{idx}:v]scale={ow}:{oh},format=rgba,colorchannelmixer=aa={alpha:.2f}[ov{ov_count}]")
        next_tag = f"[comp{ov_count}]"
        graph.append(f"{current}[ov{ov_count}]overlay=x={ox}:y={oy}:format=auto{next_tag}")
        current = next_tag
        ov_count += 1
        idx += 1

    # 3. Text layers (safe-zone titles & badges)
    text_layers = [l for l in layers if l.get("type") == "text" and l.get("text")]
    if text_layers:
        font_opt = resolve_drawtext_fontfile()
        draw_ops = []
        for t in text_layers:
            safe_txt = str(t["text"]).replace("'", "").replace(":", "\\:")
            size = int(t.get("font_size", int(w * 0.072)))
            x_expr = str(t.get("x", "(w-text_w)/2"))
            y_expr = str(t.get("y", "(h-text_h)/2"))
            color = str(t.get("color", "white"))
            box_color = str(t.get("box_color", "black@0.48"))
            draw_ops.append(
                f"drawtext={font_opt}text='{safe_txt}':fontcolor={color}:fontsize={size}:"
                f"x={x_expr}:y={y_expr}:borderw=3:bordercolor=black@0.85:"
                f"box=1:boxcolor={box_color}:boxborderw=14"
            )
        graph.append(f"{current}{','.join(draw_ops)}[vfinal]")
        current = "[vfinal]"

    out_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = (
        ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error"]
        + inputs
        + ["-filter_complex", "; ".join(graph), "-map", current, "-frames:v", "1", str(out_path)]
    )
    subprocess.run(cmd, check=True)
    return {"output_file": out_path.name, "width": w, "height": h, "aspect": aspect, "overlay_count": ov_count}
