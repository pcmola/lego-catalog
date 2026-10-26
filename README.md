# BRICKLOG

LEGO 제품 번호, 이름, 테마, 자연어(한국어·영어) 검색을 지원하는 로컬 카탈로그입니다. 제품 데이터는 SQLite에 저장하고, 화면에는 BrickLink 제품 페이지와 이미지가 확인된 제품만 표시합니다.

## 실행

```powershell
cd F:\sandbox\lego-catalog
pip install -r requirements.txt
python server.py
```

서버가 시작되면 기본 브라우저가 자동으로 열립니다.

- 주소: http://127.0.0.1:4173
- 종료: `Ctrl+C`

## 환경 설정

`.env.example`을 참고해 `.env`를 만듭니다.

```env
AZURE_OPENAI_ENDPOINT=
AZURE_OPENAI_API_KEY=
OPENAI_API_VERSION=
OPENAI_MODEL=          # 채팅 모델 배포 이름 (검색어 확장, AI 답변)
OPENAI_EMBED_MODEL=    # 임베딩 모델 배포 이름 (예: text-embedding-3-large)
```

| 설정 | 켜지는 기능 |
| --- | --- |
| 없음 | 제품 번호·이름·테마 키워드 검색, 필터, 정렬 |
| `OPENAI_MODEL` | 한국어 검색어를 영어 제품명·테마명으로 자동 확장, AI 답변(`/api/ask`) |
| `OPENAI_EMBED_MODEL` | 의미 검색: 제품명에 검색어가 없어도 뜻이 가까운 제품을 함께 표시 |

## 시스템 구성

```mermaid
flowchart LR
    subgraph Client["🖥️ 브라우저"]
        UI["index.html · app.js<br/>목록 · 검색 · 필터"]
        Detail["detail.html · detail.js<br/>제품 상세"]
    end

    subgraph Server["🐍 server.py"]
        API["/api/products<br/>/api/products/:number<br/>/api/ask"]
        Builder["임베딩 빌더<br/>(백그라운드 스레드)"]
    end

    subgraph Storage["💾 catalog.db (SQLite)"]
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

    classDef client fill:#FFD43B,stroke:#17233F,color:#17233F
    classDef server fill:#4C8DF6,stroke:#17233F,color:#FFFFFF
    classDef db fill:#3FB97A,stroke:#17233F,color:#FFFFFF
    classDef azure fill:#F25C54,stroke:#17233F,color:#FFFFFF
    class UI,Detail client
    class API,Builder server
    class Products,PEmb,Cache db
    class Chat,Embed azure
```

## 검색 동작

검색은 **LLM 검색어 확장(Query Expansion)**, **키워드 매칭**, **임베딩 의미 검색**을 합친 하이브리드 검색입니다. 직접 관리하는 동의어 사전은 없습니다.

```mermaid
flowchart TD
    Q["🔎 검색어 입력<br/>예: 게임 관련 제품 알려줘"] --> Debounce["입력이 0.5초 멈추거나 Enter"]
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
    Merge --> Filter["필터: 노출 제품 · 카테고리 · 연대 · 액세서리"]
    Filter --> Sort["정렬<br/>부품 순 정렬은 묶음 상품을 뒤로"]
    Sort --> Result["📦 결과 카드"]

    classDef input fill:#FFD43B,stroke:#17233F,color:#17233F
    classDef step fill:#FFF8E7,stroke:#17233F,color:#17233F
    classDef decision fill:#FFB3C1,stroke:#17233F,color:#17233F
    classDef ai fill:#F25C54,stroke:#17233F,color:#FFFFFF
    classDef keyword fill:#4C8DF6,stroke:#17233F,color:#FFFFFF
    classDef vector fill:#9B5DE5,stroke:#17233F,color:#FFFFFF
    classDef output fill:#3FB97A,stroke:#17233F,color:#FFFFFF
    class Q input
    class Debounce,Clean,First,Self,Merge,Filter,Sort step
    class Lang,Num decision
    class Expand ai
    class KeyOR,KeyAND keyword
    class Vec vector
    class Result output
```

### 키워드 매칭

