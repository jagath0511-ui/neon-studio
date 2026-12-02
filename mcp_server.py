"""Neon Studio Streamable HTTP JSON-RPC 2.0 MCP Server — Built for Gemini."""
import json
from pathlib import Path
from typing import Any, Dict, List
from urllib.parse import urlparse

import engine
from database import StudioDB
from image_compositor import render_multilayer_image
from pro_upgrades import detect_beats, image_to_mcp_content, load_series_style, split_cue_to_words
from schema import new_id, now_iso
from transcript_clipper import build_dialogue_clip_candidates, parse_subtitle_file

MCP_PROTOCOL_VERSION = "2025-03-26"

TOOLS: List[Dict[str, Any]] = [
    {"name": "list_local_media", "description": "List all local video, audio, and image files available in ./media/.", "inputSchema": {"type": "object", "properties": {}}},
    {"name": "inspect_media", "description": "Probe exact duration, fps, resolution, audio silences/speech segments, and generate a contact sheet JPEG so Gemini can visually inspect the footage before cutting.", "inputSchema": {"type": "object", "properties": {"filename": {"type": "string"}, "noise_db": {"type": "number", "default": -32.0}}, "required": ["filename"]}},
    {"name": "create_project", "description": "Create a new Neon Studio project (9:16, 16:9, 4:5, or 1:1) and return its review URL.", "inputSchema": {"type": "object", "properties": {"name": {"type": "string"}, "aspect_ratio": {"type": "string", "default": "9:16"}}, "required": ["name"]}},
    {"name": "get_project_state", "description": "Read the full unified ProjectDocument JSON and revision log.", "inputSchema": {"type": "object", "properties": {"project_id": {"type": "string"}}, "required": ["project_id"]}},
    {"name": "apply_cut_list", "description": "Set exact video clips on the timeline (source_file, in_sec, out_sec, speed, transition).", "inputSchema": {"type": "object", "properties": {"project_id": {"type": "string"}, "cuts": {"type": "array", "items": {"type": "object"}}}, "required": ["project_id", "cuts"]}},
    {"name": "set_captions", "description": "Write word/line-timed subtitles (Telugu, Tenglish, English) rendered via native ASS subtitles with bottom-safe margins.", "inputSchema": {"type": "object", "properties": {"project_id": {"type": "string"}, "cues": {"type": "array", "items": {"type": "object"}}, "word_level": {"type": "boolean", "default": False}}, "required": ["project_id", "cues"]}},
    {"name": "set_color_grade", "description": "Set DaVinci-style brightness (-0.3..0.3), contrast (0.5..1.8), and saturation (0.0..2.0) applied natively in FFmpeg.", "inputSchema": {"type": "object", "properties": {"project_id": {"type": "string"}, "brightness": {"type": "number"}, "contrast": {"type": "number"}, "saturation": {"type": "number"}}, "required": ["project_id"]}},
    {"name": "set_audio_mix", "description": "Configure BGM track, volume, automatic sidechain ducking under speech, voice cleanup, and target LUFS (-14 default).", "inputSchema": {"type": "object", "properties": {"project_id": {"type": "string"}, "bgm_file": {"type": "string"}, "bgm_volume": {"type": "number"}, "duck_under_speech": {"type": "boolean"}, "voice_cleanup": {"type": "boolean"}, "target_lufs": {"type": "number"}}, "required": ["project_id"]}},
    {"name": "set_sfx_track", "description": "Place sound effects (whooshes, pops, risers) at exact timeline timestamps in seconds.", "inputSchema": {"type": "object", "properties": {"project_id": {"type": "string"}, "sfx": {"type": "array", "items": {"type": "object", "properties": {"source_file": {"type": "string"}, "at_sec": {"type": "number"}, "volume": {"type": "number"}}, "required": ["source_file", "at_sec"]}}}, "required": ["project_id", "sfx"]}},
    {"name": "auto_clip_by_speech", "description": "Automatically split a long video into active speech highlight candidates using FFmpeg silencedetect.", "inputSchema": {"type": "object", "properties": {"project_id": {"type": "string"}, "filename": {"type": "string"}, "min_sec": {"type": "number", "default": 2.0}, "max_sec": {"type": "number", "default": 45.0}}, "required": ["project_id", "filename"]}},
    {"name": "promote_clip_to_timeline", "description": "Promote a clip candidate into video_tracks and grab its opening frame into canvas_layers.", "inputSchema": {"type": "object", "properties": {"project_id": {"type": "string"}, "clip_id": {"type": "string"}}, "required": ["project_id", "clip_id"]}},
    {"name": "grab_frame_to_canvas", "description": "Set an exact video timestamp frame as the real-photo base layer for the cover/thumbnail editor.", "inputSchema": {"type": "object", "properties": {"project_id": {"type": "string"}, "source_file": {"type": "string"}, "timestamp_sec": {"type": "number"}}, "required": ["project_id", "source_file", "timestamp_sec"]}},
    {"name": "upsert_canvas_layer", "description": "Add or update a text/overlay layer on the cover/thumbnail canvas.", "inputSchema": {"type": "object", "properties": {"project_id": {"type": "string"}, "layer": {"type": "object"}}, "required": ["project_id", "layer"]}},
    {"name": "render_cover_image", "description": "Render the real-photo cover/thumbnail PNG natively via FFmpeg and return its preview URL.", "inputSchema": {"type": "object", "properties": {"project_id": {"type": "string"}, "aspect": {"type": "string", "default": "4:5"}}, "required": ["project_id"]}},
    {"name": "render_multilayer_cover", "description": "Composite stacked real-photo overlays, PNG logos, vignette, color grades, and safe-zone text into a 4:5 or 9:16 PNG via native FFmpeg.", "inputSchema": {"type": "object", "properties": {"project_id": {"type": "string"}, "aspect": {"type": "string", "default": "4:5"}, "vignette": {"type": "boolean", "default": False}, "layers": {"type": "array", "items": {"type": "object"}}}, "required": ["project_id"]}},
    {"name": "auto_clip_from_transcript", "description": "Parse an .srt or .vtt subtitle file in ./media/ and group high-density dialogue into scored highlight candidates.", "inputSchema": {"type": "object", "properties": {"project_id": {"type": "string"}, "subtitle_file": {"type": "string"}, "source_file": {"type": "string"}, "min_sec": {"type": "number", "default": 15.0}, "max_sec": {"type": "number", "default": 45.0}}, "required": ["project_id", "subtitle_file", "source_file"]}},
    {"name": "detect_bgm_beats", "description": "Detect beat/drop timestamps in seconds from an audio or video file in ./media/ using 50ms RMS spikes.", "inputSchema": {"type": "object", "properties": {"filename": {"type": "string"}, "threshold_ratio": {"type": "number", "default": 1.6}, "min_gap_sec": {"type": "number", "default": 0.30}}, "required": ["filename"]}},
    {"name": "apply_series_style", "description": "Load series_style.json (creating defaults if missing) and apply color grade, BGM volume, and target LUFS to a project.", "inputSchema": {"type": "object", "properties": {"project_id": {"type": "string"}, "style_file": {"type": "string", "default": "series_style.json"}}, "required": ["project_id"]}},
    {"name": "render_final_video", "description": "Render the final CRF 18 H.264 MP4 with loudness normalization and ASS captions via native FFmpeg, plus a verification contact sheet.", "inputSchema": {"type": "object", "properties": {"project_id": {"type": "string"}, "crf": {"type": "integer", "default": 18}}, "required": ["project_id"]}},
    {"name": "undo_project_revision", "description": "Roll back the project to its previous revision snapshot.", "inputSchema": {"type": "object", "properties": {"project_id": {"type": "string"}}, "required": ["project_id"]}},
]


