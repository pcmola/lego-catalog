"""BrickLink API 부품 수 수집기. 화면에 보이지만 부품 수가 비어 있는 제품을 BrickLink 공식 API로 채운다.

API 키 4개(.env의 BRICKLINK_CONSUMER_KEY, BRICKLINK_CONSUMER_SECRET, BRICKLINK_TOKEN_VALUE, BRICKLINK_TOKEN_SECRET)는
https://www.bricklink.com/v2/api/register_consumer.page 에서 받는다. 요청마다 OAuth 1.0(HMAC-SHA1) 서명을 붙인다.
결과는 products.json과 catalog.db에 함께 쓰고, 확인한 제품은 bricklink_pieces 테이블에 남겨 다시 요청하지 않는다.
"""
import argparse
import base64
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / 'data'
DB_PATH = DATA_DIR / 'catalog.db'
PRODUCTS = DATA_DIR / 'products.json'
API = 'https://api.bricklink.com/api/store/v1'
USER_AGENT = 'LEGO-Catalog-BrickLink-Collector/1.0'
ENV_KEYS = ('BRICKLINK_CONSUMER_KEY', 'BRICKLINK_CONSUMER_SECRET', 'BRICKLINK_TOKEN_VALUE', 'BRICKLINK_TOKEN_SECRET')
sys.path.insert(0, str(ROOT))
from server import init_db  # noqa: E402
from scripts.collect_rebrickable import load_env  # noqa: E402

def enc(value):
    # OAuth 1.0은 RFC 3986 방식으로 인코딩하므로 '~'를 제외한 예약 문자를 모두 바꿉니다.
    return quote(str(value), safe='~')

def oauth_header(method, url, query, keys):
    consumer_key, consumer_secret, token, token_secret = keys
    oauth = {
        'oauth_consumer_key': consumer_key,
        'oauth_token': token,
        'oauth_signature_method': 'HMAC-SHA1',
        'oauth_timestamp': str(int(time.time())),
        'oauth_nonce': secrets.token_hex(16),
        'oauth_version': '1.0',
    }
    # 서명 원문: 메서드 & 주소 & (oauth 값과 쿼리 값을 이름순으로 이은 문자열)
    params = '&'.join(f'{enc(k)}={enc(v)}' for k, v in sorted({**oauth, **query}.items()))
    base = '&'.join((method, enc(url), enc(params)))
    signing_key = f'{enc(consumer_secret)}&{enc(token_secret)}'
    oauth['oauth_signature'] = base64.b64encode(hmac.new(signing_key.encode(), base.encode(), hashlib.sha1).digest()).decode()
    return 'OAuth realm="", ' + ', '.join(f'{k}="{enc(v)}"' for k, v in oauth.items())

def api_get(path, keys, query=None):
    """BrickLink 응답의 data를 돌려줍니다. 제품이 없으면 None. BrickLink는 오류도 HTTP 200과 meta.code로 알려 줍니다."""
    query = query or {}
    url = f'{API}/{path}'
    request = Request(url + (f'?{urlencode(query)}' if query else ''), headers={
        'Authorization': oauth_header('GET', url, query, keys), 'Accept': 'application/json', 'User-Agent': USER_AGENT,
    })
    try:
        with urlopen(request, timeout=30) as response:
            payload = json.load(response)
    except HTTPError as error:
        payload = json.loads(error.read() or b'{}')
    meta = payload.get('meta', {})
    code = meta.get('code', 0)
    if code == 200:
        return payload.get('data')
    if code == 404:
        return None
    if code in (401, 403):
        raise SystemExit(f'BrickLink 인증 실패 ({meta.get("message")}: {meta.get("description")}). .env의 키 4개와 등록한 IP를 확인해 주세요.')
    raise RuntimeError(f'BrickLink API 오류 {code}: {meta.get("message")} {meta.get("description")}')

