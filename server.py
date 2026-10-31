import hashlib
import json
import os
import posixpath
import re
import sqlite3
import threading
import webbrowser
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlparse
from urllib.request import Request, urlopen
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from trace_log import plan, span, step, think, trace

try:
    from openai import AzureOpenAI
except ImportError:
    AzureOpenAI = None

try:
    import numpy as np
except ImportError:
    np = None

ROOT = Path(__file__).resolve().parent
WEB_DIR = ROOT / 'web'
DATA_DIR = ROOT / 'data'
DB_PATH = DATA_DIR / 'catalog.db'
JSON_PATH = DATA_DIR / 'products.json'
# scripts/collect_rebrickable.py가 Rebrickable API로 수집한 세트·테마·묶음 구성입니다.
REBRICKABLE_DB = DATA_DIR / 'rebrickable.db'
# 표본 확인 결과 2015년 이후 제품은 LEGO 조립설명서가 거의 모두 있어 확인 없이 링크를 보여 줍니다.
INSTRUCTIONS_FROM_YEAR = 2015
LINK_CACHE = {}
STOPWORDS = {'찾아줘', '찾아', '검색', '제품', '추천해줘', '추천', '해줘', '보여줘', '알려줘', '좀', '줘', 'recommend', 'recommended', 'an', 'a', 'the', 'for', 'product', 'products', 'set', 'sets'}
AUTO_SEARCH_CACHE = {}
# 임베딩 차원을 줄여 catalog.db 크기와 검색 시 행렬 연산량을 함께 줄입니다.
EMBED_DIMENSIONS = 512
EMBED_BATCH_SIZE = 500
EMBED_INDEX = {'current': None}
# 상위 10번째 점수에서 일정 폭 안에 드는 제품만 의미 검색 결과로 인정합니다.
SEMANTIC_LIMIT = 60
SEMANTIC_ANCHOR_RANK = 10
SEMANTIC_MARGIN = 0.07
QUERY_EMBED_CACHE = {}

def azure_client(model_env, timeout, max_retries):
    """Return (client, model) when Azure OpenAI is configured, otherwise (None, '')."""
    endpoint = os.getenv('AZURE_OPENAI_ENDPOINT', '').strip()
    api_key = os.getenv('AZURE_OPENAI_API_KEY', '').strip()
    api_version = os.getenv('OPENAI_API_VERSION', '').strip()
    model = os.getenv(model_env, '').strip()
    if AzureOpenAI is None or not endpoint or not api_key or not api_version or not model:
        return None, ''
    client = AzureOpenAI(
        api_key=api_key,
        azure_endpoint=endpoint,
        api_version=api_version,
        timeout=timeout,
        max_retries=max_retries,
    )
    return client, model

def ensure_search_tables(db):
    db.executescript('''
      CREATE TABLE IF NOT EXISTS product_embeddings (
        number TEXT PRIMARY KEY,
        source_hash TEXT NOT NULL,
        model TEXT NOT NULL,
        dimensions INTEGER NOT NULL,
        vector BLOB NOT NULL
      );
      CREATE TABLE IF NOT EXISTS query_embeddings (
        query TEXT NOT NULL,
        model TEXT NOT NULL,
        dimensions INTEGER NOT NULL,
        vector BLOB NOT NULL,
        PRIMARY KEY (query, model, dimensions)
      );
      CREATE TABLE IF NOT EXISTS search_expansions (
        query TEXT PRIMARY KEY,
        terms TEXT NOT NULL
      );
    ''')
    db.commit()

def ai_query(value):
    """Drop unfinished Hangul jamo (e.g. 'ㅇㄹ' while typing) before calling AI APIs."""
    return ' '.join(re.sub(r'[ㄱ-ㆎ]+', ' ', value).lower().split())

def auto_expand_search_terms(value):
    """Expand unfamiliar Korean searches into catalog-friendly English terms."""
    key = ai_query(value)
    if key in AUTO_SEARCH_CACHE:
        return AUTO_SEARCH_CACHE[key]
    if not re.search(r'[가-힣]', key):
        AUTO_SEARCH_CACHE[key] = ()
        return ()
    db = connect()
    row = db.execute('SELECT terms FROM search_expansions WHERE query = ?', (key,)).fetchone()
    db.close()
    if row is not None:
        AUTO_SEARCH_CACHE[key] = tuple(term for term in row['terms'].split(',') if term)
        return AUTO_SEARCH_CACHE[key]
    client, model = azure_client('OPENAI_MODEL', timeout=8.0, max_retries=0)
    if client is None:
        AUTO_SEARCH_CACHE[key] = ()
        return ()
    try:
        response = client.chat.completions.create(
            model=model,
            messages=[
                {'role': 'system', 'content': 'LEGO 카탈로그 검색어 확장기입니다. 첫 번째 항목은 사용자의 한국어 검색어를 가장 직접적으로 옮긴 영어 표현으로 쓰고, 나머지는 LEGO 제품 데이터에 있을 법한 영어 제품명과 테마명으로 채우세요. 검색어가 "중장비"처럼 여러 종류를 묶는 말이면, "mobile crane"처럼 꾸밈말을 붙인 구 대신 제품명에 그대로 쓰이는 한 단어(예: crane, excavator, bulldozer)로 종류를 나열하세요. "lego", "lego city"처럼 거의 모든 제품에 해당하는 일반어는 쓰지 마세요. 설명 없이 쉼표로 구분된 검색어만 1~8개 출력하세요.'},
                {'role': 'user', 'content': key},
            ],
        )
        raw = (response.choices[0].message.content or '').lower()
        terms = tuple(dict.fromkeys(
            term.strip() for term in re.split(r'[,\n]', raw)
            if re.fullmatch(r'[a-z][a-z0-9 -]{1,40}', term.strip())
        ))[:8]
    except Exception:
        # 일시적인 API 오류는 DB에 남기지 않아 다음 서버 실행에서 다시 시도합니다.
        AUTO_SEARCH_CACHE[key] = ()
        return ()
    db = connect()
    db.execute('INSERT OR REPLACE INTO search_expansions (query, terms) VALUES (?, ?)', (key, ','.join(terms)))
    db.commit()
    db.close()
    AUTO_SEARCH_CACHE[key] = terms
    return terms

def embedding_source(row):
    # aliases는 Technic 전체에 굴삭기 별칭이 일괄로 들어가 있는 등 잡음이 많아 의미 벡터에서 제외합니다.
    return ' | '.join(str(value).strip() for value in (row['title'], row['theme']) if value and str(value).strip())

