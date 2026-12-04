"""Rebrickable 수집기. API v3로 세트·테마를, 공식 다운로드 CSV로 묶음 구성을 받아 data/rebrickable.db에 저장한다.

API에는 전체 인벤토리를 한 번에 받는 엔드포인트가 없어서, 묶음 구성(inventories, inventory_sets)만
Rebrickable이 공개하는 CSV 다운로드를 사용한다. 결과 DB의 테이블·컬럼 이름은 예전 rb.db와 같다.
"""
import csv
import gzip
import io
import json
import os
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / 'data'
TARGET = DATA_DIR / 'rebrickable.db'
API = 'https://rebrickable.com/api/v3/lego'
DOWNLOADS = 'https://cdn.rebrickable.com/media/downloads'
USER_AGENT = 'LEGO-Catalog-Rebrickable-Collector/1.0'
# Rebrickable은 평균 초당 1회 정도로 호출하도록 요청합니다.
REQUEST_INTERVAL = 1.1
PAGE_SIZE = 1000

def load_env():
    env_path = ROOT / '.env'
    if not env_path.exists():
        return
    for line in env_path.read_text(encoding='utf-8').splitlines():
        line = line.strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        key, value = line.split('=', 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))

def api_pages(path, key):
    """Yield every result of a paginated Rebrickable API list, honoring 429 Retry-After."""
    url = f'{API}/{path}?page_size={PAGE_SIZE}'
    received = 0
    while url:
        request = Request(url, headers={'Authorization': f'key {key}', 'Accept': 'application/json', 'User-Agent': USER_AGENT})
        try:
            with urlopen(request, timeout=60) as response:
                payload = json.load(response)
        except HTTPError as error:
            if error.code == 429:
                wait = int(error.headers.get('Retry-After') or 10)
                print(f'  요청 한도 초과, {wait}초 기다린 뒤 다시 시도합니다.', flush=True)
                time.sleep(wait)
                continue
            if error.code in (401, 403):
                raise SystemExit('Rebrickable API 키가 올바르지 않습니다. .env의 REBRICKABLE_API_KEY를 확인해 주세요.')
            raise
        yield from payload['results']
        received += len(payload['results'])
        print(f'  {path} {received:,}/{payload["count"]:,}개 받음', flush=True)
        url = payload.get('next')
        if url:
            time.sleep(REQUEST_INTERVAL)

def download_csv(name):
    request = Request(f'{DOWNLOADS}/{name}.csv.gz', headers={'User-Agent': USER_AGENT})
    with urlopen(request, timeout=120) as response:
        text = gzip.decompress(response.read()).decode('utf-8')
    return list(csv.DictReader(io.StringIO(text)))

def main():
    load_env()
    key = os.getenv('REBRICKABLE_API_KEY', '').strip()
    if not key:
        raise SystemExit('.env에 REBRICKABLE_API_KEY를 넣어 주세요. (rebrickable.com > Settings > API)')
    DATA_DIR.mkdir(exist_ok=True)

    print('테마 수집 중 (Rebrickable API)', flush=True)
    themes = [(item['id'], item['parent_id'], item['name']) for item in api_pages('themes/', key)]
    time.sleep(REQUEST_INTERVAL)
    print('세트 수집 중 (Rebrickable API, 초당 약 1회 요청)', flush=True)
    # The API can occasionally repeat a set across pagination boundaries.
    # Keep the last record so the temporary DB always satisfies the primary key.
    sets_by_number = {}
    for item in api_pages('sets/', key):
        sets_by_number[item['set_num']] = (
            item['set_num'], item['name'], item['year'], item['theme_id'], item['num_parts'],
            item.get('set_img_url'), item.get('set_url'), item.get('last_modified_dt')
        )
    sets = list(sets_by_number.values())
    print('묶음 구성 내려받는 중 (Rebrickable 다운로드 CSV)', flush=True)
    inventories = [(int(row['id']), int(row['version']), row['set_num']) for row in download_csv('inventories')]
    inventory_sets = [(int(row['inventory_id']), row['set_num'], int(row['quantity'])) for row in download_csv('inventory_sets')]

    # 수집이 중간에 실패해도 기존 DB가 망가지지 않도록 임시 파일에 다 쓴 뒤 교체합니다.
    temp = TARGET.with_suffix('.db.tmp')
    temp.unlink(missing_ok=True)
    db = sqlite3.connect(temp)
    db.executescript('''
      CREATE TABLE themes (id INTEGER PRIMARY KEY, parent_id INTEGER, name TEXT NOT NULL);
      CREATE TABLE sets (
        set_num TEXT PRIMARY KEY, name TEXT NOT NULL, year INTEGER, theme_id INTEGER,
        num_parts INTEGER, img_url TEXT, set_url TEXT, last_modified TEXT
      );
      CREATE TABLE inventories (id INTEGER PRIMARY KEY, version INTEGER, set_num TEXT NOT NULL);
      CREATE TABLE inventory_sets (inventory_id INTEGER NOT NULL, set_num TEXT NOT NULL, quantity INTEGER NOT NULL);
      CREATE INDEX idx_inventories_set_num ON inventories(set_num);
      CREATE INDEX idx_inventory_sets_inventory ON inventory_sets(inventory_id);
      CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
    ''')
    db.executemany('INSERT INTO themes VALUES (?, ?, ?)', themes)
    db.executemany('INSERT INTO sets VALUES (?, ?, ?, ?, ?, ?, ?, ?)', sets)
    db.executemany('INSERT INTO inventories VALUES (?, ?, ?)', inventories)
    db.executemany('INSERT INTO inventory_sets VALUES (?, ?, ?)', inventory_sets)
    db.executemany('INSERT INTO meta VALUES (?, ?)', [
        ('collected_at', datetime.now(timezone.utc).isoformat(timespec='seconds')),
        ('source', 'Rebrickable API v3 (themes, sets) + downloads (inventories, inventory_sets)'),
    ])
    db.commit()
    db.close()
    os.replace(temp, TARGET)
    print(f'수집 완료: {TARGET} 에 저장했습니다.', flush=True)
    print(f'  - 테마 {len(themes):,}개, 세트 {len(sets):,}개 (이미지 URL 있는 세트 {sum(1 for item in sets if item[5]):,}개)', flush=True)
    print(f'  - 인벤토리 {len(inventories):,}개, 묶음 구성 {len(inventory_sets):,}행', flush=True)
    print('다음 단계: python scripts/merge_rebrickable.py', flush=True)

if __name__ == '__main__':
    main()
