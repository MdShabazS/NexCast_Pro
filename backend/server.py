"""
NexCast Pro v2.0 — Intelligent Floor Plan Projection System
Built on proven SpatialCast Pro v3 base.

Features:
- PDF / PNG / JPEG / DXF input
- AI measurement extraction (OpenCV + pytesseract)
- Auto-detect projector count + manual override
- Smart N-zone splitting based on projector count
- Per-projector display assignment
- display.py subprocess for reliable window creation

Install:
    pip install flask flask-cors pillow numpy opencv-python pygame
    pip install pytesseract pdf2image ezdxf   (optional extras)

Run:
    python server.py
    Open: http://localhost:5000
"""

from flask import Flask, request, jsonify, send_file, send_from_directory
from flask_cors import CORS
import os, json, threading, time, sys, subprocess
import numpy as np

app = Flask(__name__, static_folder='../app', static_url_path='')
CORS(app)

VERSION  = '2.0.0'
LABELS   = list('ABCDEFGHIJKL')

BASE_DIR    = os.path.dirname(os.path.abspath(__file__))
UPLOAD_DIR  = os.path.join(BASE_DIR, 'uploads')
ZONE_DIR    = os.path.join(BASE_DIR, 'zones')
CALIB_DIR   = os.path.join(BASE_DIR, 'calibration')
CONFIG_FILE = os.path.join(BASE_DIR, 'config.json')

for d in [UPLOAD_DIR, ZONE_DIR, CALIB_DIR]:
    os.makedirs(d, exist_ok=True)

# ── STATE ──────────────────────────────────────────────────────────────
state = {
    'status':              'idle',
    'progress':            0,
    'message':             'Ready — upload a floor plan to begin.',
    'file_name':           None,
    'file_path':           None,
    'zones_ready':         False,
    'projecting':          False,
    'display_running':     False,
    'active_zones':        [],
    'projector_count':     0,
    'effective_projectors': 1,
    'zone_layout':         {'cols': 1, 'rows': 1, 'labels': ['A']},
    'measurements':        {},
    'floor_dims':          {},
}

config = {
    'manual_projector_count': 0,
    'assignments':            {},
    'brightness':             100,
    'contrast':               100,
    'unit':                   'ft',
}

display_proc = None

def load_cfg():
    global config
    if os.path.exists(CONFIG_FILE):
        try:
            saved = json.load(open(CONFIG_FILE))
            config.update(saved)
        except: pass

def save_cfg():
    json.dump(config, open(CONFIG_FILE, 'w'), indent=2)

load_cfg()

def S(**kw): state.update(kw)

def log(m):
    print(f'[NexCast] {m}', flush=True)
    state['message'] = m


# ── ZONE LAYOUT CALCULATOR ─────────────────────────────────────────────
def zone_layout(n):
    """Compute optimal grid layout for N projectors."""
    layouts = {
        1:  (1,1), 2:  (2,1), 3:  (3,1),
        4:  (2,2), 5:  (3,2), 6:  (2,3),
        8:  (4,2), 9:  (3,3), 12: (4,3),
    }
    if n in layouts:
        c, r = layouts[n]
    else:
        import math
        c = math.ceil(math.sqrt(n))
        r = math.ceil(n / c)
    labels = LABELS[:n]
    S(zone_layout={'cols': c, 'rows': r, 'labels': labels},
      effective_projectors=n)
    return c, r, labels


def effective_n():
    manual = config.get('manual_projector_count', 0)
    detected = state.get('projector_count', 0)
    return manual if manual > 0 else (detected if detected > 0 else 1)


# ── SMART CROP ─────────────────────────────────────────────────────────
def smart_crop(img):
    """Remove white borders, keep floor plan content."""
    from PIL import Image
    arr  = np.array(img.convert('RGB'))
    h, w = arr.shape[:2]
    orig_aspect = w / h
    gray = np.mean(arr, axis=2)
    dark = gray < 85
    rd = [int(np.sum(dark[y, :])) for y in range(h)]
    cd = [int(np.sum(dark[:, x])) for x in range(w)]
    tr = w * 0.35
    tc = h * 0.35
    top    = next((y for y in range(h)          if rd[y] > tr), 0)
    bottom = next((y for y in range(h-1, -1, -1) if rd[y] > tr), h-1)
    left   = next((x for x in range(w)          if cd[x] > tc), 0)
    right  = next((x for x in range(w-1, -1, -1) if cd[x] > tc), w-1)
    if right <= left or bottom <= top:
        return img
    pad = 4
    l = max(0, left+pad);  t = max(0, top+pad)
    r = min(w, right-pad); b = min(h, bottom-pad)
    # Reject if crop is too aggressive
    if (r-l) < w*0.5 or (b-t) < h*0.5:
        log(f'Smart crop rejected (too aggressive)')
        return img
    cropped = img.crop((l, t, r, b))
    log(f'Smart crop: {w}x{h} -> {r-l}x{b-t}')
    return cropped