def load_embedding_index():
    """Load stored product vectors into memory as one normalized matrix."""
    client, model = azure_client('OPENAI_EMBED_MODEL', timeout=30.0, max_retries=2)
    if client is None or np is None:
        return 0
    db = connect()
    rows = db.execute('''SELECT e.number, e.vector FROM product_embeddings e
      JOIN products p ON p.number = e.number
      WHERE p.visible_yn = 1 AND e.model = ? AND e.dimensions = ?''', (model, EMBED_DIMENSIONS)).fetchall()
    db.close()
    if not rows:
        return 0
    matrix = np.frombuffer(b''.join(row['vector'] for row in rows), dtype=np.float32).reshape(len(rows), EMBED_DIMENSIONS)
    EMBED_INDEX['current'] = ([row['number'] for row in rows], matrix)
    return len(rows)

def build_product_embeddings():
    """Embed new or changed visible products, then refresh the in-memory index."""
    client, model = azure_client('OPENAI_EMBED_MODEL', timeout=30.0, max_retries=2)
    if client is None or np is None:
        print('Semantic search disabled: OPENAI_EMBED_MODEL 또는 numpy가 없습니다.', flush=True)
        return
    loaded = load_embedding_index()
    db = connect()
    existing = {
        row['number']: row['source_hash'] for row in db.execute(
            'SELECT number, source_hash FROM product_embeddings WHERE model = ? AND dimensions = ?', (model, EMBED_DIMENSIONS)
        ).fetchall()
    }
    pending = []
    for row in db.execute('SELECT number, title, theme FROM products WHERE visible_yn = 1').fetchall():
        source = embedding_source(row)
        source_hash = hashlib.sha1(source.encode('utf-8')).hexdigest()
        if existing.get(row['number']) != source_hash:
            pending.append((row['number'], source, source_hash))
    if not pending:
        db.close()
        print(f'Semantic search ready: {loaded:,} product embeddings', flush=True)
        return
    print(f'Embedding {len(pending):,} products with {model}...', flush=True)
    try:
        for start in range(0, len(pending), EMBED_BATCH_SIZE):
            batch = pending[start:start + EMBED_BATCH_SIZE]
            response = client.embeddings.create(model=model, input=[source for _, source, _ in batch], dimensions=EMBED_DIMENSIONS)
            vectors = np.array([item.embedding for item in response.data], dtype=np.float32)
            vectors /= np.linalg.norm(vectors, axis=1, keepdims=True)
            db.executemany('INSERT OR REPLACE INTO product_embeddings (number, source_hash, model, dimensions, vector) VALUES (?, ?, ?, ?, ?)', [
                (number, source_hash, model, EMBED_DIMENSIONS, vector.tobytes())
                for (number, _, source_hash), vector in zip(batch, vectors)
            ])
            db.commit()
            print(f'  embedded {min(start + EMBED_BATCH_SIZE, len(pending)):,}/{len(pending):,}', flush=True)
    except Exception as error:
        print(f'Embedding stopped: {error}', flush=True)
    finally:
        db.close()
    print(f'Semantic search ready: {load_embedding_index():,} product embeddings', flush=True)

def query_embedding(text):
    client, model = azure_client('OPENAI_EMBED_MODEL', timeout=8.0, max_retries=0)
    if client is None:
        return None
    key = text.strip().lower()
    if key in QUERY_EMBED_CACHE:
        return QUERY_EMBED_CACHE[key]
    db = connect()
    row = db.execute('SELECT vector FROM query_embeddings WHERE query = ? AND model = ? AND dimensions = ?', (key, model, EMBED_DIMENSIONS)).fetchone()
    if row is not None:
        db.close()
        QUERY_EMBED_CACHE[key] = np.frombuffer(row['vector'], dtype=np.float32)
        return QUERY_EMBED_CACHE[key]
    try:
        response = client.embeddings.create(model=model, input=[key], dimensions=EMBED_DIMENSIONS)
    except Exception:
        db.close()
        return None
    vector = np.array(response.data[0].embedding, dtype=np.float32)
    vector /= np.linalg.norm(vector)
    db.execute('INSERT OR REPLACE INTO query_embeddings (query, model, dimensions, vector) VALUES (?, ?, ?, ?)', (key, model, EMBED_DIMENSIONS, vector.tobytes()))
    db.commit()
    db.close()
    QUERY_EMBED_CACHE[key] = vector
    return vector

def query_terms(value):
    terms = [term for term in re.split(r'\s+', value.lower()) if term and term not in STOPWORDS]
    expanded = list(terms)
    for synonym in auto_expand_search_terms(value):
        if synonym not in expanded:
            expanded.append(synonym)
    return expanded

def semantic_text(value):
    """한국어는 LLM 번역을, 영어는 검색어 자체를 임베딩 대상으로 씁니다."""
    value = ai_query(value)
    if re.search(r'[가-힣]', value):
        terms = auto_expand_search_terms(value)
        return terms[0] if terms else ''
    return ' '.join(term for term in re.split(r'\s+', value.lower()) if term and term not in STOPWORDS)

def semantic_matches(value):
    """Return product numbers whose embeddings are close to the search meaning."""
    current = EMBED_INDEX['current']
    # 제품 번호가 들어간 검색은 정확한 결과를 원하므로 의미 검색으로 넓히지 않습니다.
    if current is None or not value.strip() or re.search(r'\d{3,}', value):
        return []
    text = semantic_text(value)
    vector = query_embedding(text) if text else None
    if vector is None:
        return []
    numbers, matrix = current
    scores = matrix @ vector
    order = np.argsort(-scores)[:SEMANTIC_LIMIT]
    floor = scores[order[min(SEMANTIC_ANCHOR_RANK, len(order) - 1)]] - SEMANTIC_MARGIN
    return [numbers[index] for index in order if scores[index] >= floor]

