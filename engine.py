"""Neon Studio Native FFmpeg / FFprobe Engine — Upgrade 1:
Per-clip 9:16 Smart Reframe & Zoom, True J/L-Cut Audio Overlap, Dedicated SFX Track,
Sidechain BGM Ducking, -14 LUFS Loudness, and Styled ASS Captions.
"""
import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional

from pro_upgrades import VOICE_CLEANUP_FILTER, resolve_drawtext_fontfile

BASE_DIR = Path(__file__).resolve().parent
MEDIA_DIR = BASE_DIR / "media"
OUTPUTS_DIR = BASE_DIR / "outputs"
MEDIA_DIR.mkdir(exist_ok=True)
OUTPUTS_DIR.mkdir(exist_ok=True)


def check_ffmpeg() -> Dict[str, bool]:
    return {
        "ffmpeg": shutil.which("ffmpeg") is not None,
        "ffprobe": shutil.which("ffprobe") is not None,
    }


def resolve_media_path(filename: str) -> Path:
    p = Path(filename)
    if p.is_file():
        return p.resolve()
    cand = (MEDIA_DIR / p.name).resolve()
    if cand.is_file():
        return cand
    cand_out = (OUTPUTS_DIR / p.name).resolve()
    if cand_out.is_file():
        return cand_out
    raise FileNotFoundError(f"Media file not found: {filename} (place files in ./media/)")


def probe_media(filepath: Path) -> Dict[str, Any]:
    cmd = [
        "ffprobe", "-v", "error", "-print_format", "json",
        "-show_format", "-show_streams", str(filepath),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=True)
    data = json.loads(res.stdout)
    fmt = data.get("format", {})
    streams = data.get("streams", [])
    v_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    a_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)
    fps = 30.0
    if v_stream and v_stream.get("r_frame_rate"):
        num, _, den = v_stream["r_frame_rate"].partition("/")
        if den and float(den) > 0:
            fps = round(float(num) / float(den), 3)
    return {
        "filename": filepath.name,
        "duration_sec": round(float(fmt.get("duration", 0.0)), 3),
        "size_bytes": int(fmt.get("size", 0)),
        "has_video": v_stream is not None,
        "has_audio": a_stream is not None,
        "width": int(v_stream.get("width", 0)) if v_stream else 0,
        "height": int(v_stream.get("height", 0)) if v_stream else 0,
        "fps": fps,
    }


def detect_silences(filepath: Path, noise_db: float = -32.0, min_dur: float = 0.35) -> Dict[str, Any]:
    cmd = [
        "ffmpeg", "-hide_banner", "-i", str(filepath),
        "-af", f"silencedetect=noise={noise_db}dB:d={min_dur}",
        "-f", "null", "-",
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    silences: List[Dict[str, float]] = []
    cur_start: Optional[float] = None
    for line in res.stderr.splitlines():
        m_start = re.search(r"silence_start:\s*([0-9.]+)", line)
        if m_start:
            cur_start = float(m_start.group(1))
        m_end = re.search(r"silence_end:\s*([0-9.]+)", line)
        if m_end and cur_start is not None:
            silences.append({"start": round(cur_start, 3), "end": round(float(m_end.group(1)), 3)})
            cur_start = None
    info = probe_media(filepath)
    dur = info["duration_sec"]
    speech: List[Dict[str, float]] = []
    cursor = 0.0
    for s in silences:
        if s["start"] > cursor + 0.15:
            speech.append({"start": round(cursor, 3), "end": round(s["start"], 3)})
        cursor = max(cursor, s["end"])
    if dur > cursor + 0.15:
        speech.append({"start": round(cursor, 3), "end": round(dur, 3)})
    return {"duration_sec": dur, "silences": silences, "active_segments": speech}


def generate_contact_sheet(filepath: Path, out_name: str, cols: int = 4, rows: int = 2) -> Path:
    info = probe_media(filepath)
    dur = max(0.5, info["duration_sec"])
    total_frames = max(1, cols * rows)
    fps_sample = total_frames / dur
    out_path = OUTPUTS_DIR / out_name
    vf = f"fps={fps_sample:.4f},scale=360:-2,tile={cols}x{rows}:padding=4:margin=4:color=black"
    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(filepath), "-vf", vf, "-frames:v", "1", str(out_path)]
    subprocess.run(cmd, check=True)
    return out_path


