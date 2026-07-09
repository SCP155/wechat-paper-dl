import sys, os, re, urllib.request, urllib.error
from html.parser import HTMLParser

class WeChatImageParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.in_content = False
        self.images = []
        self._depth = 0

    def handle_starttag(self, tag, attrs):
        attrs_dict = dict(attrs)
        if tag == 'div' and attrs_dict.get('id') == 'js_content':
            self.in_content = True
            self._depth = 1
        elif self.in_content:
            if tag == 'img':
                src = attrs_dict.get('data-src') or attrs_dict.get('src')
                if src and 'mmbiz.qpic.cn' in src:
                    self.images.append(src)
            self._depth += 1

    def handle_endtag(self, tag):
        if self.in_content:
            self._depth -= 1
            if self._depth == 0:
                self.in_content = False

def fetch_html(url, timeout=30):
    req = urllib.request.Request(
        url,
        headers={
            'User-Agent': 'Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36'
        }
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode('utf-8', errors='replace')

def download_image(url, save_path, timeout=30):
    req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = resp.read()
    with open(save_path, 'wb') as f:
        f.write(data)
    return len(data)

def make_pdf(image_dir, pdf_path, images_per_page=2):
    from PIL import Image
    files = sorted(
        [f for f in os.listdir(image_dir) if f.lower().endswith(('.jpg', '.jpeg', '.png', '.webp'))],
        key=lambda x: int(re.search(r'\d+', x).group())
    )
    if not files:
        print('No images found for PDF generation')
        return

    PW, PH = 2339, 1654
    M, gap = 30, 20
    half_w = (PW - 2 * M - gap) // 2

    scaled = []
    for f in files:
        img = Image.open(os.path.join(image_dir, f)).convert('RGB')
        r = min(half_w / img.width, (PH - 2 * M) / img.height)
        nw = int(img.width * r)
        nh = int(img.height * r)
        if nh > PW:
            r2 = PW / nh
            nw = int(nw * r2)
            nh = PW
        scaled.append(img.resize((nw, nh), Image.LANCZOS))

    pages = []
    for i in range(0, len(scaled), images_per_page):
        canvas = Image.new('RGB', (PW, PH), (255, 255, 255))
        for j, img in enumerate(scaled[i:i + images_per_page]):
            if j == 0:
                x = M
            else:
                x = PW - M - img.width
            y = (PH - img.height) // 2
            canvas.paste(img, (x, y))
        pages.append(canvas)

    pages[0].save(pdf_path, save_all=True, append_images=pages[1:], format='PDF')
    print(f'PDF saved: {pdf_path} ({len(pages)} pages)')

def main():
    args = sys.argv[1:]
    if not args:
        print('Usage: python wechat_paper_dl.py <url> [--output-dir DIR] [--pdf] [--pdf-name NAME]')
        sys.exit(1)

    url = args[0]
    output_dir = 'images'
    gen_pdf = False
    pdf_name = 'output.pdf'

    i = 1
    while i < len(args):
        if args[i] == '--output-dir' and i + 1 < len(args):
            output_dir = args[i + 1]
            i += 2
        elif args[i] == '--pdf':
            gen_pdf = True
            i += 1
        elif args[i] == '--pdf-name' and i + 1 < len(args):
            pdf_name = args[i + 1]
            i += 2
        else:
            i += 1

    os.makedirs(output_dir, exist_ok=True)

    print('Fetching article...')
    html = fetch_html(url)

    print('Parsing images...')
    parser = WeChatImageParser()
    parser.feed(html)

    if not parser.images:
        print('No images found')
        sys.exit(1)

    print(f'Found {len(parser.images)} images')

    for idx, img_url in enumerate(parser.images, 1):
        ext = img_url.split('wx_fmt=')[-1].split('&')[0] if 'wx_fmt=' in img_url else 'jpg'
        save_path = os.path.join(output_dir, f'{idx}.{ext}')
        size = download_image(img_url, save_path)
        print(f'  [{idx}/{len(parser.images)}] {save_path} ({size / 1024:.0f} KB)')

    if gen_pdf:
        pdf_path = os.path.join(output_dir, pdf_name) if os.path.dirname(pdf_name) == '' else pdf_name
        make_pdf(output_dir, pdf_path)

    print('Done')

if __name__ == '__main__':
    main()
