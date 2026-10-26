"""제품 이미지 수집기. Rebrickable API가 알려준 공식 이미지 URL을 먼저 쓰고, 없으면 Brickset 이미지 서버를 시도한다.

제품 페이지 HTML을 읽는 스크래핑은 하지 않는다. 이미지 URL은 scripts/collect_rebrickable.py가 만든 data/rebrickable.db에서 읽는다.
"""
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.parse import quote
from urllib.request import Request, urlopen
import json
import sqlite3
import re
import sys
import hashlib

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / 'data'
IMAGE_DIR = DATA_DIR / 'images'
REBRICKABLE_DB = DATA_DIR / 'rebrickable.db'
PLACEHOLDER = '/images/placeholder.svg'
TIMEOUT = 15
GENERIC_IMAGE_SHA256 = {
    # Brickset's fallback logo returned with HTTP 200 for unavailable sets.
    'f2e021b4d10a6b98be8bbe66f3b20bfcdc25e93dbe8cfcdedd0a0486f8b5d099',
}

def valid_image_bytes(data, content_type=''):
    signatures = (b'\xff\xd8\xff', b'\x89PNG\r\n\x1a\n', b'GIF8', b'RIFF')
    return len(data) > 500 and ('image/' in content_type.lower() or data.startswith(signatures))

def valid_image_file(path):
    try:
        data = path.read_bytes()
        return valid_image_bytes(data, 'image/jpeg')
    except OSError:
        return False

def image_dimensions(data):
    """Return (width, height) for common image formats without extra packages."""
    if data.startswith(b'\x89PNG') and len(data) >= 24:
        return int.from_bytes(data[16:20], 'big'), int.from_bytes(data[20:24], 'big')
    if data.startswith((b'GIF87a', b'GIF89a')) and len(data) >= 10:
        return int.from_bytes(data[6:8], 'little'), int.from_bytes(data[8:10], 'little')
    if data.startswith(b'\xff\xd8'):
        index = 2
        while index + 9 < len(data):
            if data[index] != 0xff:
                index += 1
                continue
            marker = data[index + 1]
            index += 2
            if marker in (0xd8, 0xd9):
                continue
            if index + 2 > len(data):
                break
            length = int.from_bytes(data[index:index + 2], 'big')
            if marker in set(range(0xc0, 0xc4)) | set(range(0xc5, 0xc8)) | set(range(0xc9, 0xcc)) | set(range(0xcd, 0xd0)):
                if index + 7 <= len(data):
                    return int.from_bytes(data[index + 3:index + 5], 'big'), int.from_bytes(data[index + 5:index + 7], 'big')
            index += max(length, 2)
    return None

def high_quality_bytes(data):
    dimensions = image_dimensions(data)
    return bool(dimensions and min(dimensions) >= 200)

def high_quality_file(path):
    try:
        return high_quality_bytes(path.read_bytes())
    except OSError:
        return False

def generic_image(data):
    return hashlib.sha256(data).hexdigest() in GENERIC_IMAGE_SHA256

def safe_name(number):
    return re.sub(r'[^A-Za-z0-9_-]+', '_', number) + '.jpg'

def fetch(url, image_only=True):
    request = Request(url, headers={'User-Agent': 'LEGO-Catalog-Image-Collector/1.0'})
    with urlopen(request, timeout=TIMEOUT) as response:
        data = response.read()
        content_type = response.headers.get('Content-Type', '')
        if response.status != 200 or len(data) < 100 or (image_only and not valid_image_bytes(data, content_type)):
            raise ValueError('not an image')
        return data

def collect(item, rebrickable_images):
    number = item['number']
    filename = safe_name(number)
    target = IMAGE_DIR / filename
    existing_data = target.read_bytes() if target.exists() else None
    usable = bool(existing_data and valid_image_bytes(existing_data, 'image/jpeg') and not generic_image(existing_data))
    needs_upgrade = usable and not high_quality_bytes(existing_data)
    if usable and not needs_upgrade:
        return number, f'/images/{filename}', 'cached'
    candidates = [url for url in (
        rebrickable_images.get(number),
        f'https://images.brickset.com/sets/images/{quote(number)}.jpg',
    ) if url]
    for url in candidates:
        try:
            data = fetch(url)
            if generic_image(data):
                raise ValueError('generic fallback image')
            if needs_upgrade and not high_quality_bytes(data):
                continue
            target.write_bytes(data)
            return number, f'/images/{filename}', image_source_from_url(url)
        except Exception:
            pass
    if needs_upgrade:
        return number, f'/images/{filename}', 'lowres_kept'
    return number, PLACEHOLDER, 'placeholder'