def _need(db: StudioDB, pid: str) -> Dict[str, Any]:
    doc = db.get_project(pid)
    if not doc:
        raise ValueError(f"Project not found: {pid}")
    return doc


def execute_tool(db: StudioDB, name: str, args: Dict[str, Any], base_url: str) -> Dict[str, Any]:
    base = base_url.rstrip("/")

    if name == "list_local_media":
        files = sorted(f.name for f in engine.MEDIA_DIR.iterdir() if f.is_file())
        return {"media_dir": str(engine.MEDIA_DIR), "files": files, "ffmpeg_ready": engine.check_ffmpeg()}

    if name == "inspect_media":
        fp = engine.resolve_media_path(args["filename"])
        info = engine.probe_media(fp)
        sil = engine.detect_silences(fp, noise_db=float(args.get("noise_db", -32.0))) if info["has_audio"] else {"silences": [], "active_segments": []}
        sheet = engine.generate_contact_sheet(fp, f"inspect_{fp.stem}.jpg") if info["has_video"] else None
        return {
            "probe": info,
            "audio_analysis": sil,
            "contact_sheet_url": f"{base}/outputs/{sheet.name}" if sheet else "",
        }

    if name == "create_project":
        doc = db.create_project(args["name"], args.get("aspect_ratio", "9:16"))
        return {"project": doc, "review_url": f"{base}/?project={doc['project_id']}"}

    if name == "get_project_state":
        doc = _need(db, args["project_id"])
        return {"project": doc, "revisions": db.list_revisions(doc["project_id"]), "review_url": f"{base}/?project={doc['project_id']}"}

    if name == "apply_cut_list":
        doc = _need(db, args["project_id"])
        clips = []
        for c in args["cuts"]:
            clips.append({
                "id": new_id("clip"),
                "source_file": c.get("source_file") or c.get("asset_id"),
                "asset_id": c.get("asset_id") or c.get("source_file"),
                "in_sec": float(c["in_sec"]),
                "out_sec": float(c["out_sec"]),
                "speed": float(c.get("speed", 1.0)),
                "transition": c.get("transition", "cut"),
                "j_cut_sec": float(c.get("j_cut_sec", 0.0)),
                "l_cut_sec": float(c.get("l_cut_sec", 0.0)),
                "crop_x": float(c.get("crop_x", 0.5)),
                "crop_y": float(c.get("crop_y", 0.5)),
                "zoom": float(c.get("zoom", 1.0)),
            })
        doc["video_tracks"]["video"] = clips
        saved = db.save_project(doc["project_id"], doc, f"Applied {len(clips)} timeline cuts")
        return {"clip_count": len(clips), "revision": saved["revision"]}

    if name == "set_captions":
        doc = _need(db, args["project_id"])
        raw_cues = args["cues"]
        if args.get("word_level"):
            expanded = []
            for c in raw_cues:
                words = split_cue_to_words(c)
                if words:
                    expanded.extend({"start": w["start"], "end": w["end"], "text": w["word"]} for w in words)
                else:
                    expanded.append(c)
            raw_cues = expanded
        doc["video_tracks"]["captions"] = [
            {"id": new_id("cap"), "start": float(c["start"]), "end": float(c["end"]), "text": c["text"]}
            for c in raw_cues
        ]
        saved = db.save_project(doc["project_id"], doc, f"Set {len(raw_cues)} subtitle cues")
        return {"caption_count": len(raw_cues), "revision": saved["revision"]}

    if name == "set_color_grade":
        doc = _need(db, args["project_id"])
        for k in ("brightness", "contrast", "saturation"):
            if k in args and args[k] is not None:
                doc["color_grade"][k] = float(args[k])
        saved = db.save_project(doc["project_id"], doc, f"Updated color grade {doc['color_grade']}")
        return {"color_grade": doc["color_grade"], "revision": saved["revision"]}

    if name == "set_sfx_track":
        doc = _need(db, args["project_id"])
        doc["video_tracks"]["sfx"] = [
            {"id": new_id("sfx"), "source_file": x["source_file"], "at_sec": float(x["at_sec"]), "volume": float(x.get("volume", 0.7))}
            for x in args["sfx"]
        ]
        saved = db.save_project(doc["project_id"], doc, f"Placed {len(args['sfx'])} SFX cues")
        return {"sfx_count": len(args["sfx"]), "revision": saved["revision"]}

    if name == "set_audio_mix":
        doc = _need(db, args["project_id"])
        for k in ("bgm_file", "bgm_volume", "duck_under_speech", "voice_cleanup", "target_lufs"):
            if k in args and args[k] is not None:
                doc["audio_mix"][k] = args[k]
        saved = db.save_project(doc["project_id"], doc, "Updated audio mix & ducking")
        return {"audio_mix": doc["audio_mix"], "revision": saved["revision"]}

    if name == "auto_clip_by_speech":
        doc = _need(db, args["project_id"])
        fp = engine.resolve_media_path(args["filename"])
        sil = engine.detect_silences(fp)
        min_s = float(args.get("min_sec", 2.0))
        max_s = float(args.get("max_sec", 45.0))
        cands = []
        for i, seg in enumerate(sil["active_segments"], 1):
            dur = seg["end"] - seg["start"]
            if dur >= min_s:
                cands.append({
                    "id": new_id("cand"),
                    "source_file": fp.name,
                    "title": f"Auto Clip #{i}",
                    "start": seg["start"],
                    "end": min(seg["end"], round(seg["start"] + max_s, 3)),
                    "duration": round(min(dur, max_s), 2),
                })
        doc["clip_candidates"] = cands
        saved = db.save_project(doc["project_id"], doc, f"Auto-clipped {len(cands)} speech segments")
        return {"candidates": cands, "revision": saved["revision"]}

    if name == "promote_clip_to_timeline":
        doc = _need(db, args["project_id"])
        cand = next((c for c in doc["clip_candidates"] if c["id"] == args["clip_id"]), None)
        if not cand:
            raise ValueError(f"Clip candidate not found: {args['clip_id']}")
        clip = {"id": new_id("clip"), "source_file": cand["source_file"], "asset_id": cand["source_file"], "in_sec": cand["start"], "out_sec": cand["end"], "speed": 1.0, "transition": "cut"}
        doc["video_tracks"]["video"].append(clip)
        doc["canvas_layers"].insert(0, {"id": new_id("layer"), "type": "video_frame", "source_file": cand["source_file"], "timestamp_sec": cand["start"]})
        saved = db.save_project(doc["project_id"], doc, f"Promoted {cand['id']} to timeline")
        return {"clip": clip, "revision": saved["revision"]}

    if name == "grab_frame_to_canvas":
        doc = _need(db, args["project_id"])
        layer = {"id": new_id("layer"), "type": "video_frame", "source_file": args["source_file"], "timestamp_sec": float(args["timestamp_sec"])}
        doc["canvas_layers"] = [l for l in doc["canvas_layers"] if l.get("type") != "video_frame"]
        doc["canvas_layers"].insert(0, layer)
        saved = db.save_project(doc["project_id"], doc, f"Grabbed frame at {layer['timestamp_sec']:.2f}s")
        return {"layer": layer, "revision": saved["revision"]}

    if name == "upsert_canvas_layer":
        doc = _need(db, args["project_id"])
        layer = dict(args["layer"])
        layer.setdefault("id", new_id("layer"))
        doc["canvas_layers"] = [l for l in doc["canvas_layers"] if l.get("id") != layer["id"]] + [layer]
        saved = db.save_project(doc["project_id"], doc, f"Updated canvas layer {layer['id']}")
        return {"layer": layer, "revision": saved["revision"]}

    if name == "render_cover_image":
        doc = _need(db, args["project_id"])
        aspect = args.get("aspect", "4:5")
        out_name = f"{doc['project_id']}_cover_{doc['revision']}.png"
        res = engine.render_cover_image(doc, out_name, aspect=aspect)
        entry = {"type": "cover", "file": res["cover_file"], "url": f"{base}/outputs/{res['cover_file']}", "created_at": now_iso()}
        doc["renders"].insert(0, entry)
        db.save_project(doc["project_id"], doc, f"Rendered cover PNG ({aspect})")
        return {**res, "cover_url": entry["url"]}

    if name == "render_final_video":
        doc = _need(db, args["project_id"])
        crf = int(args.get("crf", 18))
        out_name = f"{doc['project_id']}_rev{doc['revision']}.mp4"
        res = engine.render_project_video(doc, out_name, crf=crf)
        entry = {
            "type": "video",
            "file": res["output_file"],
            "url": f"{base}/outputs/{res['output_file']}",
            "verify_sheet_url": f"{base}/outputs/{res['verify_contact_sheet']}",
            "probe": res["verified_probe"],
            "created_at": now_iso(),
        }
        doc["renders"].insert(0, entry)
        db.save_project(doc["project_id"], doc, f"Rendered native FFmpeg MP4 (CRF {crf})")
        return {"video_url": entry["url"], "verify_contact_sheet_url": entry["verify_sheet_url"], "probe": res["verified_probe"]}

    if name == "render_multilayer_cover":
        doc = _need(db, args["project_id"])
        aspect = args.get("aspect", "4:5")
        vignette = bool(args.get("vignette", False))
        layers = args.get("layers") or doc.get("canvas_layers", [])
        out_name = f"{doc['project_id']}_multilayer_{doc['revision']}.png"
        res = render_multilayer_image(layers, engine.MEDIA_DIR, engine.OUTPUTS_DIR / out_name, aspect=aspect, vignette=vignette)
        entry = {"type": "cover", "file": res["output_file"], "url": f"{base}/outputs/{res['output_file']}", "created_at": now_iso()}
        doc["renders"].insert(0, entry)
        db.save_project(doc["project_id"], doc, f"Rendered multilayer cover ({aspect})")
        return {"cover_url": entry["url"], **res}

    if name == "auto_clip_from_transcript":
        doc = _need(db, args["project_id"])
        sub_path = (engine.MEDIA_DIR / args["subtitle_file"]).resolve()
        cues = parse_subtitle_file(sub_path)
        cands = build_dialogue_clip_candidates(
            cues,
            source_file=args["source_file"],
            min_sec=float(args.get("min_sec", 15.0)),
            max_sec=float(args.get("max_sec", 45.0)),
        )
        for c in cands:
            c["id"] = new_id("clip")
        doc["clip_candidates"] = cands
        db.save_project(doc["project_id"], doc, f"Transcript auto-clipped {len(cands)} candidates")
        return {"clip_candidates": cands, "cue_count": len(cues)}

    if name == "detect_bgm_beats":
        src = (engine.MEDIA_DIR / args["filename"]).resolve()
        beats = detect_beats(
            src,
            threshold_ratio=float(args.get("threshold_ratio", 1.6)),
            min_gap_sec=float(args.get("min_gap_sec", 0.30)),
        )
        return {"filename": src.name, "beat_count": len(beats), "beats_sec": beats}

    if name == "apply_series_style":
        doc = _need(db, args["project_id"])
        style = load_series_style(engine.BASE_DIR / args.get("style_file", "series_style.json"))
        doc["color_grade"] = {**doc.get("color_grade", {}), **style.get("color_grade", {})}
        doc["audio_mix"] = {
            **doc.get("audio_mix", {}),
            "bgm_volume": style.get("bgm_volume", 0.16),
            "target_lufs": style.get("target_lufs", -14.0),
        }
        db.save_project(doc["project_id"], doc, "Applied series_style.json preset")
        return {"applied_style": style, "project": doc}

    if name == "undo_project_revision":
        doc = db.undo(args["project_id"])
        return {"project": doc, "revision": doc["revision"]}

    raise ValueError(f"Unknown tool: {name}")


