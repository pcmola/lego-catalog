"""Verify BrickLink product pages and update products.visible_yn."""
from concurrent.futures import ThreadPoolExecutor, as_completed
import argparse
import sqlite3
from pathlib import Path
from urllib.parse import quote
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent
DB_PATH = ROOT / 'catalog.db'
NOT_FOUND_MARKERS = (
    'no item(s) were found',
    'page not found',
    'notfound',
)

def check_product(row):
    number, url, image = row
    has_image = bool(image and 'placeholder' not in image.lower() and (not image.startswith('/images/') or (ROOT / image.lstrip('/')).is_file()))
    if not has_image:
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
    args = parser.parse_args()

    db = sqlite3.connect(DB_PATH)
    rows = db.execute('SELECT number,bricklink_url,image FROM products ORDER BY number_sort,number').fetchall()
    db.close()
    if args.limit > 0:
        rows = rows[:args.limit]

    results = []
    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        futures = [pool.submit(check_product, row) for row in rows]
        for index, future in enumerate(as_completed(futures), 1):
            results.append(future.result())
            if index % 250 == 0 or index == len(futures):
                print(f'validated {index:,}/{len(futures):,}', flush=True)

    db = sqlite3.connect(DB_PATH)
    db.executemany('UPDATE products SET visible_yn = ? WHERE number = ?', [(visible, number) for number, visible in results])
    db.commit()
    visible = db.execute('SELECT COUNT(*) FROM products WHERE visible_yn = 1').fetchone()[0]
    db.close()
    print(f'visible products: {visible:,}')

if __name__ == '__main__':
    main()