CATEGORY_TERMS = {
    'ninjago': ('ninjago',),
    # Traffic는 BrickLink에서 City의 하위 테마로 사용되므로 City에 포함합니다.
    'city': ('city', 'traffic'),
    'technic': ('technic',),
    # BrickLink는 Modular Buildings를 Icons의 하위 분류로 두지만 Rebrickable은 별도 최상위 테마라, 아이콘에 모듈러도 함께 넣습니다.
    'friends': ('friends',), 'icons': ('icons', 'icon', 'creator expert', 'modular buildings'), 'ideas': ('ideas', 'idea'),
    # BrickLink의 MINDSTORMS 하위 테마까지 하나의 카테고리로 묶습니다.
    'mindstorms': ('mindstorms', 'mindstorm', 'ev3', 'nxt', 'rcx'), 'castle': ('castle',),
    'classic': ('classic',), 'brickheadz': ('brickheadz',),
    'creator': ('creator',), 'modular': ('modular',), 'disney': ('disney',), 'starwars': ('star wars', 'starwars'), 'bionicle': ('bionicle',), 'duplo': ('duplo',),
    # Marvel·DC 테마와 배트맨·스파이더맨 단독 테마를 묶습니다. Hero Factory('Heroes')는 슈퍼히어로가 아니라 제외합니다.
    'superheroes': ('super hero', 'marvel', 'dc comics', 'batman', 'spider-man', 'avengers'),
    # Power Racers·Drome Racers 등 다른 레이싱 시리즈는 별개라 Speed Champions 테마만 묶습니다.
    'speedchampions': ('speed champions',),
    # Architecture 테마와 그 하위의 Skylines 시리즈를 묶습니다.
    'architecture': ('architecture',), 'minecraft': ('minecraft',),
    'botanicals': ('botanical',),
    # 미니피겨 시리즈와 라이선스 미니피겨 시리즈(Marvel Series 등)를 묶습니다. 'Series 1' 같은 Mixels 테마는 제외합니다.
    'minifigures': ('minifig', 'marvel series', 'disney series', 'the lego movie series', 'the lego batman movie series', 'harry potter and fantastic beasts series', 'the simpsons series'),
}

# BrickLink 카탈로그 기준으로 확인된 제품은 Rebrickable 테마를 그대로 쓰지 않고
# Castle, Creator Expert, Modular Buildings로 보정합니다.
BRICKLINK_CATEGORY_OVERRIDES = {
    '40775-1': 'castle', '10332-1': 'castle', '40601-1': 'castle', '10305-1': 'castle', '40567-1': 'castle',
    '10220-1': 'creator_expert', '10242-1': 'creator_expert', '10242-2': 'creator_expert',
    '10252-1': 'creator_expert', '10265-1': 'creator_expert', '10271-1': 'creator_expert',
    '10279-1': 'creator_expert', '10290-1': 'creator_expert', '10295-1': 'creator_expert',
    '10304-1': 'creator_expert', '10321-1': 'creator_expert', '10317-1': 'creator_expert',
    '10182-1': 'modular', '10185-1': 'modular', '10190-1': 'modular', '10197-1': 'modular',
    '10211-1': 'modular', '10218-1': 'modular', '10224-1': 'modular', '10232-1': 'modular',
    '10243-1': 'modular', '10246-1': 'modular', '10251-1': 'modular', '10255-1': 'modular',
    '10260-1': 'modular', '10264-1': 'modular', '10270-1': 'modular', '10278-1': 'modular',
    '10297-1': 'modular', '10312-1': 'modular', '10326-1': 'modular',
}

# 테마는 그대로 두고 카테고리에만 더하는 제품입니다. 다른 테마로 분류된 LEGO 꽃 장식 세트를 식물에 넣습니다.
CATEGORY_EXTRA_NUMBERS = {
    'botanicals': ('40461-1', '40647-1', '40747-1', '11507-1', '76784-1'),
}

BRICKLINK_DISPLAY_NAMES = {
    'castle': 'Castle',
    'creator_expert': 'Creator Expert',
    'modular': 'Modular Buildings',
}

COLUMN_COMMENTS = {
    'id': '내부 기본 키',
    'number': 'LEGO 제품 번호',
    'title': '제품 이름',
    'theme': '제품 테마 또는 카테고리',
    'year': '제품 출시 연도',
    'era': '출시 연대 필터용 값',
    'pieces': '제품 부품 수',
    'aliases': '검색용 별칭과 추가 검색어',
    'image': '로컬 이미지 경로 또는 이미지 URL',
    'api_source': '제품 정보 API/카탈로그의 출처',
    'image_source': '제품 이미지의 출처',
    'bricklink_url': '제품의 BrickLink 카탈로그 URL',
    'visible_yn': '목록 노출 여부: BrickLink URL과 실제 이미지가 모두 있으면 1',
    'number_sort': '제품 번호 숫자 정렬용 내부 값',
    'bundle_sets': '함께 포장된 하위 세트 수: 2개 이상이면 묶음 상품, 아니면 0',
    'instructions_yn': 'LEGO 조립설명서 PDF 존재 여부: 1 있음, 0 없음, NULL 미확인(2015년 이후 4~5자리 숫자 번호만 있다고 봄)',
    'root_theme': 'Rebrickable 최상위 테마: 카테고리 필터가 BrickLink 하위 테마(Technic > Fire 등)까지 찾을 때 사용',
}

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

load_env()

def normalize_pieces(value):
    """Return 'N pcs' or '—' so CAST(pieces AS INTEGER) sorts correctly."""
    # 원본에 '5,195 pcs'(정렬 시 5로 읽힘), '291.0 pcs', '-1.0 pcs' 같은 형식이 섞여 있습니다.
    match = re.fullmatch(r'(-?[\d,]+)(?:\.0+)?\s*pcs', str(value or '').strip())
    if not match:
        return '—'
    count = int(match.group(1).replace(',', ''))
    return f'{count} pcs' if count >= 0 else '—'

def number_sort(value):
    match = re.search(r'\d+', str(value))
    return int(match.group()) if match else 0

def bricklink_url(number):
    return f'https://www.bricklink.com/v2/catalog/catalogitem.page?S={quote(str(number))}'

def local_image_names():
    # 파일마다 존재 여부를 묻으면 3만 개에 1분 가까이 걸리므로 폴더 목록을 한 번만 읽습니다.
    try:
        with os.scandir(DATA_DIR / 'images') as entries:
            # Windows는 파일 이름 대소문자를 구분하지 않으므로 normcase로 맞춰 비교합니다.
            return {os.path.normcase(entry.name) for entry in entries if entry.is_file()}
    except OSError:
        return set()

def has_local_image(value, names=None):
    image = str(value or '').strip()
    if not image or 'placeholder' in image.lower():
        return False
    if image.startswith('/images/'):
        relative = image[len('/images/'):]
        if names is not None and '/' not in relative:
            return os.path.normcase(relative) in names
        return (DATA_DIR / image.lstrip('/')).is_file()
    return True

