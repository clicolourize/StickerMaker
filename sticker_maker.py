import os
import re
import io
import sys
import json
import uuid
import socket
import atexit
import argparse
from pathlib import Path

from flask import Flask, render_template, request, send_file, send_from_directory, jsonify
from PIL import Image, ImageDraw, ImageFont
from ai_generator import generate as ai_generate, list_models as ai_list_models

try:
    from rembg import remove as _rembg_remove
    REMBG_AVAILABLE = True
except Exception:
    REMBG_AVAILABLE = False

app = Flask(__name__)

BASE_DIR = Path(__file__).parent
STICKERS_DIR = BASE_DIR / 'stickers'
STICKERS_DIR.mkdir(exist_ok=True)

CONFIG_DIR = Path.home() / '.config' / 'sticker-maker'
CONFIG_DIR.mkdir(parents=True, exist_ok=True)
CONFIG_FILE = CONFIG_DIR / 'config.json'


def load_config():
    cfg = {}

    if CONFIG_FILE.exists():
        try:
            cfg = json.loads(CONFIG_FILE.read_text())
        except Exception:
            pass

    env_hf = os.environ.get('HF_TOKEN', '').strip()
    env_r8 = os.environ.get('REPLICATE_API_KEY', '').strip()
    if env_hf:
        cfg['hf_token'] = env_hf
    if env_r8:
        cfg['r8_token'] = env_r8

    return cfg


def save_config(data):
    CONFIG_FILE.write_text(json.dumps(data, indent=2))
    return data

if os.name == 'nt':
    FONT_DIRS = [
        Path(os.environ.get('WINDIR', 'C:\\Windows')) / 'Fonts',
        Path(os.environ.get('LOCALAPPDATA', '')) / 'Microsoft' / 'Windows' / 'Fonts',
    ]
else:
    FONT_DIRS = [
        Path('/usr/share/fonts'),
        Path('/usr/local/share/fonts'),
        Path.home() / '.fonts',
        Path.home() / '.local/share/fonts',
    ]

FONT_CACHE = None


def discover_fonts():
    global FONT_CACHE
    if FONT_CACHE is not None:
        return FONT_CACHE

    seen = set()
    fonts = []

    for font_dir in FONT_DIRS:
        if not font_dir.exists():
            continue
        for ext in ('*.ttf', '*.otf'):
            for fp in sorted(font_dir.rglob(ext)):
                if any(p in fp.parts for p in ('.git', 'node_modules', 'cache')):
                    continue
                try:
                    f = ImageFont.truetype(str(fp), 40)
                    name = f.getname()[0] if f.getname() else fp.stem
                    key = name.lower().replace(' ', '')
                    if key not in seen:
                        seen.add(key)
                        fonts.append({'name': name, 'path': str(fp)})
                except Exception:
                    pass

    FONT_CACHE = sorted(fonts, key=lambda x: x['name'].lower())
    return FONT_CACHE


def get_best_font(preferred_name=None):
    fonts = discover_fonts()
    if not fonts:
        return None
    if preferred_name:
        for f in fonts:
            if f['name'].lower() == preferred_name.lower():
                return f['path']
        for f in fonts:
            if preferred_name.lower() in f['name'].lower():
                return f['path']
    for fav in ('Arial', 'Helvetica', 'Noto Sans', 'Open Sans', 'DejaVu Sans', 'Liberation Sans'):
        for f in fonts:
            if f['name'].lower() == fav.lower():
                return f['path']
    return fonts[0]['path']