def count_parts(number, keys):
    """BrickLink 'Item Consists Of'의 부품 수와 같게, 대체 부품·짝 부품·여분을 빼고 PART만 셉니다."""
    groups = api_get(f'items/SET/{quote(number)}/subsets', keys)
    if groups is None:
        return None
    return sum(
        entry['quantity']
        for group in groups for entry in group.get('entries', [])
        if entry['item']['type'] == 'PART' and not entry.get('is_alternate') and not entry.get('is_counterpart')
    )

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--delay', type=float, default=1.0, help='요청 사이 대기 시간(초)')
    parser.add_argument('--limit', type=int, default=0, help='요청할 최대 제품 수. 0이면 전체 (BrickLink API 한도는 하루 5,000회)')
    parser.add_argument('--recheck', action='store_true', help='이미 확인한 제품도 다시 요청')
    args = parser.parse_args()

    load_env()
    keys = tuple(os.getenv(name, '').strip() for name in ENV_KEYS)
    if not all(keys):
        missing = ', '.join(name for name, value in zip(ENV_KEYS, keys) if not value)
        raise SystemExit(f'.env에 {missing} 값을 넣어 주세요. (https://www.bricklink.com/v2/api/register_consumer.page)')

    init_db()
    db = sqlite3.connect(DB_PATH)
    # catalog.db의 products 테이블은 products.json이 바뀌면 다시 만들어지므로, 확인 기록은 별도 테이블에 둡니다.
    db.execute('CREATE TABLE IF NOT EXISTS bricklink_pieces (number TEXT PRIMARY KEY, parts INTEGER, checked_at TEXT NOT NULL)')
    condition = '' if args.recheck else ' AND number NOT IN (SELECT number FROM bricklink_pieces)'
    rows = db.execute(f"""SELECT number FROM products
        WHERE visible_yn = 1 AND (pieces = '—' OR CAST(pieces AS INTEGER) <= 0){condition}
        ORDER BY year DESC, number_sort""").fetchall()
    numbers = [number for (number,) in rows][:args.limit or None]
    print(f'부품 수 확인 대상: {len(rows):,}개 중 {len(numbers):,}개 요청 (예상 {len(numbers) * (args.delay + 0.5) / 60:.0f}분)', flush=True)

    found = {}
    empty = missing = failed = 0
    for index, number in enumerate(numbers, 1):
        try:
            parts = count_parts(number, keys)
        except RuntimeError as error:
            failed += 1
            print(f'  {number}: {error}', flush=True)
        else:
            if parts is None:
                missing += 1
            elif parts == 0:
                empty += 1
            else:
                found[number] = parts
            db.execute('INSERT OR REPLACE INTO bricklink_pieces VALUES (?, ?, ?)', (number, parts, datetime.now(timezone.utc).isoformat(timespec='seconds')))
        # 중간에 멈춰도 확인한 기록이 남도록 자주 저장합니다. 다시 실행하면 남은 것부터 이어서 요청합니다.
        if index % 25 == 0 or index == len(numbers):
            db.commit()
        if index % 100 == 0 or index == len(numbers):
            print(f'확인 {index:,}/{len(numbers):,} · 부품 수 찾음 {len(found):,} · 부품 0개 {empty:,} · BrickLink에 없음 {missing:,} · 오류 {failed:,}', flush=True)
        time.sleep(args.delay)

    # 이번 실행 결과뿐 아니라 예전에 찾아 둔 값도 함께 반영합니다.
    found = dict(db.execute('SELECT number, parts FROM bricklink_pieces WHERE parts > 0').fetchall())
    products = json.loads(PRODUCTS.read_text(encoding='utf-8'))
    updated = 0
    for item in products:
        if item['number'] in found and item.get('pieces') in (None, '', '—', '0 pcs'):
            item['pieces'] = f'{found[item["number"]]} pcs'
            updated += 1
    if updated:
        PRODUCTS.write_text(json.dumps(products, ensure_ascii=False, indent=2), encoding='utf-8')
    # products.json보다 catalog.db가 나중에 저장돼야 서버가 DB를 처음부터 다시 만들지 않습니다.
    db.executemany("UPDATE products SET pieces = ? WHERE number = ? AND (pieces = '—' OR CAST(pieces AS INTEGER) <= 0)", [(f'{parts} pcs', number) for number, parts in found.items()])
    db.commit()
    db.close()
    print(f'완료: 부품 수를 채운 제품 {updated:,}개 (products.json, catalog.db에 반영)', flush=True)

if __name__ == '__main__':
    main()