- 제품명·테마·별칭은 **단어 단위**로 비교합니다. `train`이 `Trainer`, `Training`에는 걸리지 않고, 복수형 `trains`는 허용합니다.
- 제품 번호는 부분 일치로 비교합니다. `10305`로 `10305-1`을 찾을 수 있습니다.
- 영어·숫자 검색은 모든 단어를 포함해야 합니다(`fire truck` → 소방차만). 한국어 검색은 LLM 확장어끼리 서로 대체어라서 하나만 맞으면 됩니다.

### 의미 검색

- 서버가 시작되면 백그라운드에서 노출 제품(`visible_yn = 1`)의 `제품명 | 테마`를 512차원으로 임베딩해 `product_embeddings`에 저장합니다. 처음에는 약 1분이 걸리고, 이후에는 새로 추가되거나 이름이 바뀐 제품만 다시 계산합니다.
- `aliases`는 잡음이 많아 임베딩에 넣지 않습니다.
- 한국어 원문을 그대로 임베딩하면 정확도가 낮아서, LLM이 옮긴 영어 표현을 임베딩합니다.
- 제품 번호가 들어간 검색은 정확한 결과를 원하는 경우이므로 의미 검색으로 넓히지 않습니다.

### 검색 캐시

처음 보는 검색어만 Azure OpenAI를 호출하고, 결과는 DB와 서버 메모리에 저장합니다. 같은 검색어는 서버를 재시작해도 API를 다시 호출하지 않습니다.

| 테이블 | 내용 |
| --- | --- |
| `search_expansions` | 검색어 → LLM 확장 결과 (`query`, `terms`) |
| `query_embeddings` | 검색어 임베딩 벡터 (`query`, `model`, `dimensions`, `vector`) |
| `product_embeddings` | 제품 임베딩 (`number`, `source_hash`, `model`, `dimensions`, `vector`) |

캐시 확인과 초기화:

```powershell
python -X utf8 -c "import sqlite3; c=sqlite3.connect('catalog.db'); [print(r) for r in c.execute('SELECT query, terms FROM search_expansions ORDER BY query')]"
```

```sql
DELETE FROM search_expansions WHERE query = '겨';             -- 잘못된 확장 하나 지우기
DELETE FROM search_expansions; DELETE FROM query_embeddings;  -- 검색어 캐시 전체 초기화
```

캐시를 지운 뒤에는 서버를 재시작해야 합니다. 서버 메모리의 캐시(`AUTO_SEARCH_CACHE`, `QUERY_EMBED_CACHE`)는 재시작 전까지 유지됩니다. VS Code의 SQLite Viewer 확장이나 DB Browser for SQLite로 `catalog.db`를 열어 표로 볼 수도 있습니다.

## 데이터 흐름

```mermaid
flowchart LR
    RB[("%TEMP%\rb.db<br/>Rebrickable export")] -->|merge_rebrickable.py| JSON["products.json"]
    IMG["Brickset · Rebrickable<br/>이미지 URL"] -->|download_images.py| Images["images/"]
    Images --> JSON
    JSON -->|"server.py 시작 시<br/>JSON이 DB보다 최신이면 재생성"| DB[("catalog.db<br/>products")]
    BL["BrickLink<br/>제품 페이지"] -->|validate_bricklink.py| Visible["visible_yn"]
    Visible --> DB
    RB -->|"server.py 시작 시"| Bundle["bundle_sets<br/>image_source"]
    Bundle --> DB
    DB -->|"백그라운드 임베딩"| Emb[("product_embeddings")]

    classDef source fill:#FFD43B,stroke:#17233F,color:#17233F
    classDef script fill:#4C8DF6,stroke:#17233F,color:#FFFFFF
    classDef store fill:#3FB97A,stroke:#17233F,color:#FFFFFF
    classDef derived fill:#9B5DE5,stroke:#17233F,color:#FFFFFF
    class RB,IMG,BL source
    class JSON,Images store
    class DB,Emb store
    class Visible,Bundle derived
```