def refresh_bundle_sets(db):
    """Mark products packed from two or more sub-sets, using the Rebrickable inventory export."""
    columns = {row[1] for row in db.execute('PRAGMA table_info(products)').fetchall()}
    if 'bundle_sets' not in columns:
        db.execute('ALTER TABLE products ADD COLUMN bundle_sets INTEGER NOT NULL DEFAULT 0')
    if not REBRICKABLE_DB.is_file():
        db.commit()
        return
    try:
        source = sqlite3.connect(REBRICKABLE_DB)
        # 세트 1개 + 보관함·판촉품 구성은 묶음으로 보지 않도록 하위 세트 수량이 2개 이상인 것만 셉니다.
        bundles = source.execute('''SELECT i.set_num, SUM(s.quantity) FROM inventories i
          JOIN inventory_sets s ON s.inventory_id = i.id
          GROUP BY i.set_num HAVING SUM(s.quantity) >= 2''').fetchall()
        source.close()
    except sqlite3.Error:
        db.commit()
        return
    db.execute('UPDATE products SET bundle_sets = 0')
    db.executemany('UPDATE products SET bundle_sets = ? WHERE number = ?', [(count, number) for number, count in bundles])
    db.commit()

def refresh_root_themes(db):
    """Store each product's top-level Rebrickable theme so category filters catch BrickLink sub-themes like Technic > Fire."""
    columns = {row[1] for row in db.execute('PRAGMA table_info(products)').fetchall()}
    if 'root_theme' not in columns:
        db.execute('ALTER TABLE products ADD COLUMN root_theme TEXT')
    if not REBRICKABLE_DB.is_file():
        db.commit()
        return
    try:
        source = sqlite3.connect(REBRICKABLE_DB)
        themes = {theme_id: (name, parent_id) for theme_id, name, parent_id in source.execute('SELECT id, name, parent_id FROM themes')}
        sets = source.execute('SELECT set_num, theme_id FROM sets').fetchall()
        source.close()
    except sqlite3.Error:
        db.commit()
        return
    def root(theme_id):
        while theme_id in themes and themes[theme_id][1]:
            theme_id = themes[theme_id][1]
        return themes.get(theme_id, ('', None))[0]
    db.execute('UPDATE products SET root_theme = NULL')
    db.executemany('UPDATE products SET root_theme = ? WHERE number = ?', [(root(theme_id), number) for number, theme_id in sets])
    db.commit()

REBRICKABLE_SETS = {'mtime': None, 'numbers': frozenset()}

def rebrickable_numbers():
    # 목록 카드마다 수집 DB를 열지 않도록 세트 번호를 메모리에 두고, 수집 DB가 바뀌면 다시 읽습니다.
    try:
        mtime = REBRICKABLE_DB.stat().st_mtime
    except OSError:
        return frozenset()
    if REBRICKABLE_SETS['mtime'] != mtime:
        source = sqlite3.connect(REBRICKABLE_DB)
        REBRICKABLE_SETS['numbers'] = frozenset(row[0] for row in source.execute('SELECT set_num FROM sets'))
        source.close()
        REBRICKABLE_SETS['mtime'] = mtime
    return REBRICKABLE_SETS['numbers']

def rebrickable_has_set(number):
    return number in rebrickable_numbers()

def refresh_image_sources(db):
    # 수집 DB가 없을 때 그대로 진행하면 모든 출처가 brickset_or_bricklink로 덮어써지므로 기존 값을 유지합니다.
    if not REBRICKABLE_DB.is_file():
        return
    try:
        source = sqlite3.connect(REBRICKABLE_DB)
        rebrickable_numbers = {
            row[0] for row in source.execute(
                "SELECT set_num FROM sets WHERE img_url IS NOT NULL AND trim(img_url) != ''"
            ).fetchall()
        }
        source.close()
    except sqlite3.Error:
        return
    names = local_image_names()
    changes = []
    for row in db.execute('SELECT number,image,image_source FROM products').fetchall():
        image = str(row['image'] or '').strip()
        if not has_local_image(image, names):
            source = 'none'
        elif row['number'] in rebrickable_numbers:
            source = 'rebrickable'
        else:
            source = 'brickset_or_bricklink'
        if source != row['image_source']:
            changes.append((source, row['number']))
    db.executemany('UPDATE products SET image_source = ? WHERE number = ?', changes)
    db.commit()

def word_match(pattern, text):
    return 1 if text and re.search(pattern, text) else 0

def connect():
    db = sqlite3.connect(DB_PATH)
    db.row_factory = sqlite3.Row
    db.create_function('word_match', 2, word_match, deterministic=True)
    return db

def term_condition(terms, match_all=False):
    """Match product numbers by substring and names, themes, aliases by whole word."""
    if not terms:
        return '', []
    if match_all:
        clauses = [term_condition([term]) for term in terms]
        return '(' + ' AND '.join(sql for sql, _ in clauses) + ')', [arg for _, args in clauses for arg in args]
    # 'train'이 'trainer', 'training'에 걸리지 않도록 단어 경계로 비교하고 복수형(trains)은 허용합니다.
    pattern = r'\b(?:' + '|'.join(re.escape(term) for term in terms) + r')(?:s|es)?\b'
    number_clause = ' OR '.join('lower(number) LIKE ?' for _ in terms)
    # 구분자를 넣어 제품명 끝과 테마 앞 단어가 이어져 'train station' 같은 구로 잘못 맞지 않게 합니다.
    # 'WALL•E'처럼 가운데 점을 쓴 제품명도 'wall-e'로 찾을 수 있게 점을 하이픈으로 바꿔 비교합니다.
    sql = f"({number_clause} OR word_match(?, replace(lower(title || ' | ' || ifnull(theme, '') || ' | ' || ifnull(aliases, '')), '•', '-')))"
    return sql, [f'%{term}%' for term in terms] + [pattern]

def ensure_column_comments(db):
    db.execute('''
      CREATE TABLE IF NOT EXISTS column_comments (
        table_name TEXT NOT NULL,
        column_name TEXT NOT NULL,
        comment TEXT NOT NULL,
        PRIMARY KEY (table_name, column_name)
      )
    ''')
    db.executemany('''
      INSERT INTO column_comments (table_name, column_name, comment)
      VALUES (?, ?, ?)
      ON CONFLICT(table_name, column_name) DO UPDATE SET comment = excluded.comment
    ''', [('products', column, comment) for column, comment in COLUMN_COMMENTS.items()])
    db.commit()

