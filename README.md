# Neon Studio — AI-First Video Editor, Cover Studio & Auto-Clipper

Designed specifically for **Gemini (via Streamable HTTP `/mcp`)** to inspect, cut, grade, caption, auto-clip, and render broadcast-grade MP4s using **100% pure Python stdlib + native FFmpeg** (zero `pip install`, zero third-party frameworks).

## Quick Start

1. Drop your raw videos/audio into `./media/`.
2. Run `python3 server.py` (requires only Python 3.9+ and `ffmpeg` on PATH).
3. Open `http://localhost:8000` for your fast single-screen review player, or connect `http://localhost:8000/mcp` (or your HTTPS tunnel/Render URL) to Gemini Connected Apps / Antigravity / Gemini CLI.
4. Run `python3 test_neon_studio.py` to test the entire native FFmpeg + MCP pipeline end-to-end.
