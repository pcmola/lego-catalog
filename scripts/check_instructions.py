"""Check LEGO.com Korean building-instruction pages and update products.instructions_yn."""
import argparse
import gzip
import re
import sqlite3
import sys
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / 'data' / 'catalog.db'
sys.path.insert(0, str(ROOT))
from server import INSTRUCTIONS_FROM_YEAR, init_db, instructions_url  # noqa: E402
# 설명서가 없는 제품도 페이지는 200으로 열리므로, 페이지 안에 설명서 PDF 주소가 있는지로 판단합니다.
PDF_PATTERN = re.compile(rb'product\.bi\.core\.pdf/\d+\.pdf')
BASE_SQL = "CASE WHEN instr({0}.number, '-') > 0 THEN substr({0}.number, 1, instr({0}.number, '-') - 1) ELSE {0}.number END"

def check(number):
    """1(설명서 있음), 0(없음), None(네트워크 오류: 다음 실행 때 다시 확인)을 돌려줍니다."""
    request = Request(instructions_url(number), headers={'User-Agent': 'LEGO-Catalog-Instructions-Checker/1.0', 'Accept-Encoding': 'gzip'})
    try:
        with urlopen(request, timeout=30) as response:
            body = response.read()
            if response.headers.get('Content-Encoding') == 'gzip':
                body = gzip.decompress(body)
            return int(bool(PDF_PATTERN.search(body)))
    except HTTPError as error:
        return 0 if error.code == 404 else None
    except Exception:
        return None

def keep_newest_only(db):
    """1250-1(1999)과 1250-2(1955)처럼 기본 번호가 겹치면 LEGO 페이지는 최신 제품의 설명서이므로, 더 오래된 제품은 0으로 바꿉니다."""
    cursor = db.execute(f'''UPDATE products SET instructions_yn = 0
        WHERE instructions_yn = 1 AND year < (SELECT MAX(other.year) FROM products other WHERE {BASE_SQL.format('other')} = {BASE_SQL.format('products')})''')
    return cursor.rowcount

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--delay', type=float, default=1.0, help='요청 사이 대기 시간(초). LEGO 서버에 부담을 주지 않도록 1초 이상을 권장')
    parser.add_argument('--limit', type=int, default=0, help='확인할 최대 제품 번호 수. 0이면 전체')
    parser.add_argument('--recheck', action='store_true', help='이미 확인한 제품도 다시 확인')
    parser.add_argument('--long-numbers', action='store_true', help=f'{INSTRUCTIONS_FROM_YEAR}년 이후 제품 중 확인 전에는 설명서 없음으로 보는 6자리 이상 숫자 번호(잡지 부록·폴리백 등)를 확인')
    parser.add_argument('--recent', action='store_true', help=f'{INSTRUCTIONS_FROM_YEAR}년 이후 제품을 번호 형식과 상관없이 모두 확인 (9090 XL Bulk Set처럼 4~5자리여도 설명서가 없는 제품을 찾기 위함)')
    args = parser.parse_args()

    init_db()
    db = sqlite3.connect(DB_PATH)
    condition = '' if args.recheck else ' AND instructions_yn IS NULL'
    if args.recent:
        rows = db.execute(f'SELECT number FROM products WHERE visible_yn = 1 AND year >= ?{condition} ORDER BY year DESC, number_sort', (INSTRUCTIONS_FROM_YEAR,)).fetchall()
    elif args.long_numbers:
        rows = db.execute(f'SELECT number FROM products WHERE visible_yn = 1 AND year >= ?{condition} ORDER BY year DESC, number_sort', (INSTRUCTIONS_FROM_YEAR,)).fetchall()
        rows = [row for row in rows if row[0].split('-')[0].isdigit() and len(row[0].split('-')[0]) >= 6]
    else:
        # 2015년 이후 4~5자리 번호 제품은 확인 없이 링크를 보여 주므로, 화면에 보이는 그 이전 제품만 확인합니다.
        rows = db.execute(f'SELECT number FROM products WHERE visible_yn = 1 AND year < ?{condition} ORDER BY year DESC, number_sort', (INSTRUCTIONS_FROM_YEAR,)).fetchall()
    # 설명서 주소는 '-1', '-2'를 뗀 번호를 쓰므로 같은 번호는 한 번만 요청합니다.
    groups = {}
    for (number,) in rows:
        groups.setdefault(number.split('-')[0], []).append(number)
    bases = list(groups)[:args.limit] if args.limit > 0 else list(groups)
    target = f'{INSTRUCTIONS_FROM_YEAR}년 이후 제품' if args.recent else f'{INSTRUCTIONS_FROM_YEAR}년 이후 6자리 이상 번호 제품' if args.long_numbers else f'{INSTRUCTIONS_FROM_YEAR}년 이전 제품'
    print(f'조립설명서 확인 대상: {target} {len(rows):,}개 (요청할 번호 {len(bases):,}개, 예상 {len(bases) * (args.delay + 0.5) / 3600:.1f}시간)', flush=True)

    found = missing = failed = 0
    for index, base in enumerate(bases, 1):
        result = check(base)
        if result is None:
            failed += 1
        else:
            found += result
            missing += 1 - result
            db.executemany('UPDATE products SET instructions_yn = ? WHERE number = ?', [(result, number) for number in groups[base]])
        # 중간에 멈춰도 확인한 결과가 남도록 자주 저장합니다. 다시 실행하면 남은 것부터 이어서 확인합니다.
        if index % 25 == 0 or index == len(bases):
            db.commit()
        if index % 100 == 0 or index == len(bases):
            print(f'확인 {index:,}/{len(bases):,} · 설명서 있음 {found:,} · 없음 {missing:,} · 오류 {failed:,}', flush=True)
        time.sleep(args.delay)
    corrected = keep_newest_only(db)
    db.commit()
    db.close()
    print(f'확인 완료: 설명서 있음 {found:,}개, 없음 {missing:,}개, 네트워크 오류 {failed:,}개(다음 실행 때 다시 확인).', flush=True)
    if corrected:
        print(f'기본 번호가 더 최신 제품과 겹쳐 설명서 없음으로 바꾼 제품 {corrected:,}개', flush=True)

if __name__ == '__main__':
    main()
