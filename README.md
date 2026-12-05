# 브릭도감 (brickdex)

LEGO 제품 번호, 이름, 테마, 자연어(한국어·영어) 검색을 지원하는 로컬 카탈로그입니다. 제품 데이터는 SQLite에 저장하고, 화면에는 BrickLink 제품 페이지와 이미지가 확인된 제품만 표시합니다.

## 실행 화면

**카탈로그 목록**: 카테고리·연대 필터, 발매년도·제품 번호·부품 수 정렬, 조립설명서·포장 토글을 쓸 수 있습니다. 카드마다 조립설명서(LEGO 한국어)·BrickLink·Rebrickable 링크가 붙습니다. 아래 캡처들은 '폴리백·페이퍼백·메탈박스 제외'를 켠 화면입니다.

![카탈로그 목록](docs/screenshots/01-catalog.png)

**자연어 검색**: 한국어 검색어를 LEGO 카탈로그의 영어 표현으로 확장해 관련 제품을 찾습니다.

![자연어 제품 검색](docs/screenshots/02-search-game.png)

**한국어 검색 "포크레인"**: Excavator, Backhoe, Wheel Loader 등 관련 영어 제품명을 함께 검색합니다.

![포크레인 검색](docs/screenshots/03-search-excavator.png)

**제품 상세**: 테마, 출시 연도, 부품 수와 조립설명서·BrickLink·Rebrickable 링크를 보여 줍니다.

![제품 상세](docs/screenshots/04-detail.png)

검색 조건은 주소로도 넘길 수 있습니다. 예: `http://127.0.0.1:4173/?q=포크레인&sort=pieces_desc` (`q` 검색어, `sort` 정렬, `category` 카테고리, `era` 연대)

## 실행

```powershell
pip install -r requirements.txt
python server.py
```

서버가 시작되면 기본 브라우저가 자동으로 열립니다.

- 주소: http://127.0.0.1:4173
- 종료: `Ctrl+C`

### 처음 설치할 때 (저장소를 클론한 경우)

