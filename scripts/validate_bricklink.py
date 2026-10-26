"""Verify BrickLink product pages and update products.visible_yn."""
from concurrent.futures import ThreadPoolExecutor, as_completed
import argparse
import sqlite3
import sys
from pathlib import Path
from urllib.parse import quote
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / 'data'
DB_PATH = DATA_DIR / 'catalog.db'
sys.path.insert(0, str(ROOT))
from server import init_db  # noqa: E402
NOT_FOUND_MARKERS = (
    'no item(s) were found',
    'page not found',
    'notfound',
)

def has_image(image):
    return bool(image and 'placeholder' not in image.lower() and (not image.startswith('/images/') or (DATA_DIR / image.lstrip('/')).is_file()))

def check_product(row):
    number, url, image = row
    if not has_image(image):
        return number, 0
    try:
        request = Request(url or f'https://www.bricklink.com/v2/catalog/catalogitem.page?S={quote(number)}', headers={'User-Agent': 'LEGO-Catalog-Link-Validator/1.0'})
        with urlopen(request, timeout=10) as response:
            body = response.read(20000).decode('utf-8', errors='ignore').lower()
            valid = response.status == 200 and not any(marker in body for marker in NOT_FOUND_MARKERS)
            return number, int(valid)
    except Exception:
        return number, 0

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--workers', type=int, default=12)
    parser.add_argument('--limit', type=int, default=0, help='검증할 최대 제품 수. 0이면 전체')
    parser.add_argument('--only-hidden', action='store_true', help='아직 숨겨진(visible_yn = 0) 제품 중 이미지가 있는 것만 검증')
    args = parser.parse_args()

    # 이미지 수집은 products.json만 갱신하므로, 서버를 켜지 않았어도 DB의 image 값을 먼저 맞춥니다.
    init_db()
    db = sqlite3.connect(DB_PATH)
    rows = db.execute('SELECT number,bricklink_url,image FROM products ORDER BY number_sort,number').fetchall()
    db.close()
    if args.only_hidden:
        hidden = {row[0] for row in sqlite3.connect(DB_PATH).execute('SELECT number FROM products WHERE visible_yn = 0').fetchall()}
        # 이미지가 없는 제품은 어차피 통과할 수 없으니 BrickLink에 요청하지 않습니다.
        rows = [row for row in rows if row[0] in hidden and has_image(row[2])]
        print(f'숨겨진 제품 {len(hidden):,}개 중 이미지가 있는 {len(rows):,}개만 검증합니다.', flush=True)
    if args.limit > 0:
        rows = rows[:args.limit]

    results = []
    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        futures = [pool.submit(check_product, row) for row in rows]
        for index, future in enumerate(as_completed(futures), 1):
            results.append(future.result())
            if index % 250 == 0 or index == len(futures):
                print(f'BrickLink 확인 {index:,}/{len(futures):,}', flush=True)

    db = sqlite3.connect(DB_PATH)
    db.executemany('UPDATE products SET visible_yn = ? WHERE number = ?', [(visible, number) for number, visible in results])
    db.commit()
    visible = db.execute('SELECT COUNT(*) FROM products WHERE visible_yn = 1').fetchone()[0]
    db.close()
    print(f'검증 완료: {len(results):,}개 중 {sum(v for _, v in results):,}개 통과 (BrickLink 페이지와 이미지가 모두 있음).', flush=True)
    print(f'  - 화면에 보이는 제품 (visible_yn = 1): 전체 {visible:,}개', flush=True)

if __name__ == '__main__':
    main()