def ensure_instructions_column(db):
    columns = {row[1] for row in db.execute('PRAGMA table_info(products)').fetchall()}
    if columns and 'instructions_yn' not in columns:
        db.execute('ALTER TABLE products ADD COLUMN instructions_yn INTEGER')
        db.commit()

def has_instructions(number, year, instructions_yn):
    # 확인 스크립트 결과가 있으면 그대로 쓰고, 확인 전이면 거의 모두 설명서가 있는 2015년 이후 제품만 있다고 봅니다.
    # 단, '2D001164'·'EMMET' 같은 판촉·비매품 번호와 412501·892406 같은 6자리 이상 잡지 부록·폴리백 번호는
    # LEGO 설명서 페이지가 비어 있으므로 4~5자리 숫자 번호에만 적용합니다.
    if instructions_yn is not None:
        return bool(instructions_yn)
    base = str(number).split('-')[0]
    return int(year or 0) >= INSTRUCTIONS_FROM_YEAR and base.isdigit() and len(base) <= 5

def instructions_url(number):
    return f'https://www.lego.com/ko-kr/service/building-instructions/{quote(str(number).split("-")[0])}'

def init_db():
    needs_import = not DB_PATH.exists() or JSON_PATH.stat().st_mtime > DB_PATH.stat().st_mtime
    if not needs_import:
        check = connect()
        ensure_column_comments(check)
        ensure_search_tables(check)
        columns = {row[1] for row in check.execute('PRAGMA table_info(products)').fetchall()}
        has_rows = {'api_source', 'image_source', 'bricklink_url', 'visible_yn'}.issubset(columns) and check.execute('SELECT COUNT(*) FROM products').fetchone()[0] > 0
        if has_rows:
            ensure_instructions_column(check)
            refresh_image_sources(check)
            refresh_bundle_sets(check)
            refresh_root_themes(check)
            check.close()
            return
        check.close()
    products = json.loads(JSON_PATH.read_text(encoding='utf-8'))
    db = connect()
    ensure_column_comments(db)
    ensure_search_tables(db)
    # BrickLink 검증 결과·묶음 구성·이미지 출처·조립설명서 확인 결과는 products.json에 없을 수 있으므로, 재생성 전에 읽어 두었다가 다시 적용합니다.
    try:
        ensure_instructions_column(db)
        previous = {row[0]: row for row in db.execute('SELECT number, visible_yn, bundle_sets, image_source, instructions_yn FROM products').fetchall()}
    except sqlite3.OperationalError:
        previous = {}
    db.executescript('''
      DROP TABLE IF EXISTS products;
      CREATE TABLE products (
        id INTEGER PRIMARY KEY,
        number TEXT NOT NULL UNIQUE,
        title TEXT NOT NULL,
        theme TEXT,
        year INTEGER,
        era TEXT,
        pieces TEXT,
        aliases TEXT,
        image TEXT,
        api_source TEXT NOT NULL,
        image_source TEXT NOT NULL,
        bricklink_url TEXT NOT NULL,
        visible_yn INTEGER NOT NULL,
        number_sort INTEGER NOT NULL,
        bundle_sets INTEGER NOT NULL DEFAULT 0,
        instructions_yn INTEGER
      );
      CREATE INDEX idx_products_number_sort ON products(number_sort);
      CREATE INDEX idx_products_era ON products(era);
    ''')
    db.executemany('''INSERT INTO products
      (number,title,theme,year,era,pieces,aliases,image,api_source,image_source,bricklink_url,visible_yn,number_sort)
      VALUES (:number,:title,:theme,:year,:era,:pieces,:aliases,:image,:api_source,:image_source,:bricklink_url,:visible_yn,:number_sort)''', [
        {**item, 'theme': item.get('theme', ''), 'year': item.get('year', 0), 'era': item.get('era', 'recent'), 'pieces': normalize_pieces(item.get('pieces')), 'aliases': item.get('aliases', ''), 'image': item.get('image', ''), 'api_source': item.get('api_source', item.get('source', 'rebrickable')), 'image_source': item.get('image_source') or (previous[item['number']]['image_source'] if item.get('number') in previous else 'unknown_existing'), 'bricklink_url': item.get('bricklink_url') or bricklink_url(item.get('number', '')), 'visible_yn': int(previous[item['number']]['visible_yn'] if item.get('number') in previous else item.get('visible_yn', 0)), 'number_sort': number_sort(item.get('number', ''))} for item in products
    ])
    db.executemany('UPDATE products SET bundle_sets = ?, instructions_yn = ? WHERE number = ?', [(row['bundle_sets'], row['instructions_yn'], number) for number, row in previous.items()])
    db.commit()
    refresh_bundle_sets(db)
    refresh_root_themes(db)
    db.close()