# ── MEASUREMENT EXTRACTION ─────────────────────────────────────────────
def extract_measurements(img_path, floor_w_ft=60.0):
    """Extract wall lengths, door sizes, room dimensions using OpenCV + OCR."""
    import cv2
    from PIL import Image as PILImage, ImageEnhance

    result = {
        'walls':           [],
        'doors':           [],
        'rooms':           [],
        'text_found':      [],
        'floor_width_ft':  0,
        'floor_height_ft': 0,
        'floor_width_cm':  0,
        'floor_height_cm': 0,
        'scale_px_per_ft': 0,
        'image_w':         0,
        'image_h':         0,
    }

    try:
        # Load image
        img_cv = cv2.imread(img_path)
        if img_cv is None:
            pil = PILImage.open(img_path).convert('RGB')
            img_cv = np.array(pil)[:, :, ::-1].copy()

        orig_h, orig_w = img_cv.shape[:2]
        result['image_w'] = orig_w
        result['image_h'] = orig_h
        gray = cv2.cvtColor(img_cv, cv2.COLOR_BGR2GRAY)
        aspect = orig_w / orig_h

        # ── OCR for room names and dimensions ───────────────
        import re
        rooms_found = []
        text_lines  = []

        try:
            import pytesseract
            from PIL import ImageFilter

            pil_big = PILImage.open(img_path).convert('RGB')
            pil_big = pil_big.resize((orig_w*4, orig_h*4), PILImage.LANCZOS)
            pil_gray = pil_big.convert('L')
            pil_gray = ImageEnhance.Contrast(pil_gray).enhance(2.5)
            gray_big = np.array(pil_gray)
            _, binary = cv2.threshold(gray_big, 0, 255,
                                       cv2.THRESH_BINARY + cv2.THRESH_OTSU)

            SCALE = 4
            data = pytesseract.image_to_data(
                binary, config='--psm 11 -l eng --oem 3',
                output_type=pytesseract.Output.DICT)

            # Group into lines by proximity
            words = []
            for i in range(len(data['text'])):
                txt  = data['text'][i].strip()
                conf = int(data['conf'][i])
                if conf > 25 and txt and len(txt) >= 1:
                    words.append({
                        'text': txt,
                        'x': data['left'][i]   // SCALE,
                        'y': data['top'][i]    // SCALE,
                        'block': data['block_num'][i],
                        'line':  data['line_num'][i],
                        'par':   data['par_num'][i],
                    })

            from collections import defaultdict
            line_map = defaultdict(list)
            for w in words:
                key = f"{w['block']}_{w['par']}_{w['line']}"
                line_map[key].append(w)

            for key, ws in line_map.items():
                ws = sorted(ws, key=lambda x: x['x'])
                combined = ' '.join(w['text'] for w in ws)
                text_lines.append({
                    'text': combined,
                    'x': min(w['x'] for w in ws),
                    'y': min(w['y'] for w in ws),
                })

            result['text_found'] = [l['text'] for l in text_lines[:30]]
            log(f'OCR: {len(words)} words, {len(text_lines)} lines')

            # Parse dimension patterns: 9-9X8-0, 16-6X10-7
            DIM_RE = re.compile(r'(\d+)-(\d+)\s*[xX*]\s*(\d+)-(\d+)')
            ROOM_KEYS = {
                'KITCHEN':'Kitchen','KIT':'Kitchen','BEDROOM':'Bedroom',
                'BED':'Bedroom','LIVING':'Living Room','DINING':'Dining',
                'BALCONY':'Balcony','TOILET':'Toilet','BATH':'Bathroom',
                'HALL':'Hall','LOBBY':'Lobby','STORE':'Store Room',
                'STAIR':'Staircase','LIFT':'Lift','POOJA':'Pooja Room',
                'PASSAGE':'Passage','CORRIDOR':'Corridor','GARAGE':'Garage',
            }

            for line in text_lines:
                txt = line['text']
                m   = DIM_RE.search(txt)
                if m:
                    g = m.groups()
                    wft = int(g[0]) + int(g[1]) / 12
                    hft = int(g[2]) + int(g[3]) / 12
                    name = 'Area'
                    for kw, friendly in ROOM_KEYS.items():
                        if kw in txt.upper():
                            name = friendly
                            break
                    rooms_found.append({
                        'name':      name,
                        'raw':       m.group(0),
                        'width_ft':  round(wft, 2),
                        'height_ft': round(hft, 2),
                        'width_cm':  round(wft * 30.48, 1),
                        'height_cm': round(hft * 30.48, 1),
                        'area_sqft': round(wft * hft, 1),
                        'area_sqm':  round(wft * hft * 0.0929, 2),
                        'x': line['x'], 'y': line['y'],
                        'type': 'room',
                    })
                    log(f"Room: {name} {wft:.1f}x{hft:.1f}ft")

            result['rooms'] = rooms_found

            # Floor dimensions from border text
            edge_x = orig_w * 0.15
            edge_y = orig_h * 0.15
            border_w = []
            for line in text_lines:
                lx, ly = line['x'], line['y']
                near_edge = (lx < edge_x or lx > orig_w - edge_x or
                             ly < edge_y or ly > orig_h - edge_y)
                if not near_edge:
                    continue
                for m2 in re.finditer(r'(\d+)', line['text']):
                    v = int(m2.group(1))
                    if 10 <= v <= 500:
                        border_w.append(v)

            if border_w:
                fw = float(max(border_w))
                fh = round(fw / aspect, 1)
                result['floor_width_ft']  = fw
                result['floor_height_ft'] = fh
                log(f'Floor from border: {fw}ft x {fh}ft')

        except ImportError:
            log('pytesseract not installed — skipping OCR')
        except Exception as ex:
            log(f'OCR error: {ex}')

        # Fallback floor dimensions
        if result['floor_width_ft'] <= 0:
            result['floor_width_ft']  = floor_w_ft
            result['floor_height_ft'] = round(floor_w_ft / aspect, 1)
            log(f'Floor fallback: {floor_w_ft}ft x {result["floor_height_ft"]}ft')

        fw = result['floor_width_ft']
        fh = result['floor_height_ft']
        result['floor_width_cm']  = round(fw * 30.48, 1)
        result['floor_height_cm'] = round(fh * 30.48, 1)
        spf = round(orig_w / fw, 2) if fw > 0 else 0
        result['scale_px_per_ft'] = spf

        # ── Wall detection ───────────────────────────────────
        gray_eq = cv2.equalizeHist(gray)
        edges   = cv2.Canny(cv2.GaussianBlur(gray_eq, (3,3), 0), 30, 100)
        lines_cv = cv2.HoughLinesP(edges, 1, np.pi/180,
                                    threshold=50, minLineLength=20, maxLineGap=15)
        walls = []
        if lines_cv is not None:
            for line in lines_cv:
                x1,y1,x2,y2 = line[0]
                length_px = ((x2-x1)**2+(y2-y1)**2)**0.5
                angle     = abs(np.degrees(np.arctan2(y2-y1, x2-x1)))
                is_h = angle < 20 or angle > 160
                is_v = 70 < angle < 110
                if (is_h or is_v) and length_px > 15:
                    length_ft = (length_px / orig_w) * fw if fw > 0 else 0
                    walls.append({
                        'x1': int(x1), 'y1': int(y1),
                        'x2': int(x2), 'y2': int(y2),
                        'length_px':  round(length_px, 1),
                        'length_ft':  round(length_ft, 2),
                        'length_cm':  round(length_ft * 30.48, 1),
                        'type':       'horizontal' if is_h else 'vertical',
                    })
        walls.sort(key=lambda x: x['length_px'], reverse=True)
        result['walls'] = walls[:60]
        log(f'Walls: {len(walls)}')

        # ── Door detection ───────────────────────────────────
        min_r = max(5,  int(spf * 0.8)) if spf > 0 else 8
        max_r = max(20, int(spf * 2.2)) if spf > 0 else 30
        circles = cv2.HoughCircles(gray, cv2.HOUGH_GRADIENT, dp=1,
                                    minDist=int(min_r*2),
                                    param1=60, param2=20,
                                    minRadius=min_r, maxRadius=max_r)
        doors = []
        if circles is not None:
            for cx, cy, r in np.round(circles[0]).astype('int'):
                r_ft = r / spf if spf > 0 else (r / orig_w) * fw
                dw   = r_ft * 2
                if 1.0 <= dw <= 5.0:
                    doors.append({
                        'x': int(cx), 'y': int(cy),
                        'radius_px': int(r),
                        'width_ft':  round(dw, 2),
                        'width_cm':  round(dw * 30.48, 1),
                        'type': 'door',
                    })
        result['doors'] = doors[:20]
        log(f'Doors: {len(doors)}')

    except Exception as e:
        import traceback
        log(f'Measurement error: {e}')
        traceback.print_exc()
        result['floor_width_ft']  = 60.0
        result['floor_height_ft'] = 40.0
        result['floor_width_cm']  = 1828.8
        result['floor_height_cm'] = 1219.2

    return result