def make_sticker(image_bytes, text='', font_path=None, font_hex='#ffffff', font_size=48, position='bottom', crop=None,
                 outline_color='auto', outline_width=2,
                 text_top='', text_middle='', text_bottom='', output_format='webp',
                 signal_mode=False, emoji='',
                 text_top_x=None, text_top_y=None,
                 text_middle_x=None, text_middle_y=None,
                 text_bottom_x=None, text_bottom_y=None):
    if signal_mode:
        output_format = 'png'
        if outline_width < 2:
            outline_width = 2

    img = Image.open(io.BytesIO(image_bytes))

    captions = []
    if text_top:
        captions.append((text_top, 'top', text_top_x, text_top_y))
    if text_middle:
        captions.append((text_middle, 'middle', text_middle_x, text_middle_y))
    if text_bottom:
        captions.append((text_bottom, 'bottom', text_bottom_x, text_bottom_y))
    if not captions and text:
        captions.append((text, position, None, None))

    signal_margin = signal_mode

    if getattr(img, 'is_animated', False):
        buf = _make_animated(img, captions, font_path, font_hex, font_size, crop,
                              outline_color, outline_width, output_format, signal_margin)
    else:
        buf = _make_single(img, captions, font_path, font_hex, font_size, crop,
                            outline_color, outline_width, output_format, signal_margin)
    return buf


def _process_single_frame(img, crop=None, target=512, signal_margin=False):
    if img.mode != 'RGBA':
        img = img.convert('RGBA')
    w, h = img.size

    if crop:
        cx, cy, cs = crop
        img = img.crop((cx, cy, cx + cs, cy + cs))
    elif w != h:
        size = min(w, h)
        left = (w - size) // 2
        top = (h - size) // 2
        if abs(w - h) > 2:
            img = img.crop((left, top, left + size, top + size))

    if crop:
        inner = target - (32 if signal_margin else 0)
        img = img.resize((inner, inner), Image.LANCZOS)
        if signal_margin:
            canvas = Image.new('RGBA', (target, target), (0, 0, 0, 0))
            x = (target - img.width) // 2
            y = (target - img.height) // 2
            canvas.paste(img, (x, y), img)
            return canvas
        return img

    max_dim = target - (32 if signal_margin else 20)
    img.thumbnail((max_dim, max_dim), Image.LANCZOS)

    canvas = Image.new('RGBA', (target, target), (0, 0, 0, 0))
    x = (target - img.width) // 2
    y = (target - img.height) // 2

    if img.mode == 'RGBA':
        canvas.paste(img, (x, y), img)
    else:
        canvas.paste(img, (x, y))
    return canvas


def _draw_text(canvas, text, font_path, font_hex, font_size, position,
               outline_color='auto', outline_width=0, custom_x=None, custom_y=None):
    draw = ImageDraw.Draw(canvas)
    target = canvas.width
    pad = 16
    max_w = target - pad * 2

    try:
        font = ImageFont.truetype(font_path, font_size) if font_path and os.path.exists(font_path) else ImageFont.load_default()
    except Exception:
        font = ImageFont.load_default()

    try:
        r, g, b = int(font_hex[1:3], 16), int(font_hex[3:5], 16), int(font_hex[5:7], 16)
    except Exception:
        r, g, b = 255, 255, 255

    lines = []
    for paragraph in text.split('\n'):
        words = paragraph.split()
        if not words:
            lines.append('')
            continue
        cur = words[0]
        for w in words[1:]:
            test = cur + ' ' + w
            tw = draw.textbbox((0, 0), test, font=font)[2]
            if tw <= max_w:
                cur = test
            else:
                lines.append(cur)
                cur = w
        lines.append(cur)

    line_height = draw.textbbox((0, 0), 'Ag', font=font)[3] + 4
    total_h = len(lines) * line_height

    if custom_y is not None:
        ty = custom_y
    elif position == 'top':
        ty = pad
    elif position == 'middle':
        ty = (target - total_h) // 2
    else:
        ty = target - total_h - pad

    if outline_width > 0:
        if outline_color == 'auto':
            luminance = (0.299 * r + 0.587 * g + 0.114 * b) / 255
            if luminance > 0.5:
                or_, og, ob = 0, 0, 0
            else:
                or_, og, ob = 255, 255, 255
        else:
            try:
                or_ = int(outline_color[1:3], 16)
                og = int(outline_color[3:5], 16)
                ob = int(outline_color[5:7], 16)
            except Exception:
                or_, og, ob = 0, 0, 0

    for line in lines:
        if not line:
            ty += line_height
            continue
        lw = draw.textbbox((0, 0), line, font=font)[2]
        if custom_x is not None:
            tx = custom_x - lw // 2
        else:
            tx = (target - lw) // 2
        if outline_width > 0:
            draw.text((tx, ty), line, font=font, fill=(r, g, b, 255),
                      stroke_width=outline_width, stroke_fill=(or_, og, ob, 255))
        else:
            shadow = (0, 0, 0, 160)
            draw.text((tx + 1, ty + 1), line, font=font, fill=shadow)
            draw.text((tx + 2, ty + 2), line, font=font, fill=shadow)
            draw.text((tx, ty), line, font=font, fill=(r, g, b, 255))
        ty += line_height