class CatalogHandler(SimpleHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def end_headers(self):
        # 제품 이미지는 변경되지 않는 로컬 정적 자산이므로 브라우저 캐시를 사용합니다.
        if self.path.startswith('/images/'):
            self.send_header('Cache-Control', 'public, max-age=604800, immutable')
        super().end_headers()

    def translate_path(self, path):
        # 화면 파일은 web/에서, '/images/...' 제품 이미지는 data/images/에서 제공합니다.
        # '..'를 먼저 정리해야 '/images/../catalog.db' 같은 요청이 data/ 안의 다른 파일에 닿지 않습니다.
        if posixpath.normpath(unquote(urlparse(path).path)).startswith('/images/'):
            web_directory, self.directory = self.directory, str(DATA_DIR)
            try:
                return super().translate_path(path)
            finally:
                self.directory = web_directory
        return super().translate_path(path)

    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path.startswith('/api/links/'):
            self.send_link_status(unquote(parsed.path.rsplit('/', 1)[-1]))
            return
        if parsed.path.startswith('/api/products/'):
            self.send_product_detail(unquote(parsed.path.rsplit('/', 1)[-1]))
            return
        if parsed.path == '/api/products':
            self.send_products(parse_qs(parsed.query))
            return
        super().do_GET()

    def send_link_status(self, number):
        if number not in LINK_CACHE:
            status = {}
            try:
                request = Request(bricklink_url(number), headers={'User-Agent': 'LEGO-Catalog-Link-Checker/1.0'})
                with urlopen(request, timeout=8) as response:
                    body = response.read(12000).decode('utf-8', errors='ignore').lower()
                    status['bricklink'] = response.status == 200 and 'page not found' not in body and '404' not in body[:5000]
            except Exception:
                status['bricklink'] = False
            # Rebrickable은 API로 수집해 둔 DB에 세트가 있으면 페이지도 있으므로 접속해 보지 않습니다.
            status['rebrickable'] = rebrickable_has_set(number)
            LINK_CACHE[number] = status
        self.send_json(LINK_CACHE[number])

    def do_POST(self):
        if urlparse(self.path).path != '/api/ask':
            self.send_error(404)
            return
        try:
            length = int(self.headers.get('Content-Length', '0'))
            payload = json.loads(self.rfile.read(length) or '{}')
            question = str(payload.get('question', '')).strip()
            with trace('lego-catalog', 'ask', question=question[:100], model=os.getenv('OPENAI_MODEL', '')) as t:
                plan('SQLite 근거 기반 LLM 제품 답변', [('sqlite_context', '질문과 일치하는 제품 근거 수집'), ('azure_openai', 'Azure OpenAI 답변 생성')])
                step('sqlite_context', '제품 번호·테마·별칭 검색')
                answer = ask_llm(question)
                step('azure_openai', '답변 생성 완료')
                t.set(answer_chars=len(answer))
                self.send_json({'answer': answer})
        except Exception as error:
            self.send_json({'error': str(error)}, status=503)

    def send_json(self, payload, status=200):
        body = json.dumps(payload, ensure_ascii=False).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError):
            # 브라우저 새로고침·페이지 이동으로 요청이 취소된 경우입니다.
            # 서버 오류로 기록하지 않고 조용히 종료합니다.
            return

    def send_product_detail(self, number):
        with trace('lego-catalog', 'product_detail', number=number) as current:
            with span('sqlite_detail') as detail_span:
                db = connect()
                row = db.execute('SELECT number,title,theme,year,era,pieces,aliases,image,api_source,image_source,bricklink_url,visible_yn,bundle_sets,instructions_yn FROM products WHERE number = ?', (number,)).fetchone()
                db.close()
                detail_span.set(found=bool(row))
            if row is None:
                self.send_json({'error': '제품을 찾을 수 없습니다.'}, status=404)
                current.set(status_code=404)
                return
            payload = dict(row)
            payload['instructions_url'] = instructions_url(payload['number']) if has_instructions(payload['number'], payload['year'], payload.pop('instructions_yn')) else None
            if payload['number'] in BRICKLINK_CATEGORY_OVERRIDES:
                payload['theme'] = BRICKLINK_DISPLAY_NAMES[BRICKLINK_CATEGORY_OVERRIDES[payload['number']]]
            self.send_json(payload)
            current.set(status_code=200)

    def log_message(self, *_):
        # 요청 로그는 trace_log가 trace_id와 단계별 시간까지 포함해 기록한다.
        pass

    def send_products(self, params):
        query = params.get('q', [''])[0].strip().lower()
        era = params.get('era', ['all'])[0]
        year = params.get('year', ['all'])[0]
        category = params.get('category', ['all'])[0]
        accessories = params.get('accessories', ['1'])[0]
        sort = params.get('sort', ['year_desc'])[0]
        offset = params.get('offset', ['0'])[0]
        limit = params.get('limit', ['48'])[0]
        with trace('lego-catalog', 'products', query=query[:100], era=era, category=category, accessories=accessories, sort=sort, offset=offset, limit=limit) as t:
            t.log(f'  search query={query or "(none)"} era={era} category={category} accessories={accessories} sort={sort} offset={offset} limit={limit}')
            result = self._send_products_impl(params)
            if result:
                t.set(total=result[0], returned=result[1])
                t.log(f'  search result total={result[0]} returned={result[1]}')

    def _send_products_impl(self, params):
        query = params.get('q', [''])[0].strip().lower()
        era = params.get('era', ['all'])[0]
        year = params.get('year', ['all'])[0]
        category = params.get('category', ['all'])[0]
        accessories = params.get('accessories', ['1'])[0]
        sort = params.get('sort', ['year_desc'])[0]
        try:
            limit = min(max(int(params.get('limit', ['48'])[0]), 1), 100)
            offset = max(int(params.get('offset', ['0'])[0]), 0)
        except ValueError:
            limit, offset = 48, 0
        conditions = ['visible_yn = 1']
        args = []
        if era != 'all':
            conditions.append('era = ?')
            args.append(era)
        categories = [item for item in category.split(',') if item and item != 'all']
        # 기본은 부품 수와 상관없이 모두 보여 줍니다. accessories=0을 주면 예전처럼 부품 수가 1개 이상인 제품만 남깁니다.
        if accessories == '0':
            # 제품 번호를 직접 검색하면 부품 수가 비어 있어도 해당 제품을 보여줍니다.
            if query and re.search(r'\d', query):
                conditions.append('(CAST(pieces AS INTEGER) > 0 OR lower(number) LIKE ?)')
                args.append(f'%{query}%')
            else:
                conditions.append('CAST(pieces AS INTEGER) > 0')
        base = "CASE WHEN instr(number, '-') > 0 THEN substr(number, 1, instr(number, '-') - 1) ELSE number END"
        if params.get('instructions', ['0'])[0] == '1':
            # has_instructions()와 같은 기준: 확인 결과가 있으면 그 값, 없으면 2015년 이후의 4~5자리 숫자 번호만 있다고 봅니다.
            conditions.append(f"(instructions_yn = 1 OR (instructions_yn IS NULL AND year >= ? AND {base} NOT GLOB '*[^0-9]*' AND length({base}) BETWEEN 1 AND 5))")
            args.append(INSTRUCTIONS_FROM_YEAR)
        if params.get('bags', ['1'])[0] == '0':
            # 포장 정보가 없어 번호로 구분합니다: 30xxx는 LEGO 폴리백, 6자리는 잡지 부록 페이퍼백·호일팩입니다.
            # 6자리 중 910xxx(BrickLink Designer Program)와 0으로 시작하는 번호(010423 등)는 상자 제품이라 남깁니다.
            # 7자리는 교육용 키트·판촉품이 섞여 있어 이름에 polybag이 들어간 제품만 뺍니다.
            # L0으로 시작하는 번호(L0002277 등)는 2025년부터 쓰이는 잡지 부록 번호이고, 이름 끝이 '... Tin]'인 제품과
            # 2D로 시작하는 번호(2D001164 Police Buggy 등, BrickLink 이름은 'Police Quad metal box')는 메탈박스 포장입니다.
            conditions.append(f"""NOT (({base} NOT GLOB '*[^0-9]*' AND ((length({base}) = 5 AND {base} LIKE '30%')
                OR (length({base}) = 6 AND {base} NOT LIKE '0%' AND {base} NOT LIKE '910%')))
                OR number GLOB 'L0[0-9]*' OR number GLOB '2D[0-9]*' OR lower(title) LIKE '%polybag%' OR lower(title) LIKE '% tin]%' OR lower(title) LIKE '%metal box%')""")
        if categories:
            all_terms = tuple(term for values in CATEGORY_TERMS.values() for term in values)
            # BrickLink 하위 테마(Technic > Fire 등)는 theme에 'Fire'만 남으므로 Rebrickable 최상위 테마도 함께 비교합니다.
            theme_text = "lower(ifnull(theme, '') || ' | ' || ifnull(root_theme, ''))"
            category_clauses = []
            for selected in categories:
                if selected == 'other':
                    excluded_numbers = list(BRICKLINK_CATEGORY_OVERRIDES) + [number for numbers in CATEGORY_EXTRA_NUMBERS.values() for number in numbers]
                    override_placeholders = ','.join('?' for _ in excluded_numbers)
                    category_clauses.append('NOT (' + ' OR '.join(f'{theme_text} LIKE ?' for _ in all_terms) + f" OR number IN ({override_placeholders}))")
                    args.extend(f'%{term}%' for term in all_terms)
                    args.extend(excluded_numbers)
                else:
                    terms = CATEGORY_TERMS.get(selected, ())
                    if terms:
                        theme_clause = ' OR '.join(f'{theme_text} LIKE ?' for _ in terms)
                        included_override_categories = {selected}
                        if selected in ('icons', 'creator'):
                            included_override_categories.add('creator_expert')
                        if selected == 'icons':
                            included_override_categories.add('modular')
                        included_numbers = [number for number, value in BRICKLINK_CATEGORY_OVERRIDES.items() if value in included_override_categories] + list(CATEGORY_EXTRA_NUMBERS.get(selected, ()))
                        override_placeholders = ','.join('?' for _ in included_numbers)
                        if included_numbers:
                            theme_clause += f" OR number IN ({override_placeholders})"
                        category_clauses.append('(' + theme_clause + ')')
                        args.extend(f'%{term}%' for term in terms)
                        args.extend(included_numbers)
            if category_clauses:
                conditions.append('(' + ' OR '.join(category_clauses) + ')')
        semantic = semantic_matches(query) if query else []
        relevance_sql, relevance_args = '', []
        if query:
            # 영어·숫자 검색은 모든 단어를 포함해야 하고, 한국어는 LLM 확장어끼리 대체어이므로 하나만 맞으면 됩니다.
            korean = bool(re.search(r'[가-힣]', query))
            term_sql, term_args = term_condition(query_terms(query), match_all=not korean)
            term_conditions = [term_sql] if term_sql else []
            args.extend(term_args)
            # 키워드가 제품명에 없어도 의미가 가까운 제품은 함께 보여줍니다.
            if semantic:
                term_conditions.append(f"number IN ({','.join('?' for _ in semantic)})")
                args.extend(semantic)
            # 검색어를 바로 옮긴 말(첫 확장어)이 맞는 제품 → 'disney' 같은 넓은 확장어만 맞는 제품 → 의미 검색으로 넓힌 제품 순으로 보여 줍니다.
            if term_sql and korean:
                direct_terms = [term for term in re.split(r'\s+', query.lower()) if term and term not in STOPWORDS] + list(auto_expand_search_terms(query)[:1])
                direct_sql, direct_args = term_condition(direct_terms)
                relevance_sql, relevance_args = f'CASE WHEN {direct_sql} THEN 0 WHEN {term_sql} THEN 1 ELSE 2 END ASC, ', direct_args + term_args
            elif term_sql and semantic:
                relevance_sql, relevance_args = f'CASE WHEN {term_sql} THEN 0 ELSE 1 END ASC, ', list(term_args)
            if term_conditions:
                conditions.append('(' + ' OR '.join(term_conditions) + ')')
        # 연도 칩은 연도를 뺀 나머지 조건에서 제품이 있는 해만 보여 주도록 연도 조건을 마지막에 붙입니다.
        year_where, year_args = ' WHERE ' + ' AND '.join(conditions), list(args)
        if year != 'all':
            try:
                args.append(int(year))
                conditions.append('year = ?')
            except ValueError:
                pass
        where = (' WHERE ' + ' AND '.join(conditions)) if conditions else ''
        if sort == 'number_asc':
            order_by = 'number_sort ASC, number ASC'
        elif sort == 'number_desc':
            order_by = 'number_sort DESC, number DESC'
        # 부품 순 정렬에서는 여러 세트를 묶은 상품이 단일 세트 사이에 섞이지 않도록 뒤로 보냅니다.
        # 적은 순에서는 부품 수 정보가 없는 제품을 맨 앞에, 많은 순에서는 맨 뒤에 둡니다.
        elif sort == 'pieces_asc':
            order_by = "CASE WHEN CAST(pieces AS INTEGER) <= 0 OR pieces = '—' THEN 1 ELSE 0 END DESC, CASE WHEN bundle_sets > 0 THEN 1 ELSE 0 END ASC, CAST(pieces AS INTEGER) ASC, number_sort ASC, number ASC"
        elif sort == 'pieces_desc':
            order_by = "CASE WHEN CAST(pieces AS INTEGER) <= 0 OR pieces = '—' THEN 1 ELSE 0 END ASC, CASE WHEN bundle_sets > 0 THEN 1 ELSE 0 END ASC, CAST(pieces AS INTEGER) DESC, number_sort ASC, number ASC"
        elif sort == 'year_asc':
            order_by = "year ASC, CASE WHEN pieces LIKE '0 %' OR pieces = '—' THEN 1 ELSE 0 END ASC, number_sort ASC, number ASC"
        else:
            order_by = "year DESC, CASE WHEN pieces LIKE '0 %' OR pieces = '—' THEN 1 ELSE 0 END ASC, number_sort ASC, number ASC"
        order_by = relevance_sql + order_by
        with span('sqlite_query', terms=query_terms(query), semantic_matches=len(semantic), filters=conditions) as query_span:
            db = connect()
            total = db.execute(f'SELECT COUNT(*) FROM products{where}', args).fetchone()[0]
            rows = db.execute(f'''SELECT number,title,theme,year,era,pieces,aliases,image,bricklink_url,bundle_sets,instructions_yn
              FROM products{where} ORDER BY {order_by} LIMIT ? OFFSET ?''', args + relevance_args + [limit, offset]).fetchall()
            years = [row[0] for row in db.execute(f'SELECT DISTINCT year FROM products{year_where} ORDER BY year', year_args)] if era != 'all' and offset == 0 else None
            db.close()
            query_span.set(total=total, returned=len(rows), result_numbers=[row['number'] for row in rows[:6]])
        items = [dict(row) for row in rows]
        known = rebrickable_numbers()
        for item in items:
            item['rebrickable'] = item['number'] in known
            item['instructions_url'] = instructions_url(item['number']) if has_instructions(item['number'], item['year'], item.pop('instructions_yn')) else None
            if item['number'] in BRICKLINK_CATEGORY_OVERRIDES:
                item['theme'] = BRICKLINK_DISPLAY_NAMES[BRICKLINK_CATEGORY_OVERRIDES[item['number']]]
        payload = {'items': items, 'total': total, 'limit': limit, 'offset': offset, 'years': years}
        body = json.dumps(payload, ensure_ascii=False).encode('utf-8')
        self.send_response(200)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(body)
        return total, len(rows)