# ── PROCESS IMAGE ──────────────────────────────────────────────────────
def process_image(path):
    try:
        from PIL import Image, ImageDraw, ImageFont
        S(status='processing', progress=10, message='Loading image...')
        img = Image.open(path).convert('RGB')
        orig_w, orig_h = img.size
        log(f'Image: {orig_w}x{orig_h}')

        S(progress=20, message='Auto-detecting floor plan boundaries...')
        img = smart_crop(img)
        crop_path = os.path.join(UPLOAD_DIR, 'cropped.png')
        img.save(crop_path)

        S(progress=35, message='Extracting measurements...')
        meas = extract_measurements(crop_path)
        S(measurements=meas)

        # Update floor dims in state
        if meas['floor_width_ft'] > 0:
            S(floor_dims={
                'width_ft':  meas['floor_width_ft'],
                'height_ft': meas['floor_height_ft'],
                'width_cm':  meas['floor_width_cm'],
                'height_cm': meas['floor_height_cm'],
            })

        S(progress=50, message='Computing zone layout...')
        n = effective_n()
        cols, rows, labels = zone_layout(n)
        log(f'{n} projectors → {cols}x{rows} grid, zones: {labels}')

        # Canvas = 1920*cols x 1080*rows
        canvas_w = 1920 * cols
        canvas_h = 1080 * rows

        S(progress=60, message=f'Scaling to {canvas_w}x{canvas_h}...')
        img_scaled = img.resize((canvas_w, canvas_h), Image.LANCZOS)
        draw = ImageDraw.Draw(img_scaled)

        # Zone dividers
        zw = canvas_w // cols
        zh = canvas_h // rows
        for c in range(1, cols):
            draw.line([(c*zw, 0), (c*zw, canvas_h)], fill=(255,100,0), width=10)
        for r in range(1, rows):
            draw.line([(0, r*zh), (canvas_w, r*zh)], fill=(255,100,0), width=10)

        # Zone labels
        try:
            fnt = ImageFont.truetype('C:/Windows/Fonts/arialbd.ttf', 80)
        except:
            fnt = ImageFont.load_default()

        for i, lbl in enumerate(labels):
            c = i % cols; r = i // cols
            x = c*zw + 25; y = r*zh + 25
            draw.text((x+2, y+2), f'Zone {lbl}', fill=(0,0,0),    font=fnt)
            draw.text((x,   y),   f'Zone {lbl}', fill=(255,100,0), font=fnt)

        # Save full plan
        full_path = os.path.join(ZONE_DIR, 'full_floor_plan.png')
        img_scaled.save(full_path, 'PNG')

        # Save zone images
        for i, lbl in enumerate(labels):
            c = i % cols; r = i // cols
            crop = img_scaled.crop((c*zw, r*zh, c*zw+zw, r*zh+zh))
            crop = crop.resize((1920, 1080), Image.LANCZOS)
            crop.save(os.path.join(ZONE_DIR, f'zone_{lbl}.png'), 'PNG')
            S(progress=60+(i+1)*3, message=f'Zone {lbl} saved')
            log(f'Zone {lbl} saved')

        S(status='ready', progress=100,
          message=f'✓ Ready — {n} zone(s) · {meas["floor_width_ft"]}ft x {meas["floor_height_ft"]}ft',
          zones_ready=True)
        log('Processing complete!')

    except Exception as e:
        import traceback
        log(f'Process error: {e}')
        traceback.print_exc()
        S(status='error', message=str(e))