def _make_single(img, captions, font_path, font_hex, font_size, crop,
                 outline_color='auto', outline_width=2, output_format='webp', signal_margin=False):
    canvas = _process_single_frame(img, crop, signal_margin=signal_margin)
    for caption in captions:
        txt = caption[0]
        pos = caption[1]
        cx = caption[2] if len(caption) > 2 else None
        cy = caption[3] if len(caption) > 3 else None
        _draw_text(canvas, txt, font_path, font_hex, font_size, pos,
                   outline_color, outline_width, cx, cy)

    buf = io.BytesIO()
    if output_format == 'png':
        canvas.save(buf, 'PNG', optimize=True)
    else:
        canvas.save(buf, 'WEBP', lossless=True, quality=100, method=6)
    buf.seek(0)
    return buf


def _make_animated(img, captions, font_path, font_hex, font_size, crop,
                   outline_color='auto', outline_width=2, output_format='webp', signal_margin=False):
    frames = []
    durations = []
    loop = img.info.get('loop', 0)
    canvas_before = Image.new('RGBA', img.size, (0, 0, 0, 0))

    for i in range(img.n_frames):
        img.seek(i)
        duration = img.info.get('duration', 100)
        if duration < 20:
            duration = 100
        durations.append(duration)

        frame = img.copy()
        if frame.mode != 'RGBA':
            frame = frame.convert('RGBA')

        offset = img.info.get('offset', (0, 0))
        if frame.size != img.size or offset != (0, 0):
            full = Image.new('RGBA', img.size, (0, 0, 0, 0))
            full.paste(frame, offset)
            frame = full

        canvas = canvas_before.copy()
        canvas.paste(frame, (0, 0), frame)

        disposal = getattr(img, 'disposal_method', 0)
        if disposal == 2:
            canvas_before = Image.new('RGBA', img.size, (0, 0, 0, 0))
        elif disposal == 3:
            pass
        else:
            canvas_before = canvas

        processed = _process_single_frame(canvas, crop, signal_margin=signal_margin)
        for caption in captions:
            txt = caption[0]
            pos = caption[1]
            cx = caption[2] if len(caption) > 2 else None
            cy = caption[3] if len(caption) > 3 else None
            _draw_text(processed, txt, font_path, font_hex, font_size, pos,
                       outline_color, outline_width, cx, cy)
        frames.append(processed)

    buf = io.BytesIO()
    if output_format == 'png':
        frames[0].save(
            buf, 'PNG',
            save_all=True, append_images=frames[1:],
            duration=durations, loop=loop,
            optimize=True,
        )
    else:
        frames[0].save(
            buf, 'WEBP',
            save_all=True, append_images=frames[1:],
            duration=durations, loop=loop,
            lossless=True, quality=100, method=6,
        )
    buf.seek(0)
    return buf


def get_local_ip():
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(('10.255.255.255', 1))
            return s.getsockname()[0]
    except Exception:
        return '127.0.0.1'


def cleanup_old_stickers(max_age_hours=24):
    import time
    now = time.time()
    for f in STICKERS_DIR.iterdir():
        if f.is_file() and (now - f.stat().st_mtime) > max_age_hours * 3600:
            f.unlink(missing_ok=True)