def image_source_from_url(url):
    value = str(url).lower()
    if 'rebrickable.com' in value:
        return 'rebrickable'
    if 'bricklink.com' in value or 'img.bricklink.com' in value:
        return 'bricklink'
    if 'brickset.com' in value or 'images.brickset.com' in value:
        return 'brickset'
    return 'unknown_download'

def main():
    products_path = DATA_DIR / 'products.json'
    products = json.loads(products_path.read_text(encoding='utf-8'))
    IMAGE_DIR.mkdir(parents=True, exist_ok=True)
    if not REBRICKABLE_DB.is_file():
        raise SystemExit(f'{REBRICKABLE_DB}가 없습니다. 먼저 python scripts/collect_rebrickable.py를 실행해 주세요.')
    source = sqlite3.connect(REBRICKABLE_DB)
    rebrickable_images = dict(source.execute("SELECT set_num, img_url FROM sets WHERE img_url IS NOT NULL AND img_url != ''").fetchall())
    source.close()
    results = {}
    counters = {'cached': 0, 'lowres_kept': 0, 'placeholder': 0, 'brickset': 0, 'rebrickable': 0, 'unknown_download': 0}
    workers = int(sys.argv[1]) if len(sys.argv) > 1 else 16
    filter_arg = sys.argv[2] if len(sys.argv) > 2 else None
    min_year = None if filter_arg in (None, 'remote', 'lowres') else int(filter_arg)
    max_year = int(sys.argv[3]) if len(sys.argv) > 3 else None
    if filter_arg == 'remote':
        selected = [item for item in products if str(item.get('image', '')).startswith('http')]
    elif filter_arg == 'lowres':
        selected = [
            item for item in products
            if (IMAGE_DIR / safe_name(item['number'])).exists()
            and not high_quality_file(IMAGE_DIR / safe_name(item['number']))
        ]
    else:
        selected = [item for item in products if (min_year is None or int(item.get('year') or 0) >= min_year) and (max_year is None or int(item.get('year') or 0) <= max_year)]
    results = {item['number']: item.get('image', PLACEHOLDER) for item in products}
    image_sources = {item['number']: item.get('image_source', 'unknown_existing') for item in products}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(collect, item, rebrickable_images) for item in selected]
        for index, future in enumerate(as_completed(futures), 1):
            number, local_path, source = future.result()
            results[number] = local_path
            counters.setdefault(source, 0)
            if source != 'cached':
                image_sources[number] = 'none' if source == 'placeholder' else source
            counters[source] += 1
            if index % 250 == 0 or index == len(selected):
                print(
                    f'이미지 확인 {index:,}/{len(selected):,} · '
                    f'새로 받음 {counters["rebrickable"] + counters["brickset"]:,} '
                    f'(Rebrickable {counters["rebrickable"]:,}, Brickset {counters["brickset"]:,}) · '
                    f'저해상도 유지 {counters["lowres_kept"]:,} · 이미지 없음 {counters["placeholder"]:,}',
                    flush=True,
                )
    for item in products:
        item['image'] = results.get(item['number'], PLACEHOLDER)
        item['image_source'] = image_sources.get(item['number'], 'unknown_existing')
    products_path.write_text(json.dumps(products, ensure_ascii=False, indent=2), encoding='utf-8')
    print_summary(len(products), counters)

def print_summary(total, counters):
    downloaded = counters['rebrickable'] + counters['brickset'] + counters['unknown_download']
    lines = [
        f'이미지 수집 완료: 전체 {total:,}개를 확인하고 결과를 data/products.json에 저장했습니다.',
        f'  - 기존 이미지 그대로 사용 (cached): {counters["cached"]:,}',
        f'  - 새로 받거나 고해상도로 교체: {downloaded:,} (Rebrickable {counters["rebrickable"]:,}, Brickset {counters["brickset"]:,})',
        f'  - 저해상도 이미지 유지 (lowres_kept): {counters["lowres_kept"]:,}  ← 더 좋은 이미지를 찾지 못함',
        f'  - 이미지 없음, 대체 이미지로 표시 (placeholder): {counters["placeholder"]:,}  ← 주로 부품 박스·굿즈',
    ]
    if counters['unknown_download']:
        lines.append(f'  - 출처를 알 수 없는 다운로드 (unknown_download): {counters["unknown_download"]:,}')
    if downloaded:
        lines.append('다음 단계: 새 이미지가 생긴 제품을 화면에 보이게 하려면 python scripts/validate_bricklink.py 를 실행하세요.')
    for line in lines:
        print(line, flush=True)

if __name__ == '__main__':
    main()