# ── PDF PROCESSING ─────────────────────────────────────────────────────
def process_pdf(path):
    try:
        S(status='processing', progress=5, message='Converting PDF...')
        img_path = None

        try:
            from pdf2image import convert_from_path
            pages = convert_from_path(path, dpi=200, first_page=1, last_page=1)
            if pages:
                img_path = os.path.join(UPLOAD_DIR, 'pdf_page.png')
                pages[0].save(img_path, 'PNG')
                log(f'PDF→PNG via pdf2image: {pages[0].size}')
        except ImportError:
            pass

        if not img_path:
            try:
                import fitz
                doc  = fitz.open(path)
                page = doc[0]
                pix  = page.get_pixmap(matrix=fitz.Matrix(2.5, 2.5))
                img_path = os.path.join(UPLOAD_DIR, 'pdf_page.png')
                pix.save(img_path)
                log(f'PDF→PNG via PyMuPDF: {pix.width}x{pix.height}')
            except ImportError:
                pass

        if not img_path:
            S(status='error', message='PDF conversion failed. Install: pip install pdf2image OR pip install PyMuPDF')
            return

        process_image(img_path)

    except Exception as e:
        log(f'PDF error: {e}')
        S(status='error', message=str(e))


# ── DXF PROCESSING ─────────────────────────────────────────────────────
def process_dxf(path):
    try:
        import ezdxf
        from PIL import Image, ImageDraw
        S(status='processing', progress=5, message='Parsing DXF...')
        doc = ezdxf.readfile(path)
        msp = doc.modelspace()
        all_e = list(msp)

        mx = my = float('inf')
        Mx = My = float('-inf')
        for e in all_e:
            try:
                t = e.dxftype(); pts = []
                if t == 'LINE':
                    pts = [(e.dxf.start.x, e.dxf.start.y), (e.dxf.end.x, e.dxf.end.y)]
                elif t == 'LWPOLYLINE':
                    pts = [(p[0], p[1]) for p in e.get_points()]
                elif t in ('CIRCLE', 'ARC'):
                    cx, cy, r = e.dxf.center.x, e.dxf.center.y, e.dxf.radius
                    pts = [(cx-r, cy-r), (cx+r, cy+r)]
                for x, y in pts:
                    if abs(x) < 1e9 and abs(y) < 1e9:
                        mx=min(mx,x); Mx=max(Mx,x); my=min(my,y); My=max(My,y)
            except: pass

        if mx == float('inf'):
            raise ValueError('No geometry found')

        dw = Mx-mx; dh = My-my
        CW, CH = 3840, 2160
        scale = min(CW*0.92/dw, CH*0.92/dh)
        ox = (CW - dw*scale)/2; oy = (CH - dh*scale)/2
        def px(x, y): return (int((x-mx)*scale+ox), int(CH-((y-my)*scale+oy)))

        img  = Image.new('RGB', (CW, CH), (8, 10, 18))
        draw = ImageDraw.Draw(img)
        for e in all_e:
            try:
                t = e.dxftype()
                if t == 'LINE':
                    draw.line([px(e.dxf.start.x,e.dxf.start.y),
                               px(e.dxf.end.x,e.dxf.end.y)], fill=(220,220,220), width=3)
                elif t == 'LWPOLYLINE':
                    pts = [px(p[0],p[1]) for p in e.get_points()]
                    if len(pts) >= 2: draw.line(pts, fill=(200,200,200), width=2)
            except: pass

        img_path = os.path.join(UPLOAD_DIR, 'rendered_dxf.png')
        img.save(img_path, 'PNG')
        process_image(img_path)

    except ImportError:
        S(status='error', message='pip install ezdxf')
    except Exception as e:
        log(f'DXF error: {e}')
        S(status='error', message=str(e))