`data/catalog.db`와 제품 이미지(`data/images/`, 약 5GB)는 저장소에 포함되어 있지 않습니다. 클론한 뒤에는 아래 순서로 데이터를 만듭니다. 각 단계는 [데이터 갱신](#데이터-갱신)에 자세히 설명되어 있습니다.

```powershell
git clone https://github.com/pcmola/lego-catalog.git
cd lego-catalog
pip install -r requirements.txt
copy .env.example .env                   # 키 입력: REBRICKABLE_API_KEY는 필수, Azure OpenAI는 선택
python scripts/collect_rebrickable.py    # Rebrickable 수집 (약 1분)
python scripts/download_images.py        # 이미지 다운로드 (수 시간 걸릴 수 있음)
python scripts/validate_bricklink.py     # BrickLink 검증 (수 시간 걸릴 수 있음)
python server.py
```

검증 전에는 모든 제품이 `visible_yn = 0`이라 목록이 비어 있습니다. 제품 데이터 자체(`data/products.json`)는 저장소에 들어 있으므로 `merge_rebrickable.py`는 새 세트를 반영할 때만 실행하면 됩니다.

## 폴더 구조

```
lego-catalog/
├─ server.py            서버 진입점 (python server.py)
├─ trace_log.py         서버 동작·검색 과정 로그
├─ requirements.txt
├─ .env / .env.example  Azure OpenAI·Rebrickable·BrickLink 키 (.env는 저장소에 올리지 않음)
├─ web/                 화면 파일 (index.html, detail.html, app.js, detail.js, styles.css, favicon.svg)
├─ scripts/             데이터 수집·갱신 스크립트 (collect_rebrickable.py, merge_rebrickable.py, download_images.py, validate_bricklink.py, check_instructions.py, collect_bricklink.py), 화면 캡처 (capture_screenshots.py)
├─ data/                rebrickable.db, products.json, catalog.db, images/
├─ docs/screenshots/    README 실행 화면 캡처 (python scripts/capture_screenshots.py로 다시 찍기, 서버 실행 중일 때)
└─ logs/traces/         검색·요청 trace 로그 (JSONL)
```

서버는 `web/`만 웹으로 제공하고, `/images/...` 요청은 `data/images/`에서 읽습니다. `data/`의 DB와 JSON, 루트의 `.env`와 코드는 웹으로 열리지 않습니다.

## 환경 설정

`.env.example`을 `.env`로 복사한 뒤 값을 채웁니다. `.env.example`에 항목별 설명과 발급 위치가 주석으로 적혀 있습니다.

```powershell
copy .env.example .env
```

```env
AZURE_OPENAI_ENDPOINT=https://<리소스 이름>.openai.azure.com/
AZURE_OPENAI_API_KEY=
OPENAI_API_VERSION=2024-12-01-preview
# 채팅 모델 배포 이름 (검색어 확장, AI 답변)
OPENAI_MODEL=
# 임베딩 모델 배포 이름 (예: text-embedding-3-large)
OPENAI_EMBED_MODEL=
# Rebrickable API 키 (rebrickable.com > Settings > API)
REBRICKABLE_API_KEY=
# BrickLink API 키 4개 (판매자 등록 계정만 발급 가능, 선택)
BRICKLINK_CONSUMER_KEY=
BRICKLINK_CONSUMER_SECRET=
BRICKLINK_TOKEN_VALUE=
BRICKLINK_TOKEN_SECRET=
```

> 주석은 반드시 별도 줄에 씁니다. `OPENAI_MODEL=gpt-4o  # 설명`처럼 값 뒤에 붙이면 `# 설명`까지 값으로 읽힙니다. `.env`는 `.gitignore`에 들어 있어 저장소에 올라가지 않습니다.

| 설정 | 켜지는 기능 |
| --- | --- |
| 없음 | 제품 번호·이름·테마 키워드 검색, 필터, 정렬 |
| `OPENAI_MODEL` | 한국어 검색어를 영어 제품명·테마명으로 자동 확장, AI 답변(`/api/ask`) |
| `OPENAI_EMBED_MODEL` | 의미 검색: 제품명에 검색어가 없어도 뜻이 가까운 제품을 함께 표시 |
| `REBRICKABLE_API_KEY` | `scripts/collect_rebrickable.py`로 세트·테마·이미지 URL 수집 (데이터 갱신 시에만 필요) |
| `BRICKLINK_*` 4개 | `scripts/collect_bricklink.py`로 비어 있는 부품 수 채우기 (선택) |

## 시스템 구성

```mermaid
%%{init: {"htmlLabels": false, "markdownAutoWrap": false, "flowchart": {"htmlLabels": false, "wrappingWidth": 500}}}%%
flowchart LR
    subgraph Client["🖥️ 브라우저"]
        UI["index.html · app.js<br/>목록 · 검색 · 필터"]
        Detail["detail.html · detail.js<br/>제품 상세"]
    end

    subgraph Server["🐍 server.py"]
        API["/api/products<br/>/api/products/:number<br/>/api/links/:number<br/>/api/ask"]
        Builder["임베딩 빌더<br/>(백그라운드 스레드)"]
    end

    subgraph Storage["💾 data/catalog.db (SQLite)"]
        Products[("products")]
        PEmb[("product_embeddings")]
        Cache[("search_expansions<br/>query_embeddings")]
    end

    subgraph Azure["☁️ Azure OpenAI"]
        Chat["채팅 모델<br/>검색어 확장 · 답변"]
        Embed["임베딩 모델"]
    end

    UI --> API
    Detail --> API
    API --> Products
    API --> Cache
    API -.처음 보는 검색어.-> Chat
    API -.처음 보는 검색어.-> Embed
    Builder --> Embed
    Builder --> PEmb
    API --> PEmb

    classDef client fill:#EEF2FF,stroke:#6366F1,color:#312E81
    classDef server fill:#DCFCE7,stroke:#16A34A,color:#14532D
    classDef azure fill:#FFEDD5,stroke:#EA580C,color:#7C2D12
    class UI,Detail client
    class API,Builder,Products,PEmb,Cache server
    class Chat,Embed azure
```

## 검색 동작

검색은 **LLM 검색어 확장(Query Expansion)**, **키워드 매칭**, **임베딩 의미 검색**을 합친 하이브리드 검색입니다. 직접 관리하는 동의어 사전은 없고, 한국어 검색어는 LLM이 영어 표현으로 풀어 줍니다.

```mermaid
%%{init: {"htmlLabels": false, "markdownAutoWrap": false, "flowchart": {"htmlLabels": false, "wrappingWidth": 500}}}%%
flowchart TD
    Q(["🔎 검색어 입력<br/>예: 게임 관련 제품 알려줘"]) --> Debounce["입력이 0.5초 멈추거나 Enter"]
    Debounce --> Clean["불용어 제거 (제품, 알려줘 …)<br/>완성되지 않은 자음·모음 제거 (ㅇㄹ …)"]
    Clean --> Lang{"한국어?"}

    Lang -- 예 --> Expand["LLM 검색어 확장<br/>game-related products, minecraft,<br/>super mario, sonic …"]
    Expand --> KeyOR["키워드 매칭 · OR<br/>확장어 중 하나라도 일치"]
    Expand --> First["첫 확장어 = 직접 번역"]

    Lang -- 아니오 --> Num{"세 자리 이상<br/>숫자 포함?"}
    Num -- 예 --> KeyAND
    Num -- 아니오 --> KeyAND["키워드 매칭 · AND<br/>모든 단어 일치"]
    Num -- 아니오 --> Self["검색어 자체"]

    First --> Vec["임베딩 → 코사인 유사도<br/>10위 점수 − 0.07 이상, 최대 60개"]
    Self --> Vec

    KeyOR --> Merge["합집합"]
    KeyAND --> Merge
    Vec --> Merge
    Merge --> Filter["필터: 노출 제품 · 카테고리 · 연대 ·<br/>조립설명서 · 폴리백·페이퍼백·메탈박스"]
    Filter --> Sort["정렬<br/>검색어 직접 일치 → 넓은 확장어 → 의미 검색 순<br/>각 묶음 안에서는 선택한 정렬, 부품 순은 묶음 상품을 뒤로"]
    Sort --> Result(["📦 결과 카드"])

    classDef step fill:#DCFCE7,stroke:#16A34A,color:#14532D
    classDef ai fill:#FFEDD5,stroke:#EA580C,color:#7C2D12
    classDef done fill:#EEF2FF,stroke:#6366F1,color:#312E81
    class Q,Debounce,Clean,Lang,Num,KeyOR,KeyAND,First,Self,Merge,Filter,Sort step
    class Expand,Vec ai
    class Result done
```

### 키워드 매칭

- 제품명·테마·별칭은 **단어 단위**로 비교합니다. `train`이 `Trainer`, `Training`에는 걸리지 않고, 복수형 `trains`는 허용합니다.
- 한국어 검색어는 LLM 확장 결과로 찾습니다. 예: `기차` → `train`, `passenger train`, `cargo train`, `freight train`
- 제품 번호는 부분 일치로 비교합니다. `10305`로 `10305-1`을 찾을 수 있습니다.
- 영어·숫자 검색은 모든 단어를 포함해야 합니다(`fire truck` → 소방차만). 한국어 검색은 LLM 확장어끼리 서로 대체어라서 하나만 맞으면 됩니다.
- `WALL•E`처럼 가운데 점(`•`)을 쓴 제품명은 하이픈으로 바꿔 비교하므로 `wall-e`로도 찾습니다.
- 이름만으로 찾기 어려운 제품은 `aliases`에 검색어를 직접 넣습니다. 예: 42068 Airport Rescue Vehicle → `소방차 fire truck airport fire`. `aliases`는 키워드 검색에만 쓰이고 상세 화면에는 보이지 않습니다.

### 결과 순서

검색어가 있으면 결과를 세 묶음으로 나눠 보여 주고, 각 묶음 안에서는 화면에서 고른 정렬을 따릅니다. 결과 개수는 바뀌지 않고 순서만 바뀝니다.

1. 검색어 자체나 LLM의 첫 번째 확장어(검색어를 바로 옮긴 말)가 맞는 제품. 예: `월e` → `wall-e`
2. `disney`, `pixar`처럼 넓은 확장어만 맞는 제품
3. 의미 검색으로 넓힌 제품. 예: `고흐` → 모네·클림트 작품

LLM 확장 지시문은 `중장비`처럼 여러 종류를 묶는 말을 `mobile crane` 같은 구 대신 `crane`, `excavator`처럼 제품명에 그대로 쓰이는 한 단어로 풀도록 합니다. 지시문을 바꾸기 전에 저장된 확장 결과는 `search_expansions`에 그대로 남으므로, 다시 만들려면 아래 캐시 초기화를 씁니다.

### 의미 검색

- 서버가 시작되면 백그라운드에서 노출 제품(`visible_yn = 1`)의 `제품명 | 테마`를 512차원으로 임베딩해 `product_embeddings`에 저장합니다. 처음에는 약 1분이 걸리고, 이후에는 새로 추가되거나 이름이 바뀐 제품만 다시 계산합니다.
- `aliases`는 잡음이 많아 임베딩에 넣지 않습니다.
- 한국어 원문을 그대로 임베딩하면 정확도가 낮아서, LLM이 옮긴 영어 표현을 임베딩합니다.
- 제품 번호가 들어간 검색은 정확한 결과를 원하는 경우이므로 의미 검색으로 넓히지 않습니다.

### 알려진 한계: 엉뚱한 제품이 섞일 때

LLM 확장과 의미 검색은 관련 제품을 놓치지 않는 대신, 관계없는 제품도 함께 가져올 수 있습니다. 그래서 결과 개수 옆에 "AI 검색 결과는 정확하지 않을 수 있습니다."를 표시합니다.

예: `복엽기`(2026년 11월 확인)

- LLM이 `biplane` 외에 `sopwith camel`, `daredevil stunt plane`, `bi-wing baron`, `adventurers`까지 확장했고, 의미 검색이 58개를 더해 결과가 77개가 됐습니다. Adventurers 테마의 자동차·뗏목처럼 복엽기가 아닌 제품이 섞였습니다.
- `복엽기 → biplane`만 검색하도록 제한해 봤지만 원래 나오던 복엽기 제품까지 빠져서 되돌렸습니다.
- 후보 제품 이미지를 채팅 모델로 판별해 걸러 내는 방법도 넣어 봤지만, 판별이 정확하지 않아 뺐습니다.
- 지금은 검색 방식은 그대로 두고 안내 문구만 표시합니다. 특정 검색어의 결과가 계속 이상하면 해당 검색어의 확장 캐시를 지우고(아래 [검색 캐시](#검색-캐시)) 다시 검색하거나, 찾아야 할 제품의 `aliases`에 검색어를 직접 넣습니다.

### 검색 캐시

처음 보는 검색어만 Azure OpenAI를 호출하고, 결과는 DB와 서버 메모리에 저장합니다. 같은 검색어는 서버를 재시작해도 API를 다시 호출하지 않습니다.

| 테이블 | 내용 |
| --- | --- |
| `search_expansions` | 검색어 → LLM 확장 결과 (`query`, `terms`) |
| `query_embeddings` | 검색어 임베딩 벡터 (`query`, `model`, `dimensions`, `vector`) |
| `product_embeddings` | 제품 임베딩 (`number`, `source_hash`, `model`, `dimensions`, `vector`) |

캐시 확인과 초기화:

```powershell
python -X utf8 -c "import sqlite3; c=sqlite3.connect('data/catalog.db'); [print(r) for r in c.execute('SELECT query, terms FROM search_expansions ORDER BY query')]"
```

```sql
DELETE FROM search_expansions WHERE query = '겨';             -- 잘못된 확장 하나 지우기
DELETE FROM search_expansions; DELETE FROM query_embeddings;  -- 검색어 캐시 전체 초기화
```

캐시를 지운 뒤에는 서버를 재시작해야 합니다. 서버 메모리의 캐시(`AUTO_SEARCH_CACHE`, `QUERY_EMBED_CACHE`)는 재시작 전까지 유지됩니다. VS Code의 SQLite Viewer 확장이나 DB Browser for SQLite로 `data/catalog.db`를 열어 표로 볼 수도 있습니다.

## 데이터 흐름

```mermaid
%%{init: {"htmlLabels": false, "markdownAutoWrap": false, "themeVariables": {"fontSize": "18px"}, "flowchart": {"htmlLabels": false, "wrappingWidth": 500, "padding": 14}}}%%
flowchart TB
    API(["Rebrickable API v3<br/>세트 · 테마 · 이미지 URL"]) -->|collect_rebrickable.py| RB[("data/rebrickable.db")]
    CSV(["Rebrickable 다운로드 CSV<br/>inventories · inventory_sets"]) -->|collect_rebrickable.py| RB
    RB -->|merge_rebrickable.py| JSON["data/products.json"]
    RB -->|"download_images.py<br/>공식 이미지 URL 우선,<br/>없으면 Brickset"| Images["data/images/"]
    Images --> JSON
    JSON -->|"server.py 시작 시<br/>JSON이 DB보다 최신이면<br/>재생성"| DB[("data/catalog.db<br/>products")]
    BL(["BrickLink<br/>제품 페이지"]) -->|validate_bricklink.py| Visible["visible_yn"]
    Visible --> DB
    LG(["LEGO.com<br/>조립설명서 페이지"]) -->|check_instructions.py| Instr["instructions_yn"]
    Instr --> DB
    RB -->|"server.py 시작 시"| Bundle["bundle_sets<br/>image_source<br/>root_theme"]
    Bundle --> DB
    DB -->|"백그라운드 임베딩"| Emb[("product_embeddings")]

    classDef source fill:#EEF2FF,stroke:#6366F1,color:#312E81
    classDef store fill:#DCFCE7,stroke:#16A34A,color:#14532D
    classDef derived fill:#FFEDD5,stroke:#EA580C,color:#7C2D12
    class API,CSV,BL,LG source
    class RB,JSON,Images,DB,Emb store
    class Visible,Bundle,Instr derived
```

- Rebrickable API에는 전체 인벤토리를 한 번에 받는 기능이 없어서, 묶음 구성(`inventories`, `inventory_sets`)만 Rebrickable이 공개하는 다운로드 CSV를 씁니다. 키는 필요 없습니다.
- 제품 페이지 HTML을 읽는 스크래핑은 BrickLink 존재 여부 검증(`validate_bricklink.py`)과 상세 화면의 BrickLink 링크 확인에만 남아 있습니다. Rebrickable 링크는 `rebrickable.db`에 세트가 있는지로 판단합니다.
- `products.json`이 DB보다 최신이라 DB를 재생성할 때도 `visible_yn`, `bundle_sets`, `image_source`, `instructions_yn`은 기존 DB 값을 보존합니다. 새로 추가된 제품만 `visible_yn = 0`으로 시작하므로, 새 제품을 보이게 하려면 `validate_bricklink.py`를 실행합니다.

## 데이터 구조

### `products` 테이블

| 컬럼 | 설명 |
| --- | --- |
| `number` | LEGO 제품 번호 |
| `title`, `theme`, `year`, `era` | 제품 이름, 테마, 출시 연도, 연대 필터용 값 |
| `pieces` | 부품 수. `N pcs` 또는 `—` 형식으로 정규화 |
| `aliases` | 검색용 별칭 |
| `image`, `image_source` | 이미지 경로와 출처 |
| `api_source` | 제품 정보 출처 (현재 Rebrickable 병합 데이터는 `rebrickable`) |
| `bricklink_url` | BrickLink 카탈로그 URL |
| `visible_yn` | BrickLink 페이지와 실제 이미지가 모두 있으면 `1` |
| `bundle_sets` | 함께 포장된 하위 세트 수. 2개 이상이면 묶음 상품, 아니면 `0` |
| `instructions_yn` | LEGO 조립설명서 PDF 존재 여부. `1` 있음, `0` 없음, `NULL` 미확인 |
| `root_theme` | Rebrickable 최상위 테마. `theme`이 `Fire`처럼 하위 테마 이름만 남은 제품도 카테고리(테크닉 등)에 포함하기 위해 씀 |
| `number_sort` | 제품 번호 숫자 정렬용 내부 값 |

- 컬럼 설명은 `column_comments` 테이블에도 기록됩니다. 새 컬럼을 추가할 때는 반드시 `server.py`의 `COLUMN_COMMENTS`에도 설명을 추가합니다.
- `pieces`는 JSON을 가져올 때 `normalize_pieces()`로 정규화합니다. 원본의 `5,195 pcs`, `291.0 pcs`, `-1.0 pcs` 같은 값이 정렬을 틀어지게 하기 때문입니다.
- `bundle_sets`는 서버 시작 시 `data/rebrickable.db`의 인벤토리(`inventory_sets`)로 계산합니다. "세트 + 보관함"처럼 하위 세트가 1개인 구성은 묶음으로 보지 않습니다.
- 목록 API는 `visible_yn = 1`인 제품만 반환하므로, 화면 로딩 중 외부 링크를 제품별로 확인하지 않습니다.
- 조립설명서 링크는 `instructions_yn = 1`이면 표시합니다. 미확인(`NULL`)이면 2015년 이후이면서 번호가 4자리 또는 5자리 숫자인 제품에만 표시합니다. 6자리 이상 번호는 잡지 부록·폴리백·판촉품이라 거의 설명서가 없기 때문입니다(전수 확인 1,418개 중 6개만 있음). 2015년 이후 노출 제품은 2026년 10월에 모두 확인해서 현재 미확인은 없습니다. 4자리·5자리 번호도 약 10%(5,892개 중 582개)는 설명서가 없었습니다(예: 9090 XL Bulk Set, 2015년 듀플로 일부).
- `root_theme`은 서버 시작 시 `data/rebrickable.db`의 테마 계층에서 최상위 테마를 찾아 채웁니다. 카테고리 필터는 `theme`과 `root_theme`을 함께 비교하고, '기타'도 같은 기준으로 제외합니다.
- 카테고리는 저장된 값이 아니라 검색할 때마다 `theme`·`root_theme`을 `server.py`의 `CATEGORY_TERMS`(카테고리별 단어 목록)와 비교해 정합니다. 번호로 직접 지정한 예외는 `BRICKLINK_CATEGORY_OVERRIDES`(표시 테마까지 바꿈)와 `CATEGORY_EXTRA_NUMBERS`(테마는 그대로 두고 카테고리에만 더함, 예: 다른 테마로 분류된 꽃 장식 세트를 식물에 포함)에 있습니다. 카테고리마다 따로 비교하므로 한 제품이 여러 카테고리에 동시에 나올 수 있습니다. 예: 8010 Darth Vader(Technic > Star Wars)는 테크닉과 스타워즈 양쪽, 11371 Shopping Street는 아이콘과 모듈러 양쪽.
- '아이콘'에는 Modular Buildings도 포함합니다. BrickLink는 모듈러를 Icons의 하위 분류로 두지만 Rebrickable은 별도 최상위 테마로 두기 때문입니다.
- 설명서 주소는 `-1`, `-2`를 뗀 기본 번호로 만들기 때문에, `1250-1`(1999)과 `1250-2`(1955)처럼 기본 번호가 겹치면 LEGO 페이지는 최신 제품의 설명서를 보여 줍니다. 그래서 확인 스크립트는 기본 번호가 겹치는 제품 중 가장 최신 제품에만 `instructions_yn = 1`을 남기고, 더 오래된 제품은 `0`으로 바꿉니다.

## 데이터 갱신

`.env`에 `REBRICKABLE_API_KEY`를 넣은 뒤 아래 순서로 실행합니다.

**1. Rebrickable 수집**: API v3로 테마와 세트 전체(약 26페이지)를 받고, 묶음 구성 CSV를 내려받아 `data/rebrickable.db`를 만듭니다. Rebrickable 요청 한도에 맞춰 초당 1회 정도로 호출하고, 429 응답을 받으면 기다렸다가 다시 시도합니다. 수집이 끝나야 기존 DB를 교체하므로 중간에 실패해도 이전 데이터가 남습니다. API가 페이지 경계에서 같은 세트를 두 번 돌려주는 경우가 있어, 세트 번호가 겹치면 마지막에 받은 값 하나만 남깁니다.

```powershell
python scripts/collect_rebrickable.py
```

**2. 제품 데이터 병합**: `data/rebrickable.db`로 `data/products.json`을 갱신합니다.

```powershell
python scripts/merge_rebrickable.py
```

**3. 이미지 다운로드**: Rebrickable API가 알려준 공식 이미지 URL을 먼저 쓰고, 없으면 Brickset 이미지 서버를 시도합니다. 가져오지 못한 이미지는 placeholder로 표시됩니다. 이미 받은 이미지는 건너뜁니다.

```powershell
python scripts/download_images.py
```

**4. BrickLink 검증**: 서버를 종료한 뒤 실행합니다. 결과는 `products.visible_yn`에 저장됩니다. 시작할 때 `products.json`의 최신 이미지 정보를 DB에 먼저 반영하므로, 이미지 수집 직후 서버를 켜지 않고 바로 실행해도 됩니다.

```powershell
python scripts/validate_bricklink.py                # 전체 제품 (약 3만 개, 오래 걸림)
python scripts/validate_bricklink.py --only-hidden  # 숨겨진 제품 중 이미지가 있는 것만
```

`--only-hidden`은 이미 보이는 제품은 다시 확인하지 않습니다. 새 제품을 추가했거나 이미지를 새로 받은 뒤에 쓰기 좋습니다. 이미 보이는 제품의 BrickLink 페이지가 사라졌는지까지 확인하려면 전체 검증을 실행합니다.

**5. 조립설명서 확인** (선택): 화면에 보이는 제품에 LEGO 한국어 조립설명서가 있는지 확인해 `products.instructions_yn`에 저장합니다. 옵션 없이 실행하면 2015년 이전 제품만 확인합니다. LEGO 페이지는 설명서가 없어도 정상으로 열리므로, 페이지 안에 설명서 PDF 주소가 있는지로 판단합니다. 받은 페이지는 확인만 하고 저장하지 않습니다.

```powershell
python scripts/check_instructions.py            # 미확인 제품만, 1초에 1개 (약 1만 번호, 4시간 안팎)
python scripts/check_instructions.py --limit 50 # 일부만 시험
python scripts/check_instructions.py --recheck  # 이미 확인한 제품도 다시 확인
python scripts/check_instructions.py --recent        # 2015년 이후 제품 전체 (약 6천 번호, 2시간 반)
python scripts/check_instructions.py --long-numbers  # 2015년 이후 6자리 이상 번호만 (약 1,400개, 35분)
```

새 제품을 추가한 뒤에는 `--recent`로 실행하면 아직 확인하지 않은 신제품만 확인합니다. 갓 나온 제품은 LEGO가 설명서를 늦게 올리는 경우가 있어 `0`으로 기록될 수 있으니, 몇 달 뒤 `--recent --recheck`로 다시 확인하면 좋습니다.

중간에 멈춰도 결과가 25개마다 저장되므로, 다시 실행하면 남은 제품부터 이어서 확인합니다. 네트워크 오류가 난 제품은 미확인으로 남아 다음 실행 때 다시 확인합니다.

**6. BrickLink 부품 수 채우기** (선택): 화면에 보이지만 부품 수가 비어 있는 제품(예: 00-2 Weetabix Promotional House)을 BrickLink 공식 API의 구성 부품 목록으로 채웁니다. 요청마다 OAuth 1.0(HMAC-SHA1) 서명을 붙이고, 대체 부품·짝 부품·여분을 뺀 부품(PART) 수량만 더합니다. 결과는 `products.json`과 `catalog.db`에 함께 쓰고, 확인한 제품은 `bricklink_pieces` 테이블에 남겨 다시 요청하지 않습니다.

```powershell
python scripts/collect_bricklink.py --limit 3  # 먼저 3개만 시험
python scripts/collect_bricklink.py            # 전체, 1초에 1개
```

BrickLink API 키는 판매자(Seller)로 등록한 계정만 받을 수 있습니다. 일반 회원 계정으로 키 등록 페이지에 들어가면 "판매자 전용 구역" 안내가 나옵니다. API 한도는 하루 5,000회 정도입니다.

### 실행 결과 읽는 법

모든 스크립트는 진행 상황과 마지막 정리를 한글로 출력하고, 끝에 다음에 실행할 단계를 알려 줍니다. 예를 들어 이미지 다운로드가 끝나면 다음과 같이 출력합니다.

```
이미지 수집 완료: 전체 29,703개를 확인하고 결과를 data/products.json에 저장했습니다.
  - 기존 이미지 그대로 사용 (cached): 26,953
  - 새로 받거나 고해상도로 교체: 1,764 (Rebrickable 1,764, Brickset 0)
  - 저해상도 이미지 유지 (lowres_kept): 445  ← 더 좋은 이미지를 찾지 못함
  - 이미지 없음, 대체 이미지로 표시 (placeholder): 541  ← 주로 부품 박스·굿즈
다음 단계: 새 이미지가 생긴 제품을 화면에 보이게 하려면 python scripts/validate_bricklink.py 를 실행하세요.
```

| 구분 | 뜻 |
| --- | --- |
| `cached` | 이미 고해상도 이미지가 있어 다운로드하지 않음 |
| Rebrickable / Brickset | 해당 출처에서 새로 받거나 고해상도로 교체 |
| `lowres_kept` | 짧은 변 200px 미만 이미지밖에 없어 기존 것을 유지 |
| `placeholder` | 두 출처 모두 이미지가 없음 (주로 부품 박스, 의류·잡화). 이 제품은 검증을 통과하지 못해 화면에 나오지 않음 |

## 화면 기능

- 제품 번호·이름·테마·별칭·자연어 검색 (한국어 포함)
- 카테고리 필터 (Rebrickable 최상위 테마 기준으로 하위 테마까지 포함), 연대 필터, 연대 선택 후 연도 단일 선택 (현재 조건에서 제품이 있는 연도만, 한 줄에 5개씩)
- 정렬: 최신 발매년도순, 제품 번호순, 부품 많은/적은 순. 부품 적은 순에서는 부품 수 정보가 없는 제품이 맨 앞, 많은 순에서는 맨 뒤
- 부품 수 정보가 없는 제품도 기본으로 모두 표시 (주소에 `accessories=0`을 붙이면 부품 수가 1개 이상인 제품만)
- 폴리백·페이퍼백·메탈박스 제외: 포장 정보가 없어 번호로 구분. 30xxx(LEGO 폴리백), 6자리(잡지 부록, 910xxx BrickLink Designer Program과 0으로 시작하는 번호는 제외), L0·2D로 시작하는 번호(잡지 부록·메탈박스), 이름에 `polybag`·`Tin]`·`metal box`가 들어간 제품
- 조립설명서 있는 제품만: 켜면 조립설명서 링크가 있는 제품만 표시. LEGO.com이 옛 제품 설명서를 거의 제공하지 않아 1990년 이전 제품은 모두 빠짐
- 처음 목록은 40개, 더 보기는 20개씩
- 검색·필터를 바꾸는 동안 진행 막대(프로그레스 바) 표시
- 결과 개수 옆에 "AI 검색 결과는 정확하지 않을 수 있습니다." 안내 (이유는 [알려진 한계](#알려진-한계-엉뚱한-제품이-섞일-때))
- 묶음 상품 표시: 카드와 상세 화면에 "세트 N개 묶음"
- BrickLink 링크가 확인된 제품만 표시
- 카드와 상세 화면에 조립설명서(LEGO 한국어), BrickLink, Rebrickable 링크

## 주요 파일

| 파일 | 역할 |
| --- | --- |
| `server.py` | 정적 파일 서버, SQLite 초기화, 제품 검색 API, 의미 검색·검색어 확장, AI 답변, 링크 확인 |
| `trace_log.py` | 서버 동작 및 검색 과정 로그 기록 |
| `web/app.js` | 검색·필터·정렬·페이지네이션·카드 렌더링 |
| `web/index.html`, `web/styles.css` | 카탈로그 화면 구조와 스타일 |
| `web/detail.html`, `web/detail.js` | 제품 상세 화면 |
| `scripts/collect_rebrickable.py` | Rebrickable API v3·다운로드 CSV 수집, `data/rebrickable.db` 생성 |
| `scripts/merge_rebrickable.py` | `data/rebrickable.db`와 기존 제품 데이터 병합 |
| `scripts/download_images.py` | Rebrickable 공식 이미지 URL·Brickset 이미지 다운로드, placeholder 처리 |
| `scripts/validate_bricklink.py` | BrickLink 제품 페이지 검증, `visible_yn` 갱신 |
| `scripts/check_instructions.py` | LEGO 조립설명서 존재 확인, `instructions_yn` 갱신 |
| `scripts/collect_bricklink.py` | BrickLink API(OAuth 1.0)로 비어 있는 부품 수 채우기 |
| `scripts/capture_screenshots.py` | 실행 중인 서버 화면을 Playwright로 캡처해 `docs/screenshots/` 갱신 (따로 `pip install playwright`, `playwright install chromium` 필요) |

## 문제 해결

### 브라우저에 이전 화면이 보일 때

`Ctrl+F5`로 강력 새로고침합니다.

### 서버 코드를 수정한 뒤 오류가 날 때

실행 중인 서버를 `Ctrl+C`로 종료한 뒤 다시 시작합니다.

```powershell
python server.py
```

### 한국어 검색 결과가 0개일 때

영어(`car`)로는 나오는데 한국어(`자동차`)로는 0개라면 Azure OpenAI 호출이 실패한 경우가 대부분입니다. 제품 데이터가 영어라서 한국어 검색은 LLM 확장에 기대기 때문입니다.

- `.env`의 `OPENAI_MODEL`(채팅 모델 배포 이름)이 비어 있지 않은지 확인합니다.
- `OPENAI_API_VERSION`이 너무 오래되면(예: `2024-02-01`) 채팅·임베딩 호출이 모두 404를 받습니다. `.env.example`의 값이나 그보다 최신 버전으로 바꾸고 서버를 다시 시작합니다.
- 실패한 호출은 화면에 오류로 보이지 않고 결과만 0개가 되므로, `logs/traces/`의 trace 로그에서 확장어(`terms`)가 검색어 하나뿐인지 확인합니다.

### 의미 검색이 동작하지 않을 때

서버 시작 로그를 확인합니다.

- `Semantic search ready: N product embeddings`: 정상
- `Semantic search disabled`: `.env`의 `OPENAI_EMBED_MODEL` 또는 `numpy` 설치를 확인합니다.
- `Embedding stopped: …`: Azure 호출 오류입니다. 다음 서버 시작 때 남은 제품부터 다시 계산합니다.

### 데이터베이스 스키마를 갱신할 때

서버가 시작되면 `catalog.db`의 필수 컬럼을 확인하고, 필요한 경우 `products.json`을 기준으로 자동 재생성합니다. 재생성할 때 `visible_yn`, `bundle_sets`, `image_source`, `instructions_yn`은 기존 값을 보존합니다.