@app.route('/')
def index():
    cleanup_old_stickers()
    fonts = discover_fonts()
    return render_template('index.html',
        fonts=fonts,
        local_ip=get_local_ip(),
        hf_models=ai_list_models('huggingface'),
        r8_models=ai_list_models('replicate'),
        rembg_available=REMBG_AVAILABLE,
        config_path=str(CONFIG_FILE),
    )


@app.route('/process', methods=['POST'])
def process():
    image_bytes = None

    if 'image' in request.files and request.files['image'].filename:
        file = request.files['image']
        image_bytes = file.read()
    elif request.form.get('image_url'):
        img_path = STICKERS_DIR / Path(request.form['image_url']).name
        if not img_path.exists():
            return jsonify({'ok': False, 'error': 'Image not found on server'}), 404
        image_bytes = img_path.read_bytes()

    if not image_bytes:
        return jsonify({'ok': False, 'error': 'No image provided'}), 400

    text = request.form.get('text', '').strip()
    text_top = request.form.get('text_top', '').strip()
    text_middle = request.form.get('text_middle', '').strip()
    text_bottom = request.form.get('text_bottom', '').strip()
    font_path = request.form.get('font_path', '') or None
    font_hex = request.form.get('font_color', '#ffffff').strip()
    font_size = int(request.form.get('font_size', 48))
    position = request.form.get('position', 'bottom')

    crop = None
    cx = request.form.get('crop_x', '').strip()
    cy = request.form.get('crop_y', '').strip()
    cs = request.form.get('crop_size', '').strip()
    if cx and cy and cs:
        crop = (int(cx), int(cy), int(cs))

    if not font_hex.startswith('#'):
        font_hex = '#' + font_hex
    if len(font_hex) == 4:
        font_hex = '#' + ''.join(c * 2 for c in font_hex[1:])
    elif len(font_hex) != 7:
        font_hex = '#ffffff'

    outline_width = int(request.form.get('outline_width', 2))
    outline_auto = request.form.get('outline_auto', 'true') == 'true'
    outline_color = request.form.get('outline_color', '').strip()
    if outline_auto or not outline_color:
        outline_color = 'auto'
    elif not outline_color.startswith('#'):
        outline_color = '#' + outline_color
    if len(outline_color) == 4:
        outline_color = '#' + ''.join(c * 2 for c in outline_color[1:])

    output_format = request.form.get('output_format', 'webp').strip().lower()
    if output_format not in ('webp', 'png'):
        output_format = 'webp'

    signal_mode = request.form.get('signal_mode', 'false').strip().lower() == 'true'
    emoji = request.form.get('emoji', '').strip()

    if signal_mode:
        output_format = 'png'

    def parse_xy(key):
        v = request.form.get(key, '').strip()
        return int(v) if v else None

    text_top_x = parse_xy('text_top_x')
    text_top_y = parse_xy('text_top_y')
    text_middle_x = parse_xy('text_middle_x')
    text_middle_y = parse_xy('text_middle_y')
    text_bottom_x = parse_xy('text_bottom_x')
    text_bottom_y = parse_xy('text_bottom_y')

    try:
        sticker_buf = make_sticker(image_bytes, text, font_path, font_hex, font_size, position, crop,
                                   outline_color, outline_width,
                                   text_top=text_top, text_middle=text_middle, text_bottom=text_bottom,
                                   output_format=output_format,
                                   signal_mode=signal_mode, emoji=emoji,
                                   text_top_x=text_top_x, text_top_y=text_top_y,
                                   text_middle_x=text_middle_x, text_middle_y=text_middle_y,
                                   text_bottom_x=text_bottom_x, text_bottom_y=text_bottom_y)
    except Exception as e:
        return jsonify({'ok': False, 'error': f'Failed to process image: {str(e)}'}), 500

    filename = f"{uuid.uuid4().hex}.{output_format}"
    filepath = STICKERS_DIR / filename
    with open(filepath, 'wb') as f:
        f.write(sticker_buf.getvalue())

    meta = {
        'emoji': emoji if signal_mode else '',
        'signal_mode': signal_mode,
        'text_top': text_top,
        'text_middle': text_middle,
        'text_bottom': text_bottom,
        'text_top_x': text_top_x,
        'text_top_y': text_top_y,
        'text_middle_x': text_middle_x,
        'text_middle_y': text_middle_y,
        'text_bottom_x': text_bottom_x,
        'text_bottom_y': text_bottom_y,
        'font_path': font_path or '',
        'font_color': font_hex,
        'font_size': font_size,
        'position': position,
        'outline_width': outline_width,
        'outline_color': outline_color,
        'output_format': output_format,
    }
    if emoji or text_top or text_middle or text_bottom:
        meta_path = STICKERS_DIR / f"{Path(filename).stem}.json"
        meta_path.write_text(json.dumps(meta))

    return jsonify({
        'ok': True,
        'filename': filename,
        'url': f"/sticker/{filename}",
        'download_url': f"/download/{filename}",
        'emoji': emoji if signal_mode else '',
    })