# ── PROJECTOR DETECTION ────────────────────────────────────────────────
def detect_projectors_sys():
    try:
        cmd = r'''
Add-Type -AssemblyName System.Windows.Forms
$s=[System.Windows.Forms.Screen]::AllScreens
$s|ForEach-Object{[PSCustomObject]@{X=$_.Bounds.X;Y=$_.Bounds.Y;W=$_.Bounds.Width;H=$_.Bounds.Height;Primary=$_.Primary;Name=$_.DeviceName}}|ConvertTo-Json
'''
        out = subprocess.check_output(
            ['powershell', '-Command', cmd],
            stderr=subprocess.DEVNULL, timeout=5
        ).decode('utf-8', errors='ignore').strip()
        data = json.loads(out)
        if isinstance(data, dict): data = [data]
        data = sorted(data, key=lambda x: x.get('X', 0))
        projs = [s for s in data if not s.get('Primary', False)]
        S(projector_count=len(projs))
        log(f'Detected {len(projs)} projector(s)')
        return projs, data
    except Exception as e:
        log(f'Display detect error: {e}')
        return [], []


# ── DISPLAY ENGINE ─────────────────────────────────────────────────────
display_proc = None

def run_display(zones, assignments):
    """Launch display.py as a subprocess — reliable window creation on Windows."""
    global display_proc

    # Collect zone image paths
    image_paths = []
    for lbl in zones:
        found = False
        for p in [
            os.path.join(ZONE_DIR, f'zone_{lbl}_calibrated.png'),
            os.path.join(ZONE_DIR, f'zone_{lbl}.png'),
        ]:
            if os.path.exists(p):
                image_paths.append(p)
                log(f'Zone {lbl}: {os.path.basename(p)}')
                found = True
                break
        if not found:
            fp = os.path.join(ZONE_DIR, 'full_floor_plan.png')
            if os.path.exists(fp):
                image_paths.append(fp)
                log(f'Zone {lbl}: fallback to full plan')

    if not image_paths:
        log('ERROR: No zone images found!')
        S(projecting=False, display_running=False)
        return

    display_script = os.path.join(BASE_DIR, 'display.py')
    if not os.path.exists(display_script):
        log(f'ERROR: display.py not found at {display_script}')
        S(projecting=False, display_running=False)
        return

    cmd = [sys.executable, display_script] + image_paths
    log(f'Launching display: {" ".join(cmd)}')

    try:
        flags = subprocess.CREATE_NEW_CONSOLE if sys.platform == 'win32' else 0
        display_proc = subprocess.Popen(cmd, creationflags=flags)
        S(display_running=True, projecting=True, active_zones=zones)
        log(f'Display process PID: {display_proc.pid}')
        display_proc.wait()
        log('Display process ended')
    except Exception as e:
        log(f'Display launch error: {e}')
    finally:
        S(projecting=False, display_running=False, active_zones=[])


