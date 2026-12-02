"""End-to-end verification for Neon Studio Upgrade 1:
Tests inspect_media, J/L-cuts, per-clip 9:16 crop_x/zoom, SFX track, ASS captions,
color grade, native FFmpeg CRF MP4 render, and 4:5 cover PNG."""
import json
import os
import subprocess
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import engine
from database import StudioDB
from server import make_handler

os.environ["STUDIO_QUIET"] = "1"
_NO_PROXY_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class TestNeonStudioUpgrade1(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.db = StudioDB(Path(self.tmp.name) / "test.db")
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(self.db))
        self.base = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

        self.sample_mp4 = engine.MEDIA_DIR / "sample_scene.mp4"
        self.sample_sfx = engine.MEDIA_DIR / "pop_sfx.wav"
        self.sample_srt = engine.MEDIA_DIR / "sample_subs.srt"
        self.sample_upload = engine.MEDIA_DIR / "uploaded_clip.mp4"
        self.style_file = engine.BASE_DIR / "series_style.json"
        self.created_outputs = []
        subprocess.run(
            [
                "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30:duration=4",
                "-f", "lavfi", "-i", "sine=frequency=440:duration=4",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
                str(self.sample_mp4),
            ],
            check=True,
        )
        subprocess.run(
            [
                "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                "-f", "lavfi", "-i", "sine=frequency=880:duration=0.3",
                str(self.sample_sfx),
            ],
            check=True,
        )
        self.sample_srt.write_text(
            "1\n00:00:00,000 --> 00:00:01,500\nHook question first?\n\n"
            "2\n00:00:01,600 --> 00:00:03,800\nSecond dense dialogue line here!\n",
            encoding="utf-8",
        )

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.tmp.cleanup()
        os.environ.pop("NEON_MCP_TOKEN", None)
        for f in (self.sample_mp4, self.sample_sfx, self.sample_srt, self.sample_upload, self.style_file):
            if f.exists():
                f.unlink()
        for f in self.created_outputs:
            if f.exists():
                f.unlink()

    def _mcp_raw(self, tool, args, headers=None):
        hdrs = {"Content-Type": "application/json", **(headers or {})}
        req = urllib.request.Request(
            f"{self.base}/mcp",
            data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": args}}).encode(),
            headers=hdrs,
            method="POST",
        )
        with _NO_PROXY_OPENER.open(req) as r:
            return json.loads(r.read().decode())

    def _mcp(self, tool, args, headers=None):
        body = self._mcp_raw(tool, args, headers=headers)
        self.assertFalse(body["result"]["isError"], body["result"]["content"])
        return json.loads(body["result"]["content"][0]["text"])

    def test_upgrade1_jl_cuts_reframe_zoom_and_sfx(self):
        pid = self._mcp("create_project", {"name": "Upgrade 1 Reel", "aspect_ratio": "9:16"})["project"]["project_id"]

        # Apply cut list with per-clip 9:16 reframe (crop_x), punch-in zoom, J-cut & L-cut!
        self._mcp("apply_cut_list", {"project_id": pid, "cuts": [
            {"source_file": "sample_scene.mp4", "in_sec": 0.3, "out_sec": 1.6, "crop_x": 0.25, "zoom": 1.15, "l_cut_sec": 0.25, "transition": "fade"},
            {"source_file": "sample_scene.mp4", "in_sec": 2.0, "out_sec": 3.4, "crop_x": 0.75, "zoom": 1.2, "j_cut_sec": 0.3, "speed": 1.1},
        ]})
        self._mcp("set_sfx_track", {"project_id": pid, "sfx": [{"source_file": "pop_sfx.wav", "at_sec": 1.25, "volume": 0.75}]})
        self._mcp("set_captions", {"project_id": pid, "cues": [{"start": 0.1, "end": 1.2, "text": "J-Cut + Smart Reframe"}]})
        self._mcp("set_color_grade", {"project_id": pid, "brightness": 0.03, "contrast": 1.12, "saturation": 1.14})

        raw_vid = self._mcp_raw("render_final_video", {"project_id": pid, "crf": 20})
        self.assertGreaterEqual(len(raw_vid["result"]["content"]), 2)
        self.assertEqual(raw_vid["result"]["content"][1]["type"], "image")
        vid = json.loads(raw_vid["result"]["content"][0]["text"])
        self.created_outputs.extend([
            engine.OUTPUTS_DIR / Path(vid["video_url"]).name,
            engine.OUTPUTS_DIR / Path(vid["verify_contact_sheet_url"]).name,
            engine.OUTPUTS_DIR / f"{pid}_subs.ass",
        ])
        self.assertEqual(vid["probe"]["width"], 1080)
        self.assertEqual(vid["probe"]["height"], 1920)
        self.assertTrue(vid["probe"]["has_audio"])

    def test_pro_modules_auth_upload_compositor_and_transcript(self):
        with _NO_PROXY_OPENER.open(f"{self.base}/health") as r:
            health = json.loads(r.read().decode())
        self.assertEqual(health["status"], "ok")

        upload_req = urllib.request.Request(
            f"{self.base}/api/upload?filename=uploaded_clip.mp4",
            data=b"dummy-mp4-bytes",
            headers={"Content-Type": "application/octet-stream"},
            method="POST",
        )
        with _NO_PROXY_OPENER.open(upload_req) as r:
            up = json.loads(r.read().decode())
        self.assertTrue(up["uploaded"])
        self.assertTrue(self.sample_upload.is_file())

        os.environ["NEON_MCP_TOKEN"] = "secret-token-123"
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self._mcp("list_local_media", {})
        self.assertEqual(ctx.exception.code, 401)
        ctx.exception.close()

        auth_hdr = {"Authorization": "Bearer secret-token-123"}
        listed = self._mcp("list_local_media", {}, headers=auth_hdr)
        self.assertIn("sample_scene.mp4", listed["files"])

        inspected_raw = self._mcp_raw("inspect_media", {"filename": "sample_scene.mp4"}, headers=auth_hdr)
        self.assertEqual(inspected_raw["result"]["content"][1]["type"], "image")
        inspected = json.loads(inspected_raw["result"]["content"][0]["text"])
        self.created_outputs.append(engine.OUTPUTS_DIR / Path(inspected["contact_sheet_url"]).name)

        pid = self._mcp("create_project", {"name": "Pro Suite", "aspect_ratio": "9:16"}, headers=auth_hdr)["project"]["project_id"]
        styled = self._mcp("apply_series_style", {"project_id": pid}, headers=auth_hdr)
        self.assertEqual(styled["applied_style"]["target_lufs"], -14.0)

        beats = self._mcp("detect_bgm_beats", {"filename": "pop_sfx.wav"}, headers=auth_hdr)
        self.assertIn("beats_sec", beats)

        clipped = self._mcp("auto_clip_from_transcript", {
            "project_id": pid,
            "subtitle_file": "sample_subs.srt",
            "source_file": "sample_scene.mp4",
            "min_sec": 2.0,
            "max_sec": 30.0,
        }, headers=auth_hdr)
        self.assertGreaterEqual(len(clipped["clip_candidates"]), 1)

        cover_raw = self._mcp_raw("render_multilayer_cover", {
            "project_id": pid,
            "aspect": "4:5",
            "vignette": True,
            "layers": [
                {"type": "video_frame", "source_file": "sample_scene.mp4", "timestamp_sec": 1.0},
                {"type": "text", "text": "NEON STUDIO"},
            ],
        }, headers=auth_hdr)
        self.assertEqual(cover_raw["result"]["content"][1]["type"], "image")
        cover = json.loads(cover_raw["result"]["content"][0]["text"])
        self.created_outputs.append(engine.OUTPUTS_DIR / cover["output_file"])
        self.assertEqual(cover["width"], 1080)
        self.assertEqual(cover["height"], 1350)


if __name__ == "__main__":
    unittest.main(verbosity=2)