> **주의:** `visible_yn`(BrickLink 검증 결과)은 `catalog.db`에만 있고 `products.json`에는 없습니다. `products.json`을 수정해 DB보다 최신이 되면 서버 시작 시 DB가 재생성되면서 모든 제품이 숨겨집니다. 이 경우 `validate_bricklink.py`를 다시 실행해야 합니다. JSON을 직접 고칠 때는 DB에도 같은 변경을 반영하고, DB 수정 시각이 더 최신인지 확인하세요.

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
| `number_sort` | 제품 번호 숫자 정렬용 내부 값 |

- 컬럼 설명은 `column_comments` 테이블에도 기록됩니다. 새 컬럼을 추가할 때는 반드시 `server.py`의 `COLUMN_COMMENTS`에도 설명을 추가합니다.
- `pieces`는 JSON을 가져올 때 `normalize_pieces()`로 정규화합니다. 원본의 `5,195 pcs`, `291.0 pcs`, `-1.0 pcs` 같은 값이 정렬을 틀어지게 하기 때문입니다.
- `bundle_sets`는 서버 시작 시 Rebrickable 인벤토리(`inventory_sets`)로 계산합니다. "세트 + 보관함"처럼 하위 세트가 1개인 구성은 묶음으로 보지 않습니다.
- 목록 API는 `visible_yn = 1`인 제품만 반환하므로, 화면 로딩 중 외부 링크를 제품별로 확인하지 않습니다.

## 데이터 갱신

Rebrickable export(`%TEMP%\rb.db`)로 `products.json`을 갱신합니다.

```powershell
python merge_rebrickable.py
```

이미지를 다시 다운로드합니다. Brickset·Rebrickable 후보 URL 순서로 시도하고, 가져오지 못한 이미지는 placeholder로 표시됩니다.

```powershell
python download_images.py
```

BrickLink 제품 페이지 존재 여부를 검증합니다. 서버를 종료한 뒤 실행하며, 결과는 `products.visible_yn`에 저장됩니다.

```powershell
python validate_bricklink.py
```

## 화면 기능

- 제품 번호·이름·테마·별칭·자연어 검색 (한국어 포함)
- 카테고리 필터, 연대 필터, 연대 선택 후 연도 단일 선택
- 정렬: 최신 발매년도순, 제품 번호순, 부품 많은/적은 순
- 액세서리 포함 여부 (기본은 부품 수가 있는 제품만)
- 묶음 상품 표시: 카드와 상세 화면에 "세트 N개 묶음"
- BrickLink 링크가 확인된 제품만 표시

## 주요 파일

| 파일 | 역할 |
| --- | --- |
| `server.py` | 정적 파일 서버, SQLite 초기화, 제품 검색 API, 의미 검색·검색어 확장, AI 답변, 링크 확인 |
| `app.js` | 검색·필터·정렬·페이지네이션·카드 렌더링 |
| `index.html`, `styles.css` | 카탈로그 화면 구조와 스타일 |
| `detail.html`, `detail.js` | 제품 상세 화면 |
| `merge_rebrickable.py` | Rebrickable export와 기존 제품 데이터 병합 |
| `download_images.py` | 제품 이미지 다운로드 및 placeholder 처리 |
| `validate_bricklink.py` | BrickLink 제품 페이지 검증, `visible_yn` 갱신 |
| `trace_log.py` | 서버 동작 및 검색 과정 로그 기록 |

## 문제 해결

### 브라우저에 이전 화면이 보일 때

`Ctrl+F5`로 강력 새로고침합니다.

### 서버 코드를 수정한 뒤 오류가 날 때

실행 중인 서버를 `Ctrl+C`로 종료한 뒤 다시 시작합니다.

```powershell
python server.py
```

### 의미 검색이 동작하지 않을 때

서버 시작 로그를 확인합니다.

- `Semantic search ready: N product embeddings`: 정상
- `Semantic search disabled`: `.env`의 `OPENAI_EMBED_MODEL` 또는 `numpy` 설치를 확인합니다.
- `Embedding stopped: …`: Azure 호출 오류입니다. 다음 서버 시작 때 남은 제품부터 다시 계산합니다.

### 데이터베이스 스키마를 갱신할 때

서버가 시작되면 `catalog.db`의 필수 컬럼을 확인하고, 필요한 경우 `products.json`을 기준으로 자동 재생성합니다. 재생성하면 `visible_yn`이 초기화되므로 위의 주의 사항을 참고하세요.