@app.route('/batch', methods=['POST'])
def batch_process():
    files = request.files.getlist('images')
    if not files or all(f.filename == '' for f in files):
        return jsonify({'ok': False, 'error': 'No images provided'}), 400

    text_top = request.form.get('text_top', '').strip()
    text_middle = request.form.get('text_middle', '').strip()
    text_bottom = request.form.get('text_bottom', '').strip()
    font_path = request.form.get('font_path', '') or None
    font_hex = request.form.get('font_color', '#ffffff').strip()
    font_size = int(request.form.get('font_size', 48))
    position = request.form.get('position', 'bottom')

    outline_width = int(request.form.get('outline_width', 2))
    outline_auto = request.form.get('outline_auto', 'true') == 'true'
    outline_color = request.form.get('outline_color', '').strip()
    if outline_auto or not outline_color:
        outline_color = 'auto'
    elif not outline_color.startswith('#'):
        outline_color = '#' + outline_color
    if len(outline_color) == 4:
        outline_color = '#' + ''.join(c * 2 for c in outline_color[1:])

    output_format = request.form.get('output_format', 'webp').strip().lower()
    if output_format not in ('webp', 'png'):
        output_format = 'webp'

    signal_mode = request.form.get('signal_mode', 'false').strip().lower() == 'true'
    emoji = request.form.get('emoji', '').strip()

    if not font_hex.startswith('#'):
        font_hex = '#' + font_hex
    if len(font_hex) == 4:
        font_hex = '#' + ''.join(c * 2 for c in font_hex[1:])
    elif len(font_hex) != 7:
        font_hex = '#ffffff'

    if signal_mode:
        output_format = 'png'

    results = []
    for file in files:
        if not file.filename:
            continue
        try:
            image_bytes = file.read()
            sticker_buf = make_sticker(
                image_bytes, text='', font_path=font_path, font_hex=font_hex,
                font_size=font_size, position=position,
                outline_color=outline_color, outline_width=outline_width,
                text_top=text_top, text_middle=text_middle, text_bottom=text_bottom,
                output_format=output_format,
                signal_mode=signal_mode, emoji=emoji,
            )
            filename = f"{uuid.uuid4().hex}.{output_format}"
            filepath = STICKERS_DIR / filename
            filepath.write_bytes(sticker_buf.getvalue())
            meta = {
                'emoji': emoji if signal_mode else '',
                'signal_mode': signal_mode,
                'text_top': text_top,
                'text_middle': text_middle,
                'text_bottom': text_bottom,
                'font_path': font_path or '',
                'font_color': font_hex,
                'font_size': font_size,
                'position': position,
                'outline_width': outline_width,
                'outline_color': outline_color,
                'output_format': output_format,
            }
            if emoji or text_top or text_middle or text_bottom:
                meta_path = STICKERS_DIR / f"{Path(filename).stem}.json"
                meta_path.write_text(json.dumps(meta))
            results.append({
                'ok': True,
                'original': file.filename,
                'filename': filename,
                'url': f"/sticker/{filename}",
                'download_url': f"/download/{filename}",
                'emoji': emoji if signal_mode else '',
            })
        except Exception as e:
            results.append({
                'ok': False,
                'original': file.filename,
                'error': str(e),
            })

    return jsonify({'ok': True, 'results': results})