def ask_llm(question):
    if not question:
        raise ValueError('질문을 입력해 주세요.')
    endpoint = os.getenv('AZURE_OPENAI_ENDPOINT', '').strip()
    api_key = os.getenv('AZURE_OPENAI_API_KEY', '').strip()
    api_version = os.getenv('OPENAI_API_VERSION', '').strip()
    model = os.getenv('OPENAI_MODEL', '').strip()
    if not endpoint or not api_key or not api_version or not model:
        raise RuntimeError('`.env`에 AZURE_OPENAI_ENDPOINT, AZURE_OPENAI_API_KEY, OPENAI_API_VERSION, OPENAI_MODEL을 입력해 주세요.')
    if AzureOpenAI is None:
        raise RuntimeError('openai 패키지가 설치되지 않았습니다. `pip install -r requirements.txt`를 실행해 주세요.')

    terms = query_terms(question)
    with span('sqlite_context', terms=terms) as context_span:
        term_sql, args = term_condition(terms)
        where = f' WHERE {term_sql}' if term_sql else ''
        # 의미 검색 결과를 유사도 순으로 먼저 넣고, 남는 자리를 키워드 결과로 채웁니다.
        semantic = semantic_matches(question)[:20]
        db = connect()
        by_number = {row['number']: row for row in db.execute(
            f"SELECT number,title,theme,year,pieces FROM products WHERE number IN ({','.join('?' for _ in semantic)})", semantic
        ).fetchall()} if semantic else {}
        rows = [by_number[number] for number in semantic if number in by_number]
        if where and len(rows) < 20:
            rows += [row for row in db.execute(f'''SELECT number,title,theme,year,pieces FROM products{where}
                ORDER BY number_sort ASC LIMIT 20''', args).fetchall() if row['number'] not in by_number][:20 - len(rows)]
        db.close()
        context_span.set(matches=len(rows), semantic_matches=len(semantic))
    context = '\n'.join(f"- {row['number']} | {row['title']} | {row['theme']} | {row['year']} | {row['pieces']}" for row in rows)
    if not context:
        context = '검색어와 직접 일치하는 제품이 없습니다.'

    client = AzureOpenAI(
        api_key=api_key,
        azure_endpoint=endpoint,
        api_version=api_version,
        timeout=30.0,
        max_retries=1,
    )
    with span('azure_openai', model=model, context_rows=len(rows)) as model_span:
        response = client.chat.completions.create(
            model=model,
            messages=[
                {'role': 'system', 'content': '당신은 LEGO 카탈로그 도우미입니다. 한국어로 짧고 친절하게 답하세요. 아래 SQLite 검색 결과 안에서만 제품 번호와 정보를 추천하고, 없는 내용은 추측하지 마세요. 질문이 제품 검색이면 관련 제품 번호를 3~5개와 추천 이유를 알려주세요.'},
                {'role': 'user', 'content': f'질문: {question}\n\nSQLite 검색 결과:\n{context}'},
            ],
        )
        model_span.set(response_id=getattr(response, 'id', None), usage=getattr(response, 'usage', None))
    return (response.choices[0].message.content or '').strip()