# ── API ROUTES ─────────────────────────────────────────────────────────

@app.route('/')
def index():
    return send_from_directory('../app', 'index.html')


@app.route('/api/upload', methods=['POST'])
def upload():
    if 'file' not in request.files:
        return jsonify({'error': 'No file'}), 400
    f    = request.files['file']
    name = f.filename
    ext  = os.path.splitext(name)[1].lower()
    if ext not in ('.pdf','.png','.jpg','.jpeg','.bmp','.dxf','.dwg'):
        return jsonify({'error': f'Unsupported: {ext}'}), 400
    path = os.path.join(UPLOAD_DIR, name)
    f.save(path)
    log(f'Uploaded: {name}')
    S(status='processing', progress=0, message='Starting...',
      zones_ready=False, file_name=name, file_path=path,
      measurements={}, floor_dims={})

    def run():
        if ext == '.pdf':                 process_pdf(path)
        elif ext in ('.dxf', '.dwg'):     process_dxf(path)
        else:                             process_image(path)

    threading.Thread(target=run, daemon=True).start()
    return jsonify({'ok': True, 'filename': name})


@app.route('/api/status')
def get_status():
    return jsonify({k: state[k] for k in state if k != 'file_path'})


@app.route('/api/zone/<lbl>')
def get_zone(lbl):
    lbl = lbl.upper()
    for p in [os.path.join(ZONE_DIR, f'zone_{lbl}_calibrated.png'),
              os.path.join(ZONE_DIR, f'zone_{lbl}.png')]:
        if os.path.exists(p):
            return send_file(p, mimetype='image/png')
    return jsonify({'error': 'Not ready'}), 404


