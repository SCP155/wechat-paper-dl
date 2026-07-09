import os, sys, uuid, re
from flask import Flask, request, jsonify, send_from_directory, render_template

sys.path.insert(0, os.path.dirname(__file__))
from wechat_paper_dl import fetch_html, WeChatImageParser, download_image as dl_img

app = Flask(__name__)

BASE = os.path.dirname(os.path.abspath(__file__))
TEMP_IMG = os.path.join(BASE, 'temp_images')
DOWNLOADS = os.path.join(BASE, 'downloads')
os.makedirs(TEMP_IMG, exist_ok=True)
os.makedirs(DOWNLOADS, exist_ok=True)

session_images = {}
session_files = {}

def ext_from_url(url):
    if 'wx_fmt=' in url:
        return url.split('wx_fmt=')[-1].split('&')[0]
    return 'jpg'


@app.route('/')
def index():
    return render_template('index.html')


@app.route('/api/fetch', methods=['POST'])
def api_fetch():
    data = request.get_json()
    url = data.get('url', '').strip()
    if not url:
        return jsonify({'error': 'URL is required'}), 400

    sid = str(uuid.uuid4())
    session_dir = os.path.join(TEMP_IMG, sid)
    os.makedirs(session_dir, exist_ok=True)

    try:
        html = fetch_html(url)
    except Exception as e:
        return jsonify({'error': f'Failed to fetch article: {str(e)}'}), 400

    parser = WeChatImageParser()
    parser.feed(html)

    if not parser.images:
        return jsonify({'error': 'No images found in article'}), 400

    images_info = []
    for idx, img_url in enumerate(parser.images, 1):
        ext = ext_from_url(img_url)
        fname = f'{idx}.{ext}'
        fpath = os.path.join(session_dir, fname)
        try:
            size = dl_img(img_url, fpath)
            images_info.append({
                'id': f'{sid}/{idx}',
                'filename': fname,
                'size': size,
                'thumb': f'/api/images/{sid}/{idx}.{ext}',
                'original': img_url,
            })
        except Exception as e:
            continue

    if not images_info:
        return jsonify({'error': 'Failed to download any images'}), 400

    session_images[sid] = {
        'dir': session_dir,
        'images': images_info,
    }

    return jsonify({'session_id': sid, 'images': images_info})


@app.route('/api/images/<sid>/<filename>')
def serve_image(sid, filename):
    return send_from_directory(os.path.join(TEMP_IMG, sid), filename)


@app.route('/api/generate', methods=['POST'])
def api_generate():
    data = request.get_json()
    sid = data.get('session_id', '')
    selected = data.get('selected', [])
    fmt = data.get('format', 'pdf')
    per_page = data.get('per_page', 2)
    custom_name = data.get('custom_name', '')

    if sid not in session_images:
        return jsonify({'error': 'Session not found'}), 400

    session = session_images[sid]
    imgs = [img for img in session['images'] if img['filename'] in selected]
    if not imgs:
        return jsonify({'error': 'No images selected'}), 400

    file_id = str(uuid.uuid4())[:8]
    ext = fmt

    if custom_name:
        safe = re.sub(r'[\\/:*?"<>|]', '', custom_name).strip()[:60]
        if safe:
            out_name = f'{safe}.{ext}'
        else:
            out_name = f'{file_id}.{ext}'
    else:
        out_name = f'{file_id}.{ext}'

    out_path = os.path.join(DOWNLOADS, out_name)

    try:
        if fmt == 'pdf':
            _gen_pdf(imgs, out_path, per_page, session['dir'])
        elif fmt == 'docx':
            _gen_docx(imgs, out_path, per_page, session['dir'])
        else:
            return jsonify({'error': 'Unsupported format'}), 400
    except Exception as e:
        return jsonify({'error': f'Generation failed: {str(e)}'}), 500

    size = os.path.getsize(out_path)
    session_files[file_id] = out_path

    return jsonify({
        'file_id': file_id,
        'filename': out_name,
        'size': size,
        'download_url': f'/api/download/{out_name}',
    })


@app.route('/api/download/<filename>')
def api_download(filename):
    return send_from_directory(DOWNLOADS, filename, as_attachment=True)


@app.route('/api/clear', methods=['POST'])
def api_clear():
    data = request.get_json()
    file_id = data.get('file_id', '')
    if file_id in session_files:
        try:
            os.remove(session_files[file_id])
        except:
            pass
        del session_files[file_id]
        return jsonify({'ok': True})
    return jsonify({'error': 'File not found'}), 404