if __name__ == '__main__':
    with trace('lego-catalog', 'startup', db=str(DB_PATH.name), source=str(JSON_PATH.name)) as startup:
        plan('카탈로그 서버 시작', [('sqlite_init', 'products.json과 catalog.db 동기화'), ('http_server', '127.0.0.1:4173 대기')])
        step('sqlite_init')
        with span('sqlite_init') as init_span:
            init_db()
            init_span.set(db_bytes=DB_PATH.stat().st_size)
        startup.set(products='SQLite', db_bytes=DB_PATH.stat().st_size)
        print(f'SQLite catalog ready: {DB_PATH} ({DB_PATH.stat().st_size:,} bytes)', flush=True)
        # 새 제품만 임베딩하므로 보통 바로 끝나며, 첫 실행에도 서버는 기다리지 않고 시작합니다.
        threading.Thread(target=build_product_embeddings, daemon=True).start()
        step('http_server', 'http://127.0.0.1:4173')
        # Windows에서는 SO_REUSEADDR이 켜져 있으면 이미 실행 중인 서버와 같은 포트를 함께 잡아,
        # 새 서버를 띄워도 요청이 이전 서버로 가는 일이 생깁니다. 포트가 사용 중이면 바로 알리고 끝냅니다.
        ThreadingHTTPServer.allow_reuse_address = os.name != 'nt'
        try:
            httpd = ThreadingHTTPServer(('127.0.0.1', 4173), lambda *args, **kwargs: CatalogHandler(*args, directory=str(WEB_DIR), **kwargs))
        except OSError:
            raise SystemExit('4173 포트를 이미 다른 프로그램이 쓰고 있습니다. 먼저 실행한 server.py를 종료한 뒤 다시 실행해 주세요.')
        browser_url = 'http://127.0.0.1:4173'
        print(f'Opening browser: {browser_url}', flush=True)
        threading.Timer(0.2, webbrowser.open_new_tab, args=(browser_url,)).start()
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print('\n서버를 종료합니다.', flush=True)
        finally:
            httpd.server_close()
