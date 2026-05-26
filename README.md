<div align="center">

# NexCast Pro

### Intelligent Floor Plan Projection System

Upload a floor plan, automatically extract its measurements, split it into N projector zones, and project across multiple displays — all from a single web interface.

[![Python](https://img.shields.io/badge/Python-3.9%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Flask](https://img.shields.io/badge/Flask-2.x-000000?logo=flask&logoColor=white)](https://flask.palletsprojects.com/)
[![OpenCV](https://img.shields.io/badge/OpenCV-4.x-5C3EE8?logo=opencv&logoColor=white)](https://opencv.org/)
[![pygame](https://img.shields.io/badge/pygame-2.x-000000?logo=python&logoColor=white)](https://www.pygame.org/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![Status](https://img.shields.io/badge/status-active-brightgreen)]()

</div>

---

## Overview

**NexCast Pro** turns any floor plan (PDF, image, or DXF/DWG) into a calibrated multi-projector experience. The pipeline ingests the plan, runs OCR + computer-vision passes to extract walls, doors, room labels, and dimensions, then slices the plan into a grid sized to your projector array. Each zone is rendered as a 1920×1080 image and pushed to a dedicated pygame viewer so the wall, floor, or stage lights up exactly where it should.

It is designed for installers, architects, and event-tech teams who need a fast, repeatable way to project to-scale layouts without a full media server.

## Highlights

- **Multi-format ingest** — PDF, PNG, JPG, BMP, DXF, DWG.
- **Computer-vision pipeline** — auto-crop, wall detection (Hough lines), door swing detection (Hough circles).
- **OCR-driven measurements** — Tesseract extracts dimension tags (e.g. `9-9 X 8-0`) and room names (Kitchen, Bedroom, Living, …) directly from the drawing.
- **Smart zone layout** — optimized grid presets for 1–12 projectors with manual override.
- **Per-zone display assignment** — bind any zone to any physical display with custom resolution and offset.
- **Reliable rendering** — a dedicated `pygame` subprocess with Windows-foreground hardening avoids the focus-stealing issues common to fullscreen apps.
- **Modern web UI** — single-page glassmorphic interface, no build step required.
- **Persisted configuration** — `config.json` stores projector mapping, brightness/contrast, and units.

## Architecture

```
┌──────────────┐    HTTP    ┌──────────────────┐   subprocess   ┌──────────────┐
│   Web UI     │ ─────────▶ │   Flask Server   │ ─────────────▶ │  display.py  │
│  index.html  │            │    server.py     │                │   pygame     │
└──────────────┘            └────────┬─────────┘                └──────┬───────┘
                                     │                                  │
                       OpenCV │ Tesseract │ pdf2image                Projectors
                                     │
                                     ▼
                              ┌──────────────┐
                              │ zone_*.png   │
                              │ (1920×1080)  │
                              └──────────────┘
```

## Repository Layout

```
NexCast_Pro/
├── app/
│   └── index.html        # Single-page web UI (vanilla JS + CSS)
├── backend/
│   ├── server.py         # Flask API, ingest pipeline, OCR/CV
│   ├── display.py        # pygame fullscreen viewer (subprocess)
│   └── config.json       # Persisted projector + UI settings
├── requirements.txt
├── .gitignore
└── README.md
```

## Quick Start

### 1. Prerequisites

| Dependency | Purpose | macOS | Debian / Ubuntu |
| ---------- | ------- | ----- | --------------- |
| Python ≥ 3.9 | runtime | `brew install python` | `apt install python3` |
| Tesseract | OCR | `brew install tesseract` | `apt install tesseract-ocr` |
| Poppler | `pdf2image` backend | `brew install poppler` | `apt install poppler-utils` |

### 2. Install

```bash
git clone https://github.com/MdShabazS/NexCast_Pro.git
cd NexCast_Pro
python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

### 3. Run

```bash
cd backend
python server.py
```

Then open <http://localhost:5000>.

## Usage

1. **Upload** a floor plan via the web UI (drag-and-drop or browse).
2. The pipeline auto-crops the canvas, runs OCR and CV passes, and reports detected dimensions.
3. Set the projector count (auto-detected on Windows, manual elsewhere).
4. Review the zone preview grid, adjust assignments if needed, and click **Project**.
5. The pygame viewer launches; use the controls below to manage live projection.

### Projection Controls

| Key            | Action               |
| -------------- | -------------------- |
| `← / →`        | Previous / next zone |
| `1 – 9`        | Jump to zone N       |
| `H`            | Toggle HUD overlay   |
| `F`            | Toggle fullscreen    |
| `ESC`          | Exit projection      |

## REST API

| Method | Endpoint                     | Description                                       |
| ------ | ---------------------------- | ------------------------------------------------- |
| POST   | `/api/upload`                | Upload a floor plan (`multipart/form-data`)       |
| GET    | `/api/status`                | Pipeline status and progress                      |
| GET    | `/api/measurements`          | Extracted walls, doors, rooms, floor dimensions   |
| GET    | `/api/zone/<label>`          | PNG for a specific zone (e.g. `A`, `B`, …)        |
| GET    | `/api/full`                  | Full composite floor plan                         |
| GET    | `/api/projectors`            | Detected vs. manual projector counts              |
| POST   | `/api/projectors/manual`     | Override projector count (1–12)                   |
| GET\|POST | `/api/assignments`        | Get / set per-zone display assignments            |
| POST   | `/api/project`               | `{ "action": "start" \| "stop" }`                 |
| GET\|POST | `/api/settings`           | Brightness, contrast, units                       |
| GET    | `/api/health`                | Service health and version                        |

## Configuration

`backend/config.json` is created automatically on first run. Example:

```json
{
  "manual_projector_count": 6,
  "assignments": {
    "A": { "display_x": 1920, "name": "Projector A", "enabled": true, "width": 1366, "height": 768 }
  },
  "brightness": 100,
  "contrast": 100,
  "unit": "ft"
}
```

## Platform Notes

- **Projector auto-detection is Windows-only** — uses PowerShell + `System.Windows.Forms.Screen`. On macOS / Linux, set the count manually via the UI.
- **Window-to-front hardening** uses `ctypes.windll.user32` and is silently skipped on non-Windows platforms.
- **The server binds `0.0.0.0:5000` with no authentication.** Run only on a trusted LAN, or front it with a reverse proxy + auth layer.

## Roadmap

- [ ] Cross-platform projector auto-detection (Quartz on macOS, XRandR on Linux)
- [ ] Per-zone keystone / corner-pin calibration UI
- [ ] Live brightness / contrast adjustment without re-render
- [ ] Multi-page PDF support
- [ ] Optional auth layer (token or basic-auth)
- [ ] Dockerfile + reproducible build

## Contributing

Issues and pull requests are welcome. For larger changes, please open an issue first to discuss what you would like to change.

```bash
git checkout -b feature/my-change
# ... commits ...
git push origin feature/my-change
```

## License

Released under the [MIT License](LICENSE).

## Author

**Mohammed Shabaz S** — [@MdShabazS](https://github.com/MdShabazS)