def _ass_time(sec: float) -> str:
    s = max(0.0, float(sec))
    h = int(s // 3600)
    m = int((s % 3600) // 60)
    rem = s % 60
    return f"{h}:{m:02d}:{rem:05.2f}"


def write_ass_subtitles(captions: List[Dict[str, Any]], width: int, height: int, ass_path: Path) -> Path:
    font_size = max(36, int(width * 0.052))
    margin_v = int(height * 0.14)
    header = (
        "[Script Info]\n"
        "ScriptType: v4.00+\n"
        f"PlayResX: {width}\n"
        f"PlayResY: {height}\n"
        "WrapStyle: 2\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"Style: Default,DejaVu Sans,{font_size},&H00FFFFFF,&H0000FFFF,&H00000000,&H80000000,1,0,0,0,100,100,0,0,1,3,1,2,40,40,{margin_v},1\n\n"
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )
    lines = [header]
    for c in captions:
        txt = str(c.get("text", "")).replace("\n", "\\N").replace("{", "").replace("}", "")
        lines.append(f"Dialogue: 0,{_ass_time(c['start'])},{_ass_time(c['end'])},Default,,0,0,0,,{txt}\n")
    ass_path.write_text("".join(lines), encoding="utf-8")
    return ass_path


def render_project_video(doc: Dict[str, Any], out_filename: str, crf: int = 18) -> Dict[str, Any]:
    """Render full-res MP4 with per-clip smart reframe/zoom, J/L-cut audio overlap, SFX track, BGM ducking, and ASS captions."""
    clips = doc["video_tracks"].get("video", [])
    if not clips:
        raise ValueError("No clips on video_tracks.video to render")

    w = int(doc["resolution"]["width"])
    h = int(doc["resolution"]["height"])
    fps = int(doc.get("fps", 30))
    grade = doc.get("color_grade", {})
    br = float(grade.get("brightness", 0.0))
    ct = float(grade.get("contrast", 1.0))
    sat = float(grade.get("saturation", 1.0))
    eq_filter = f"eq=brightness={br:.2f}:contrast={ct:.2f}:saturation={sat:.2f}"

    inputs: List[str] = []
    graph: List[str] = []
    v_refs: List[str] = []
    a_mix_refs: List[str] = []

    mix = doc.get("audio_mix", {})
    voice_cleanup_default = bool(mix.get("voice_cleanup", True))

    timeline_cursor = 0.0
    input_idx = 0

    for idx, clip in enumerate(clips):
        src = resolve_media_path(clip.get("source_file") or clip["asset_id"])
        info = probe_media(src)
        src_dur = info["duration_sec"]

        v_in = max(0.0, float(clip.get("in_sec", 0.0)))
        v_out = min(src_dur, float(clip.get("out_sec", src_dur)))
        speed = max(0.5, min(2.0, float(clip.get("speed", 1.0))))
        v_dur = max(0.1, (v_out - v_in) / speed)

        # J-cut (audio starts earlier) and L-cut (audio extends past visual cut)
        j_cut = max(0.0, min(1.5, float(clip.get("j_cut_sec", 0.0))))
        l_cut = max(0.0, min(1.5, float(clip.get("l_cut_sec", 0.0))))

        # Video input
        v_idx = input_idx
        inputs.extend(["-ss", f"{v_in:.3f}", "-to", f"{v_out:.3f}", "-i", str(src)])
        input_idx += 1

        # Per-clip smart 9:16 reframe (crop_x, crop_y in 0..1) and zoom (1.0..1.5)
        crop_x = max(0.0, min(1.0, float(clip.get("crop_x", 0.5))))
        crop_y = max(0.0, min(1.0, float(clip.get("crop_y", 0.5))))
        zoom = max(1.0, min(1.5, float(clip.get("zoom", 1.0))))
        scaled_w = int(round(w * zoom))
        scaled_h = int(round(h * zoom))

        pts = f"setpts=PTS/{speed:.3f}," if speed != 1.0 else ""
        fade = ""
        if clip.get("transition") == "fade" and v_dur > 0.6:
            fade = f",fade=t=in:st=0:d=0.25,fade=t=out:st={max(0.0, v_dur - 0.25):.3f}:d=0.25"

        graph.append(
            f"[{v_idx}:v]{pts}"
            f"scale={scaled_w}:{scaled_h}:force_original_aspect_ratio=increase,"
            f"crop={w}:{h}:(iw-ow)*{crop_x:.3f}:(ih-oh)*{crop_y:.3f},"
            f"{eq_filter},fps={fps},setsar=1{fade}[v{idx}]"
        )
        v_refs.append(f"[v{idx}]")

        # Audio stream positioned on exact timeline clock (supports J-cut lead and L-cut tail)
        if info["has_audio"]:
            a_in = max(0.0, v_in - j_cut * speed)
            a_out = min(src_dur, v_out + l_cut * speed)
            actual_j_lead = (v_in - a_in) / speed
            a_timeline_start = max(0.0, timeline_cursor - actual_j_lead)
            delay_ms = int(round(a_timeline_start * 1000))

            a_idx = input_idx
            inputs.extend(["-ss", f"{a_in:.3f}", "-to", f"{a_out:.3f}", "-i", str(src)])
            input_idx += 1

            atempo = f"atempo={speed:.3f}," if speed != 1.0 else ""
            afade = "afade=t=in:st=0:d=0.03,"
            cleanup = f"{VOICE_CLEANUP_FILTER}," if clip.get("voice_cleanup", voice_cleanup_default) else ""
            graph.append(
                f"[{a_idx}:a]{atempo}{afade}{cleanup}aformat=sample_rates=44100:channel_layouts=stereo,"
                f"adelay={delay_ms}|{delay_ms}[adlg{idx}]"
            )
            a_mix_refs.append(f"[adlg{idx}]")

        timeline_cursor += v_dur

    total_timeline_sec = max(0.1, timeline_cursor)

    # Concat video stream
    graph.append(f"{''.join(v_refs)}concat=n={len(clips)}:v=1:a=0[vcat]")

    # Mix all J/L-cut dialogue tracks together on the master timeline clock
    if a_mix_refs:
        if len(a_mix_refs) == 1:
            graph.append(f"{a_mix_refs[0]}apad=whole_dur={total_timeline_sec:.3f},atrim=0:{total_timeline_sec:.3f}[adialogue]")
        else:
            graph.append(
                f"{''.join(a_mix_refs)}amix=inputs={len(a_mix_refs)}:duration=longest:dropout_transition=0:normalize=0,"
                f"apad=whole_dur={total_timeline_sec:.3f},atrim=0:{total_timeline_sec:.3f}[adialogue]"
            )
    else:
        graph.append(f"anullsrc=channel_layout=stereo:sample_rate=44100,atrim=0:{total_timeline_sec:.3f}[adialogue]")

    # Mix optional BGM with sidechain ducking under dialogue
    bgm_file = mix.get("bgm_file") or ""
    a_bus = "[adialogue]"
    if bgm_file:
        bgm_path = resolve_media_path(bgm_file)
        bgm_idx = input_idx
        inputs.extend(["-stream_loop", "-1", "-i", str(bgm_path)])
        input_idx += 1
        bgm_vol = float(mix.get("bgm_volume", 0.18))
        graph.append(f"[{bgm_idx}:a]volume={bgm_vol:.2f},aformat=sample_rates=44100:channel_layouts=stereo,atrim=0:{total_timeline_sec:.3f}[bgm]")
        if mix.get("duck_under_speech", True):
            graph.append("[adialogue]asplit=2[sp1][sp2]")
            graph.append("[bgm][sp1]sidechaincompress=threshold=0.03:ratio=6:attack=20:release=250[bgm_duck]")
            graph.append("[sp2][bgm_duck]amix=inputs=2:duration=first:normalize=0[abgm_mix]")
        else:
            graph.append("[adialogue][bgm]amix=inputs=2:duration=first:normalize=0[abgm_mix]")
        a_bus = "[abgm_mix]"

    # Dedicated SFX Track (placed at exact millisecond timestamps)
    sfx_list = doc["video_tracks"].get("sfx", [])
    sfx_refs: List[str] = []
    for s_idx, sfx in enumerate(sfx_list):
        sfx_path = resolve_media_path(sfx["source_file"])
        f_idx = input_idx
        inputs.extend(["-i", str(sfx_path)])
        input_idx += 1
        delay_ms = max(0, int(round(float(sfx.get("at_sec", 0.0)) * 1000)))
        vol = max(0.0, min(2.0, float(sfx.get("volume", 0.7))))
        graph.append(
            f"[{f_idx}:a]volume={vol:.2f},aformat=sample_rates=44100:channel_layouts=stereo,"
            f"adelay={delay_ms}|{delay_ms}[sfx{s_idx}]"
        )
        sfx_refs.append(f"[sfx{s_idx}]")

    target_lufs = float(mix.get("target_lufs", -14.0))
    if sfx_refs:
        all_audio = [a_bus] + sfx_refs
        graph.append(
            f"{''.join(all_audio)}amix=inputs={len(all_audio)}:duration=first:normalize=0,"
            f"loudnorm=I={target_lufs}:TP=-1.5:LRA=11[aout]"
        )
    else:
        graph.append(f"{a_bus}loudnorm=I={target_lufs}:TP=-1.5:LRA=11[aout]")

    # Optional ASS captions
    captions = doc["video_tracks"].get("captions", [])
    v_final = "[vcat]"
    if captions:
        ass_file = OUTPUTS_DIR / f"{doc['project_id']}_subs.ass"
        write_ass_subtitles(captions, w, h, ass_file)
        graph.append(f"[vcat]subtitles=filename='{ass_file.name}'[vsub]")
        v_final = "[vsub]"

    out_path = OUTPUTS_DIR / out_filename
    cmd = (
        ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error"]
        + inputs
        + [
            "-filter_complex", "; ".join(graph),
            "-map", v_final, "-map", "[aout]",
            "-c:v", "libx264", "-preset", "medium", "-crf", str(crf),
            "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k",
            "-movflags", "+faststart", str(out_path),
        ]
    )
    subprocess.run(cmd, cwd=str(OUTPUTS_DIR), check=True)
    verified = probe_media(out_path)
    sheet = generate_contact_sheet(out_path, f"{Path(out_filename).stem}_verify.jpg", cols=4, rows=2)
    return {
        "output_file": out_path.name,
        "verify_contact_sheet": sheet.name,
        "verified_probe": verified,
        "timeline_duration_sec": round(total_timeline_sec, 3),
    }


def render_cover_image(doc: Dict[str, Any], out_filename: str, aspect: str = "4:5") -> Dict[str, Any]:
    dims = {"9:16": (1080, 1920), "4:5": (1080, 1350), "16:9": (1920, 1080), "1:1": (1080, 1080)}
    w, h = dims.get(aspect, (1080, 1350))
    layers = doc.get("canvas_layers", [])
    frame_layer = next((l for l in layers if l.get("type") == "video_frame"), None)
    if not frame_layer:
        raise ValueError("Add a video_frame layer first with grab_frame_to_canvas")

    src = resolve_media_path(frame_layer["source_file"])
    ts = float(frame_layer.get("timestamp_sec", 0.0))
    vf_parts = [f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}"]

    font_opt = resolve_drawtext_fontfile()
    for l in layers:
        if l.get("type") == "text" and l.get("text"):
            safe_txt = str(l["text"]).replace("'", "").replace(":", "\\:")
            size = int(l.get("font_size", int(w * 0.075)))
            y_pos = str(l.get("y", "(h-text_h)/2"))
            color = str(l.get("color", "white"))
            vf_parts.append(
                f"drawtext={font_opt}text='{safe_txt}':fontcolor={color}:fontsize={size}:x=(w-text_w)/2:y={y_pos}:borderw=4:bordercolor=black@0.85:box=1:boxcolor=black@0.45:boxborderw=14"
            )

    out_path = OUTPUTS_DIR / out_filename
    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-ss", f"{ts:.3f}", "-i", str(src),
        "-vf", ",".join(vf_parts),
        "-frames:v", "1", str(out_path),
    ]
    subprocess.run(cmd, check=True)
    return {"cover_file": out_path.name, "width": w, "height": h, "aspect": aspect}