@app.route('/batch-zip', methods=['POST'])
def batch_zip():
    import zipfile
    filenames = request.get_json(force=True) or []
    if not filenames:
        return jsonify({'ok': False, 'error': 'No filenames provided'}), 400

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as zf:
        for name in filenames:
            sanitized = re.sub(r'[^a-zA-Z0-9._-]', '_', name)
            fp = STICKERS_DIR / name
            if fp.exists():
                zf.write(fp, sanitized)
    buf.seek(0)
    return send_file(buf, mimetype='application/zip', as_attachment=True, download_name='stickers.zip')


@app.route('/remove-bg', methods=['POST'])
def remove_bg():
    if not REMBG_AVAILABLE:
        return jsonify({'ok': False, 'error': 'Background removal not available on this device'}), 400

    image_bytes = None
    if 'image' in request.files and request.files['image'].filename:
        image_bytes = request.files['image'].read()
    elif request.form.get('image_url'):
        img_path = STICKERS_DIR / Path(request.form['image_url']).name
        if not img_path.exists():
            return jsonify({'ok': False, 'error': 'Image not found on server'}), 404
        image_bytes = img_path.read_bytes()

    if not image_bytes:
        return jsonify({'ok': False, 'error': 'No image provided'}), 400

    try:
        result_bytes = _rembg_remove(image_bytes)
    except Exception as e:
        return jsonify({'ok': False, 'error': f'Background removal failed: {str(e)}'}), 500

    filename = f"nobg_{uuid.uuid4().hex}.png"
    filepath = STICKERS_DIR / filename
    filepath.write_bytes(result_bytes)

    return jsonify({
        'ok': True,
        'filename': filename,
        'url': f"/sticker/{filename}",
    })


@app.route('/sticker/<filename>')
def serve_sticker(filename):
    if not re.match(r'^[^/\\]+\.(webp|png)$', filename):
        return 'Invalid filename', 404
    mimetype = 'image/png' if filename.endswith('.png') else 'image/webp'
    return send_from_directory(STICKERS_DIR, filename, mimetype=mimetype)


@app.route('/download/<filename>')
def download_sticker(filename):
    if not re.match(r'^[^/\\]+\.(webp|png)$', filename):
        return 'Invalid filename', 404
    mimetype = 'image/png' if filename.endswith('.png') else 'image/webp'
    download_name = f'sticker.{filename.rsplit(".", 1)[-1]}'
    return send_from_directory(STICKERS_DIR, filename, mimetype=mimetype, as_attachment=True, download_name=download_name)


@app.route('/fonts')
def list_fonts():
    return jsonify(discover_fonts())