@app.route('/api/full')
def get_full():
    p = os.path.join(ZONE_DIR, 'full_floor_plan.png')
    if os.path.exists(p):
        return send_file(p, mimetype='image/png')
    return jsonify({'error': 'Not ready'}), 404


@app.route('/api/measurements')
def get_measurements():
    return jsonify({
        'measurements': state['measurements'],
        'floor_dims':   state['floor_dims'],
        'unit':         config.get('unit', 'ft'),
    })


@app.route('/api/projectors', methods=['GET'])
def get_projectors():
    projs, all_screens = detect_projectors_sys()
    return jsonify({
        'detected':   len(projs),
        'total':      len(all_screens),
        'screens':    all_screens,
        'projectors': projs,
        'manual':     config.get('manual_projector_count', 0),
        'effective':  effective_n(),
    })


@app.route('/api/projectors/manual', methods=['POST'])
def set_manual():
    d = request.json or {}
    n = max(1, min(12, int(d.get('count', 1))))
    config['manual_projector_count'] = n
    save_cfg()
    cols, rows, labels = zone_layout(n)
    log(f'Manual projectors: {n} → {cols}x{rows}')

    # Re-process if file already loaded
    if state['zones_ready'] and state.get('file_path'):
        path = state['file_path']
        ext  = os.path.splitext(path)[1].lower()
        def rerun():
            if ext == '.pdf':             process_pdf(path)
            elif ext in ('.dxf','.dwg'): process_dxf(path)
            else:                         process_image(path)
        threading.Thread(target=rerun, daemon=True).start()

    return jsonify({
        'ok': True, 'count': n,
        'zone_layout': {'cols': cols, 'rows': rows, 'labels': labels}
    })


@app.route('/api/assignments', methods=['GET', 'POST'])
def assignments():
    if request.method == 'GET':
        return jsonify({'assignments': config['assignments']})
    d = request.json or {}
    for zone, info in d.get('assignments', {}).items():
        config['assignments'][zone.upper()] = {
            'display_x': int(info.get('display_x', 0)),
            'name':      str(info.get('name', f'Display {zone}')),
            'enabled':   bool(info.get('enabled', True)),
            'width':     int(info.get('width',  1366)),
            'height':    int(info.get('height',  768)),
        }
    save_cfg()
    return jsonify({'ok': True})


@app.route('/api/project', methods=['POST'])
def project():
    global display_proc
    d      = request.json or {}
    action = d.get('action', 'start')

    if action == 'start':
        if not state['zones_ready']:
            return jsonify({'error': 'Upload a floor plan first'}), 400

        zones = d.get('zones') or state['zone_layout'].get('labels', ['A'])

        # Stop existing
        if display_proc and display_proc.poll() is None:
            display_proc.terminate()
            time.sleep(0.3)

        threading.Thread(
            target=run_display,
            args=(zones, config['assignments']),
            daemon=True
        ).start()
        return jsonify({'ok': True, 'zones': zones})

    elif action == 'stop':
        if display_proc and display_proc.poll() is None:
            display_proc.terminate()
        S(projecting=False, display_running=False, active_zones=[])
        return jsonify({'ok': True})

    return jsonify({'error': 'Invalid action'}), 400


@app.route('/api/settings', methods=['GET', 'POST'])
def settings():
    if request.method == 'GET':
        return jsonify({k: config[k] for k in ('brightness', 'contrast', 'unit')})
    d = request.json or {}
    for k in ('brightness', 'contrast', 'unit'):
        if k in d: config[k] = d[k]
    save_cfg()
    return jsonify({'ok': True})


@app.route('/api/health')
def health():
    return jsonify({
        'ok':      True,
        'version': VERSION,
        'zones':   [f for f in os.listdir(ZONE_DIR) if f.endswith('.png')],
        'status':  state['status'],
    })


# ── MAIN ───────────────────────────────────────────────────────────────
if __name__ == '__main__':
    print('=' * 55)
    print(f'  NexCast Pro v{VERSION}')
    print(f'  Intelligent Floor Plan Projection System')
    print(f'  Open: http://localhost:5000')
    print('=' * 55)
    app.run(host='0.0.0.0', port=5000, debug=False, threaded=True)
