import json
import os
import sqlite3
from datetime import date
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parent
SOURCE = Path(os.environ['TEMP']) / 'rb.db'
PRODUCTS = ROOT / 'products.json'

def bricklink_url(number):
    return f'https://www.bricklink.com/v2/catalog/catalogitem.page?S={quote(str(number))}'

def era(year):
    return 'classic' if year < 1980 else '80s' if year < 1990 else '90s' if year < 2000 else '2000s' if year < 2010 else '2010s' if year < 2020 else '2020s'

existing = {item['number']: item for item in json.loads(PRODUCTS.read_text(encoding='utf-8'))}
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
        'pieces': old.get('pieces') or (f'{num_parts} pcs' if num_parts is not None else '—'),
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
print(f'merged {len(existing):,} existing + {len(rows):,} Rebrickable = {len(output):,}')
print('2020s:', sum(item['year'] >= 2020 for item in output))