@app.route('/gallery')
def gallery():
    valid_re = re.compile(r'^[^/\\]+\.(webp|png)$')
    stickers = []
    for f in sorted(STICKERS_DIR.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
        if not valid_re.match(f.name):
            continue
        meta = None
        meta_path = f.with_suffix('.json')
        if meta_path.exists():
            try:
                meta = json.loads(meta_path.read_text())
            except Exception:
                pass
        stickers.append({
            'filename': f.name,
            'url': f"/sticker/{f.name}",
            'download_url': f"/download/{f.name}",
            'size': f.stat().st_size,
            'mtime': f.stat().st_mtime,
            'emoji': (meta or {}).get('emoji', ''),
            'signal_mode': (meta or {}).get('signal_mode', False),
            'meta': meta,
        })
    return jsonify({'ok': True, 'stickers': stickers})


@app.route('/clear-gallery', methods=['POST'])
def clear_gallery():
    count = 0
    for f in STICKERS_DIR.iterdir():
        if f.suffix in ('.webp', '.png', '.json') and f.is_file():
            f.unlink()
            count += 1
    return jsonify({'ok': True, 'deleted': count})


@app.route('/config', methods=['GET', 'POST'])
def handle_config():
    if request.method == 'POST':
        data = request.get_json(force=True) or {}
        allowed = {'hf_token', 'r8_token'}
        clean = {k: v.strip() for k, v in data.items() if k in allowed and v.strip()}
        save_config(clean)
        return jsonify({'ok': True, 'configured': list(clean.keys())})
    cfg = load_config()
    return jsonify({
        'hf_token': bool(cfg.get('hf_token')),
        'r8_token': bool(cfg.get('r8_token')),
        'hf_models': ai_list_models('huggingface'),
        'r8_models': ai_list_models('replicate'),
        'config_path': str(CONFIG_FILE),
    })


@app.route('/generate', methods=['POST'])
def generate():
    data = request.get_json(force=True) or {}
    prompt = data.get('prompt', '').strip()
    if not prompt:
        return jsonify({'ok': False, 'error': 'Prompt is required'}), 400

    provider = data.get('provider', 'huggingface')
    model_key = data.get('model')
    cfg = load_config()

    if provider == 'huggingface':
        api_key = data.get('api_key') or cfg.get('hf_token')
    elif provider == 'replicate':
        api_key = data.get('api_key') or cfg.get('r8_token')
    else:
        return jsonify({'ok': False, 'error': f'Unknown provider: {provider}'}), 400

    if not api_key:
        return jsonify({'ok': False, 'error': f'API key required for {provider}. Configure it in Settings.'}), 400

    negative = data.get('negative', 'blurry, low quality, distorted, ugly, bad anatomy')
    guidance = float(data.get('guidance', 7.5))
    steps = int(data.get('steps', 20))

    try:
        img = ai_generate(
            prompt, provider=provider, api_key=api_key, model_key=model_key,
            negative=negative, guidance=guidance, steps=steps,
        )
    except Exception as e:
        err = str(e)
        if 'DNS' in err or 'Failed to resolve' in err or 'NameResolution' in err:
            err += ' — Tip: try Replicate as your provider (faster, no DNS issues), or check your network.'
        return jsonify({'ok': False, 'error': f'Generation failed: {err}'}), 500

    buf = io.BytesIO()
    img.save(buf, 'PNG')
    buf.seek(0)

    filename = f"ai_{uuid.uuid4().hex}.png"
    filepath = STICKERS_DIR / filename
    filepath.write_bytes(buf.getvalue())

    return jsonify({
        'ok': True,
        'filename': filename,
        'url': f"/sticker/{filename}",
    })


def cli_mode(args):
    image_path = Path(args.image)
    if not image_path.exists():
        print(f'Error: image not found: {image_path}')
        sys.exit(1)

    image_bytes = image_path.read_bytes()

    font_path = None
    if args.font:
        fonts = discover_fonts()
        for f in fonts:
            if f['name'].lower() == args.font.lower():
                font_path = f['path']
                break
        if not font_path:
            for f in fonts:
                if args.font.lower() in f['name'].lower():
                    font_path = f['path']
                    break
        if not font_path and Path(args.font).exists():
            font_path = args.font
        if not font_path:
            print(f'Warning: font "{args.font}" not found, using default')

    fmt = getattr(args, 'format', 'webp') or 'webp'
    signal_mode = getattr(args, 'signal_mode', False)
    emoji = getattr(args, 'emoji', '') or ''
    print(f'  Creating sticker from: {image_path.name}')
    if args.text:
        print(f'  Text: "{args.text}"')
    if signal_mode:
        print(f'  Signal mode: ON (16px margin, forced outline)')
    if emoji:
        print(f'  Emoji: {emoji}')
    print(f'  Format: {fmt.upper()}')
    print(f'  Output: {args.output}')

    outline_color = 'auto'
    if hasattr(args, 'outline_color') and args.outline_color:
        outline_color = args.outline_color

    buf = make_sticker(
        image_bytes, text=args.text or '',
        font_path=font_path, font_hex=args.color,
        font_size=args.size, position=args.position,
        outline_color=outline_color,
        outline_width=getattr(args, 'outline_width', 2),
        text_top=getattr(args, 'text_top', '') or '',
        text_middle=getattr(args, 'text_middle', '') or '',
        text_bottom=getattr(args, 'text_bottom', '') or '',
        output_format=fmt,
        signal_mode=signal_mode, emoji=emoji,
    )

    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_bytes(buf.getvalue())

    print(f'  \033[32mDone!\033[0m Sticker saved to {output_path.resolve()}')
    print(f'  Size: {output_path.stat().st_size / 1024:.1f} KB')


def web_mode(port, pidfile=None):
    if pidfile:
        Path(pidfile).write_text(str(os.getpid()))
        atexit.register(lambda: Path(pidfile).unlink(missing_ok=True))

    print()
    print('  \033[1mSticker Maker\033[0m')
    print('  \033[2m━━━━━━━━━━━━━━━━━━━━━━━━━━━━━\033[0m')
    print(f'  Local:   \033[36mhttp://127.0.0.1:{port}\033[0m')
    print(f'  Network: \033[36mhttp://{get_local_ip()}:{port}\033[0m')
    print()
    print(f'  Open on your phone to create stickers')
    print(f'  and save them directly to WhatsApp!')
    print()
    app.run(host='0.0.0.0', port=port, debug=True, use_reloader=False)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(
        description='Sticker Maker — Convert images to stickers (512x512, WebP for WhatsApp, PNG for Telegram/Signal)',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            'Examples:\n'
            '  %(prog)s                         Start the web UI\n'
            '  %(prog)s --cli photo.jpg         Convert a single image\n'
            '  %(prog)s --cli photo.jpg --text "Hello" --color "#FFD700"\n'
            '  %(prog)s --cli photo.jpg --font Arial --size 60 --position top\n'
            '  %(prog)s --list-fonts            List all available fonts\n'
        )
    )
    parser.add_argument('--cli', nargs='?', const=None, default=False,
                        help='CLI mode: process an image file')
    parser.add_argument('--text', default='', help='Caption text (bottom by default)')
    parser.add_argument('--text-top', default='', help='Top caption text')
    parser.add_argument('--text-middle', default='', help='Center caption text')
    parser.add_argument('--text-bottom', default='', help='Bottom caption text')
    parser.add_argument('--font', default='', help='Font name or path')
    parser.add_argument('--color', default='#ffffff', help='Text color (hex, e.g. #FFD700)')
    parser.add_argument('--size', type=int, default=48, help='Font size (24-96)')
    parser.add_argument('--position', default='bottom', choices=['top', 'middle', 'bottom'],
                        help='Text position on sticker')
    parser.add_argument('--outline-width', type=int, default=2, help='Outline thickness in pixels (0-10)')
    parser.add_argument('--outline-color', default='auto', help='Outline color (hex e.g. #000000, or "auto" for automatic opposite)')
    parser.add_argument('--format', default='webp', choices=['webp', 'png'],
                        help='Output format: webp (WhatsApp) or png (Telegram/Signal)')
    parser.add_argument('--signal-mode', action='store_true', help='Signal-compatible mode: 16px margin, forced outline, PNG format')
    parser.add_argument('--emoji', default='', help='Emoji for Signal sticker assignment (e.g. 😀👍)')
    parser.add_argument('--output', default='', help='Output file path (default: sticker_<name>.<format>)')
    parser.add_argument('--port', type=int, default=5000, help='Web UI port')
    parser.add_argument('--pidfile', default='', help='File to write server PID to (for service management)')
    parser.add_argument('--list-fonts', action='store_true', help='List all available fonts and exit')

    args, extra = parser.parse_known_args()

    if args.list_fonts:
        fonts = discover_fonts()
        print(f'\n  Available fonts ({len(fonts)}):\n')
        for f in fonts:
            print(f'    {f["name"]}')
        print()
        sys.exit(0)

    if args.cli is not False:
        image = args.cli or (extra[0] if extra else None)
        if not image:
            parser.print_help()
            print('\nError: --cli requires an image path')
            sys.exit(1)
        fmt = args.format or 'webp'
        output = args.output or f'sticker_{Path(image).stem}.{fmt}'
        args.image = image
        args.output = output
        cli_mode(args)
    else:
        web_mode(args.port, pidfile=args.pidfile or None)
