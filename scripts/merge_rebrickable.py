import json
import sqlite3
from datetime import date
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parent.parent
# scripts/collect_rebrickable.py가 Rebrickable API로 만든 DB입니다.
SOURCE = ROOT / 'data' / 'rebrickable.db'
PRODUCTS = ROOT / 'data' / 'products.json'

def bricklink_url(number):
    return f'https://www.bricklink.com/v2/catalog/catalogitem.page?S={quote(str(number))}'

def era(year):
    return 'classic' if year < 1980 else '80s' if year < 1990 else '90s' if year < 2000 else '2000s' if year < 2010 else '2010s' if year < 2020 else '2020s'

existing = {item['number']: item for item in json.loads(PRODUCTS.read_text(encoding='utf-8'))}
if not SOURCE.is_file():
    raise SystemExit(f'{SOURCE}가 없습니다. 먼저 python scripts/collect_rebrickable.py를 실행해 주세요.')
db = sqlite3.connect(SOURCE)
themes = dict(db.execute('select id, name from themes').fetchall())
rows = db.execute('select set_num, name, year, theme_id, num_parts, img_url from sets').fetchall()

merged = {}
for number, name, year, theme_id, num_parts, image in rows:
    old = existing.get(number, {})
    year = int(year or old.get('year') or 0)
    if year > date.today().year:
        continue
    merged[number] = {
        'number': number,
        'title': old.get('title') or name,
        'theme': old.get('theme') or themes.get(theme_id, ''),
        'year': year,
        'era': era(year),
        # 기존 값이 '—'(미상)이면 비어 있는 것으로 보고 Rebrickable 부품 수로 채웁니다.
        'pieces': old.get('pieces') if old.get('pieces') not in (None, '', '—') else (f'{num_parts} pcs' if num_parts else '—'),
        'aliases': old.get('aliases', ''),
        'image': old.get('image') if old.get('image', '').startswith('/images/') else (image or '/images/placeholder.svg'),
        'api_source': 'rebrickable',
        'image_source': 'rebrickable',
        'bricklink_url': bricklink_url(number),
        'visible_yn': int(old.get('visible_yn', 0)),
    }

# Preserve legacy catalog entries not represented in the current Rebrickable export.
for number, old in existing.items():
    if number not in merged:
        if int(old.get('year') or 0) > date.today().year:
            continue
        old['era'] = era(int(old.get('year') or 0))
        old.setdefault('api_source', 'legacy')
        old.setdefault('image_source', 'unknown_existing')
        old.setdefault('bricklink_url', bricklink_url(number))
        old.setdefault('visible_yn', 0)
        merged[number] = old

output = sorted(merged.values(), key=lambda item: (int(item.get('year') or 0), item['number']))
PRODUCTS.write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding='utf-8')
added = len(set(item['number'] for item in output) - set(existing))
print(f'병합 완료: 기존 제품 {len(existing):,}개 + Rebrickable 세트 {len(rows):,}개 → 합계 {len(output):,}개를 data/products.json에 저장했습니다.')
print(f'  - 새로 추가된 제품: {added:,}개 (BrickLink 검증 전이라 화면에는 아직 보이지 않음)')
print(f'  - 2020년대 제품: {sum(item["year"] >= 2020 for item in output):,}개')
print('다음 단계: python scripts/download_images.py → python scripts/validate_bricklink.py')
