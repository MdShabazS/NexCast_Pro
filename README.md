# NexCast Pro

**Intelligent Floor Plan Projection System** — upload a floor plan (PDF / PNG / JPG / DXF), auto-extract measurements, split it into N projector zones, and project across multiple displays.

## Features

- PDF / PNG / JPEG / DXF input
- AI-assisted measurement extraction (OpenCV + pytesseract OCR)
- Auto-detect projector count (Windows) with manual override (1–12)
- Smart N-zone splitting with optimized grid layouts
- Per-projector display assignment (position, name, resolution)
- Reliable pygame display subprocess for full-screen projection
- Glassmorphic single-page web UI

## Project Structure

```
NexCast_Pro/
├── app/
│   └── index.html      # Single-page web UI (vanilla JS + CSS)
└── backend/
    ├── server.py       # Flask API + image pipeline
    ├── display.py      # pygame fullscreen viewer subprocess
    └── config.json     # Persisted projector assignments + settings
```

## Install

```bash
pip install -r requirements.txt
```

System dependencies:

- **tesseract-ocr** (for OCR) — `brew install tesseract` / `apt install tesseract-ocr`
- **poppler** (for `pdf2image`) — `brew install poppler` / `apt install poppler-utils`

## Run

```bash
cd backend
python server.py
```

Open <http://localhost:5000>.

## Display Controls

When projection is running:

| Key            | Action            |
| -------------- | ----------------- |
| `← / →` or `1‑9` | Switch zone     |
| `H`            | Toggle HUD        |
| `F`            | Toggle fullscreen |
| `ESC`          | Exit              |

## Notes

- Projector auto-detection uses PowerShell and is **Windows-only**. On macOS / Linux, set the projector count manually via the UI.
- Server binds `0.0.0.0:5000` with no auth — only run on a trusted LAN.

## License

TBD