def _tool_image_contents(tool_name: str, out: Dict[str, Any]) -> List[Dict[str, str]]:
    """Attach generated contact sheets or cover PNGs as MCP ImageContent when available."""
    candidates: List[tuple[Path, str]] = []
    if tool_name == "inspect_media" and out.get("contact_sheet_url"):
        candidates.append((engine.OUTPUTS_DIR / Path(urlparse(out["contact_sheet_url"]).path).name, "image/jpeg"))
    elif tool_name == "render_cover_image" and out.get("cover_file"):
        candidates.append((engine.OUTPUTS_DIR / out["cover_file"], "image/png"))
    elif tool_name == "render_multilayer_cover" and out.get("output_file"):
        candidates.append((engine.OUTPUTS_DIR / out["output_file"], "image/png"))
    elif tool_name == "render_final_video" and out.get("verify_contact_sheet_url"):
        candidates.append((engine.OUTPUTS_DIR / Path(urlparse(out["verify_contact_sheet_url"]).path).name, "image/jpeg"))

    images: List[Dict[str, str]] = []
    for path, mime in candidates:
        if path.is_file():
            images.append(image_to_mcp_content(path, mime_type=mime))
    return images


def handle_mcp(db: StudioDB, payload: Dict[str, Any], base_url: str) -> Dict[str, Any]:
    rpc_id = payload.get("id")
    method = payload.get("method", "")
    params = payload.get("params") or {}

    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": rpc_id,
            "result": {
                "protocolVersion": MCP_PROTOCOL_VERSION,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": "neon-studio-mcp", "version": "2.0.0"},
            },
        }
    if method in ("notifications/initialized", "ping"):
        return {"jsonrpc": "2.0", "id": rpc_id, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": rpc_id, "result": {"tools": TOOLS}}
    if method == "tools/call":
        try:
            tool_name = params.get("name", "")
            out = execute_tool(db, tool_name, params.get("arguments") or {}, base_url)
            content: List[Dict[str, Any]] = [{"type": "text", "text": json.dumps(out, indent=2)}]
            content.extend(_tool_image_contents(tool_name, out))
            return {"jsonrpc": "2.0", "id": rpc_id, "result": {"content": content, "isError": False}}
        except Exception as exc:
            return {"jsonrpc": "2.0", "id": rpc_id, "result": {"content": [{"type": "text", "text": f"Error: {exc}"}], "isError": True}}
    return {"jsonrpc": "2.0", "id": rpc_id, "error": {"code": -32601, "message": f"Method not found: {method}"}}