def _gen_pdf(imgs, out_path, per_page, img_dir):
    from PIL import Image

    PW, PH = (2339, 1654)
    M, gap = 30, 20
    half_w = (PW - 2 * M - gap) // 2

    scaled = []
    for img_info in imgs:
        fpath = os.path.join(img_dir, img_info['filename'])
        img = Image.open(fpath).convert('RGB')
        if per_page == 1:
            r = min((PW - 2 * M) / img.width, (PH - 2 * M) / img.height)
        else:
            r = min(half_w / img.width, (PH - 2 * M) / img.height)
        nw = int(img.width * r)
        nh = int(img.height * r)
        if nh > PW:
            r2 = PW / nh
            nw = int(nw * r2)
            nh = PW
        scaled.append(img.resize((nw, nh), Image.LANCZOS))

    pages = []
    if per_page == 1:
        for img in scaled:
            canvas = Image.new('RGB', (PW, PH), (255, 255, 255))
            x = (PW - img.width) // 2
            y = (PH - img.height) // 2
            canvas.paste(img, (x, y))
            pages.append(canvas)
    else:
        for i in range(0, len(scaled), per_page):
            canvas = Image.new('RGB', (PW, PH), (255, 255, 255))
            for j, img in enumerate(scaled[i:i + per_page]):
                x = M if j == 0 else PW - M - img.width
                y = (PH - img.height) // 2
                canvas.paste(img, (x, y))
            pages.append(canvas)

    pages[0].save(out_path, save_all=True, append_images=pages[1:], format='PDF')


def _gen_docx(imgs, out_path, per_page, img_dir):
    from docx import Document
    from docx.shared import Inches, Cm, Emu
    from docx.enum.section import WD_ORIENT
    from PIL import Image as PILImage
    import io

    doc = Document()

    section = doc.sections[0]
    margin = Cm(1.27)

    if per_page == 1:
        section.page_height = Cm(29.7)
        section.page_width = Cm(21.0)
        section.orientation = WD_ORIENT.PORTRAIT
        avail_w = 21.0 - 2 * 1.27
    else:
        section.page_height = Cm(21.0)
        section.page_width = Cm(29.7)
        section.orientation = WD_ORIENT.LANDSCAPE
        avail_w = 29.7 - 2 * 1.27

    section.top_margin = margin
    section.bottom_margin = margin
    section.left_margin = margin
    section.right_margin = margin

    avail_w_emu = int(avail_w / 2.54 * 914400)

    for idx, img_info in enumerate(imgs):
        fpath = os.path.join(img_dir, img_info['filename'])
        pil_img = PILImage.open(fpath)

        if per_page == 1:
            w = avail_w_emu
            pix_w = pil_img.width
            pix_h = pil_img.height
            r = avail_w_emu / (pix_w * 914400 / 72)
            h = int(pix_h * 914400 / 72 * r)
        else:
            half_w_emu = (avail_w_emu - 91440) // 2
            w = half_w_emu
            pix_w = pil_img.width
            pix_h = pil_img.height
            r = half_w_emu / (pix_w * 914400 / 72)
            h = int(pix_h * 914400 / 72 * r)

        if h > int(22 * 914400):
            r2 = (22 * 914400) / h
            w = int(w * r2)
            h = int(22 * 914400)

        buf = io.BytesIO()
        pil_img.save(buf, format='PNG')
        buf.seek(0)

        if per_page == 2 and idx % 2 == 1:
            last_para = doc.paragraphs[-1] if doc.paragraphs else None
            if last_para:
                run = last_para.add_run()
                run.add_picture(buf, width=w)
                run.add_text('    ')
        else:
            p = doc.add_paragraph()
            p.paragraph_format.space_before = Cm(0)
            p.paragraph_format.space_after = Cm(0)
            run = p.add_run()
            run.add_picture(buf, width=w)

        if idx != len(imgs) - 1:
            doc.add_page_break()

        buf.close()

    doc.save(out_path)


if __name__ == '__main__':
    host = '0.0.0.0'
    port = 5000
    print(f' * Running on http://{host}:{port}')
    print(f' * Open on mobile: http://<your-ip>:{port}')
    app.run(host=host, port=port, debug=True)
