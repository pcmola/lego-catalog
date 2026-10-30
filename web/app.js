const grid = document.querySelector('#catalogGrid');
const search = document.querySelector('#search');
const empty = document.querySelector('#emptyState');
const loadMore = document.querySelector('#loadMore');
const endOfList = document.querySelector('#endOfList');
const resultCount = document.querySelector('#resultCount');
const categoryFilter = document.querySelector('#categoryFilter');
const includeAccessories = document.querySelector('#includeAccessories');
const accessoryLabel = document.querySelector('#accessoryLabel');
const instructionsOnly = document.querySelector('#instructionsOnly');
const categoryNames = [['ninjago','닌자고'],['city','시티'],['technic','테크닉'],['friends','프렌즈'],['icons','아이콘 (크리에이터 익스퍼트)'],['ideas','아이디어'],['mindstorms','마인드스톰'],['castle','캐슬'],['classic','클래식'],['brickheadz','브릭헤즈'],['creator','크리에이터'],['modular','모듈러'],['disney','디즈니'],['starwars','스타워즈'],['bionicle','바이오니클'],['duplo','듀플로'],['superheroes','슈퍼히어로'],['speedchampions','스피드챔피언'],['minifigures','미니피겨'],['other','기타']].sort((a, b) => {
  if (a[0] === 'other') return 1;
  if (b[0] === 'other') return -1;
  return a[1].localeCompare(b[1], 'ko');
});
const categoryLabel = document.createElement('span');
categoryLabel.className = 'controls-label';
categoryLabel.id = 'categoryLabel';
categoryLabel.textContent = '카테고리';
const categoryChecks = document.createElement('div');
categoryChecks.className = 'category-checks';
categoryChecks.setAttribute('role', 'group');
categoryChecks.setAttribute('aria-labelledby', 'categoryLabel');
categoryChecks.innerHTML = `<label class="chip chip-all"><input type="checkbox" value="all" checked><span>전체 선택</span></label>${categoryNames.map(([value, label]) => `<label class="chip"><input type="checkbox" value="${value}"><span>${label}</span></label>`).join('')}`;
categoryFilter.closest('.category-select-wrap').replaceWith(categoryLabel, categoryChecks);
const sortYearButton = document.querySelector('#sortYearButton');
const sortNumberButton = document.querySelector('#sortNumberButton');
const sortPiecesButton = document.querySelector('#sortPiecesButton');
const backToTop = document.querySelector('#backToTop');
const yearFilters = document.querySelector('#yearFilters');
const eraButtons = [...document.querySelectorAll('.pill')];
let activeEra = 'all';
let activeYear = 'all';
// 현재 조건에서 제품이 있는 연도 목록(서버 응답의 years)입니다. 연대를 바꾸면 다시 받습니다.
let availableYears = null;
let activeCategories = 'all';
let sortMode = 'year_desc';
let yearDirection = 'desc';
let offset = 0;
let total = 0;
let requestId = 0;
let isLoading = false;
let fillTimer = null;
let pendingLinkChecks = 0;
const PAGE_SIZE = 20;
// 처음 목록은 40개를 보여 주고, 더 보기는 PAGE_SIZE만큼 불러옵니다.
const FIRST_PAGE_SIZE = 40;
let firstPageFillComplete = false;
let firstPageFillInProgress = false;
const CATALOG_STATE_KEY = 'brickdex.catalogState';
const IMAGE_CACHE_VERSION = '20261026-hq2';
const imageUrl = value => `${value}${String(value).includes('?') ? '&' : '?'}v=${IMAGE_CACHE_VERSION}`;
const classicEraButton = document.querySelector('[data-era="classic"]');
if (classicEraButton) classicEraButton.textContent = '~70s';

function updateResultCount() {
  const visible = grid.querySelectorAll('.set-card:not([hidden])').length;
  resultCount.textContent = `현재 표시 ${visible.toLocaleString()}개 / 전체 ${total.toLocaleString()}개`;
}

function updateAccessoryLabel() {
  accessoryLabel.innerHTML = '<strong>부품수 정보 없는 제품 포함</strong>';
}

function saveCatalogState() {
  sessionStorage.setItem(CATALOG_STATE_KEY, JSON.stringify({
    search: search.value,
    activeEra,
    activeYear,
    activeCategories,
    includeAccessories: includeAccessories.checked,
    instructionsOnly: instructionsOnly.checked,
    sortMode,
    yearDirection,
    scrollY: window.scrollY,
  }));
}

function restoreCatalogState() {
  let state;
  try {
    state = JSON.parse(sessionStorage.getItem(CATALOG_STATE_KEY) || 'null');
  } catch (_) {
    state = null;
  }
  if (state) {
    sessionStorage.removeItem(CATALOG_STATE_KEY);
  } else {
    // 검색 결과를 링크로 공유할 수 있도록 /?q=기차&sort=pieces_desc&category=city&era=2020s 형태의 주소도 받습니다.
    const params = new URLSearchParams(location.search);
    if (!['q', 'sort', 'category', 'era'].some(key => params.has(key))) return null;
    state = {search: params.get('q') || '', sortMode: params.get('sort') || 'year_desc', activeCategories: params.get('category') || 'all', activeEra: params.get('era') || 'all'};
  }
  search.value = state.search || '';
  activeEra = state.activeEra || 'all';
  activeYear = state.activeYear || 'all';
  activeCategories = state.activeCategories || 'all';
  sortMode = state.sortMode || 'year_desc';
  yearDirection = state.yearDirection || (sortMode === 'year_asc' ? 'asc' : 'desc');
  includeAccessories.checked = Boolean(state.includeAccessories);
  instructionsOnly.checked = Boolean(state.instructionsOnly);
  updateAccessoryLabel();
  eraButtons.forEach(button => button.classList.toggle('active', button.dataset.era === activeEra));
  showYearFilters(activeEra);
  categoryChecks.querySelectorAll('input').forEach(input => {
    input.checked = input.value === activeCategories || (activeCategories === 'all' && input.value === 'all');
  });
  sortYearButton.classList.toggle('active', sortMode.startsWith('year_'));
  sortNumberButton.classList.toggle('active', sortMode.startsWith('number_'));
  sortPiecesButton.classList.toggle('active', sortMode.startsWith('pieces_'));
  if (sortMode.startsWith('pieces_')) {
    sortPiecesButton.innerHTML = `${sortMode === 'pieces_asc' ? '부품 적은 순' : '부품 많은 순'} <span>${sortMode === 'pieces_asc' ? '↑' : '↓'}</span>`;
  }
  return state;
}

function queuePageFill() {
  clearTimeout(fillTimer);
  fillTimer = setTimeout(() => {
    const visible = grid.querySelectorAll('.set-card:not([hidden])').length;
    if (!firstPageFillComplete && !firstPageFillInProgress && !isLoading && pendingLinkChecks === 0 && visible < FIRST_PAGE_SIZE && offset < total) {
      firstPageFillInProgress = true;
      loadProducts(false, Math.min(FIRST_PAGE_SIZE - visible, total - offset));
    }
  }, 250);
}

const eraYearRanges = {
  classic: [1950, 1979],
  '80s': [1980, 1989],
  '90s': [1990, 1999],
  '2000s': [2000, 2009],
  '2010s': [2010, 2019],
  '2020s': [2020, Math.min(new Date().getFullYear(), 2029)],
};

function showYearFilters(era) {
  if (era === 'all' || !eraYearRanges[era]) {
    activeYear = 'all';
    yearFilters.hidden = true;
    yearFilters.innerHTML = '';
    return;
  }
  // 서버가 알려 준 연도가 오기 전에는 칩을 그리지 않아, 제품 없는 해가 잠깐 보였다 사라지지 않게 합니다.
  if (!availableYears) {
    yearFilters.hidden = true;
    return;
  }
  // 상세 연도는 정렬 방식과 상관없이 항상 오래된 해부터 보여 줍니다.
  const years = [...availableYears].sort((a, b) => a - b);
  yearFilters.innerHTML = years.map(year =>
    `<button class="pill year-pill${year === Number(activeYear) ? ' active' : ''}" data-year="${year}">${year}</button>`
  ).join('');
  yearFilters.hidden = false;
  yearFilters.querySelectorAll('[data-year]').forEach(button => button.addEventListener('click', () => {
    yearFilters.querySelector('.active')?.classList.remove('active');
    // 이미 선택한 연도를 다시 누르면 연대 전체로 돌아갑니다.
    activeYear = activeYear === button.dataset.year ? 'all' : button.dataset.year;
    if (activeYear !== 'all') button.classList.add('active');
    updateAccessoryLabel();
    refresh();
  }));
}

function cardMarkup(set) {
  const bricklink = set.bricklink_url ? `<a href="${set.bricklink_url}" target="_blank" rel="noreferrer">BrickLink ↗</a>` : '';
  const instructions = set.instructions_url ? `<a href="${set.instructions_url}" target="_blank" rel="noreferrer">조립설명서 ↗</a>` : '';
  // 상세 화면과 같이 Rebrickable 수집 DB에 있는 세트만 링크를 보여 줍니다.
  const rebrickable = set.rebrickable ? `<a href="https://rebrickable.com/sets/${encodeURIComponent(set.number)}/" target="_blank" rel="noreferrer">Rebrickable ↗</a>` : '';
  return `<article class="set-card" data-detail="${encodeURIComponent(set.number)}" tabindex="0" aria-label="${set.title} 상세 보기">
    <div class="card-image"><span class="image-status">이미지 로딩 중…</span><span class="card-number">NO. ${set.number}</span><span class="card-era">${set.year}</span>
      <img src="${imageUrl(set.image)}" alt="LEGO ${set.number} ${set.title}" loading="lazy" onload="this.parentElement.querySelector('.image-status').hidden=true" onerror="this.hidden=true;this.parentElement.querySelector('.image-status').textContent='이미지 없음'" />
    </div><div class="card-info"><div><h3 class="card-title">${set.title}</h3><div class="card-meta">${set.theme || 'LEGO'} · ${set.pieces || '—'}${set.bundle_sets ? ` · 세트 ${set.bundle_sets}개 묶음` : ''}</div><div class="card-links">${instructions}${bricklink}${rebrickable}</div></div><span class="card-year">${set.year}</span></div>
  </article>`;
}

async function hydrateLinks(card) {
  const links = card.querySelector('.card-links');
  if (!links || links.dataset.loaded) return;
  links.dataset.loaded = 'true';
  const image = card.querySelector('.card-image img');
  const imageSource = image?.getAttribute('src') || '';
  const hasImage = Boolean(imageSource && !imageSource.startsWith('?') && !imageSource.toLowerCase().includes('placeholder'));
  card.hidden = true;
  try {
    const number = decodeURIComponent(links.dataset.number);
    const response = await fetch(`/api/links/${encodeURIComponent(number)}`);
    if (!response.ok) return;
    const available = await response.json();
    const bricklink = available.bricklink ? `<a href="https://www.bricklink.com/v2/catalog/catalogitem.page?S=${encodeURIComponent(number)}" target="_blank" rel="noreferrer">BrickLink ↗</a>` : '';
    const rebrickable = available.rebrickable ? `<a href="https://rebrickable.com/sets/${encodeURIComponent(number)}/" target="_blank" rel="noreferrer">Rebrickable ↗</a>` : '';
    links.innerHTML = bricklink + rebrickable;
    links.dataset.hasBricklink = String(Boolean(bricklink));
    if (bricklink) card.hidden = false;
    else if (!bricklink) card.remove();
    updateResultCount();
  } catch (error) { console.debug('link check failed', error); }
  finally {
    pendingLinkChecks = Math.max(0, pendingLinkChecks - 1);
    if (pendingLinkChecks === 0) {
      if (firstPageFillInProgress) {
        firstPageFillInProgress = false;
        firstPageFillComplete = grid.querySelectorAll('.set-card:not([hidden])').length >= FIRST_PAGE_SIZE || offset >= total;
      }
      queuePageFill();
    }
  }
}

function bindCards() {
  grid.querySelectorAll('.set-card:not([data-bound])').forEach(card => {
    card.dataset.bound = 'true';
    const openDetail = event => {
      if (event.target.closest('a')) return;
      saveCatalogState();
      location.href = `/detail.html?set=${card.dataset.detail}`;
    };
    card.addEventListener('click', openDetail);
    card.addEventListener('keydown', event => { if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); openDetail(event); } });
  });
}

async function loadProducts(reset = false, batchLimit = reset ? FIRST_PAGE_SIZE : PAGE_SIZE) {
  if (!reset && isLoading) return;
  if (reset) {
    offset = 0;
    firstPageFillComplete = false;
    firstPageFillInProgress = false;
    grid.innerHTML = '';
    resultCount.textContent = '검색 조건을 적용하는 중...';
    empty.textContent = '제품 목록을 준비하는 중...';
    empty.hidden = false;
    loadMore.hidden = true;
    endOfList.hidden = true;
  }
  const currentRequest = ++requestId;
  isLoading = true;
    const params = new URLSearchParams({q: search.value.trim(), era: activeEra, year: activeYear, category: activeCategories, accessories: includeAccessories.checked ? '1' : '0', instructions: instructionsOnly.checked ? '1' : '0', sort: sortMode, limit: String(batchLimit), offset: String(offset)});
  try {
    const response = await fetch(`/api/products?${params}`, {cache: 'no-store'});
    if (!response.ok) throw new Error('SQLite API 응답 오류');
    const data = await response.json();
    if (currentRequest !== requestId) return;
    total = data.total;
    if (reset && data.years) {
      availableYears = data.years;
      // 카테고리 등을 바꿔 선택했던 연도에 제품이 없어지면 연대 전체로 되돌립니다.
      if (activeYear !== 'all' && !availableYears.includes(Number(activeYear))) {
        activeYear = 'all';
        showYearFilters(activeEra);
        refresh();
        return;
      }
      showYearFilters(activeEra);
    }
    // 첫 두 줄만 즉시 요청하고 나머지는 화면 근처에서 요청해 초기 로딩 경쟁을 줄입니다.
    const markup = data.items.map(cardMarkup).join('').replaceAll('loading="lazy"', 'loading="lazy" decoding="async"');
    grid.insertAdjacentHTML('beforeend', markup);
    const newCards = [...grid.querySelectorAll('.set-card')].slice(-data.items.length);
    const newImages = newCards
      .map(card => card.querySelector('.card-image img'))
      .filter(Boolean);
    newImages.forEach((image, index) => {
      if (index < 10) {
        image.loading = 'eager';
        image.fetchPriority = 'high';
      } else {
        image.loading = 'lazy';
        image.fetchPriority = 'auto';
      }
      image.decoding = 'async';
    });
    bindCards();
    offset += data.items.length;
    updateResultCount();
    empty.textContent = '검색 결과가 없습니다. 다른 번호나 테마로 찾아보세요.';
    empty.hidden = total > 0;
    loadMore.hidden = offset >= total || total === 0;
    endOfList.hidden = total === 0 || offset < total;
  } catch (error) {
    if (currentRequest !== requestId) return;
    console.error(error);
    grid.innerHTML = '';
    resultCount.textContent = '제품을 불러오지 못했습니다.';
    empty.textContent = 'SQLite 서버에 연결할 수 없습니다. server.py를 실행해 주세요.';
    empty.hidden = false;
    loadMore.hidden = true;
    endOfList.hidden = true;
  } finally {
    if (currentRequest === requestId) isLoading = false;
  }
}

function refresh() { loadProducts(true); }
eraButtons.forEach(button => button.addEventListener('click', () => {
  eraButtons.find(item => item.classList.contains('active'))?.classList.remove('active');
  // 이미 선택한 연대를 다시 누르면 전체 연대로 돌아갑니다.
  activeEra = activeEra === button.dataset.era ? 'all' : button.dataset.era;
  eraButtons.find(item => item.dataset.era === activeEra)?.classList.add('active');
  activeYear = 'all';
  availableYears = null;
  updateAccessoryLabel();
  showYearFilters(activeEra);
  refresh();
}));
let searchTimer;
// 한글 입력 중 글자마다 서버의 LLM·임베딩 호출이 일어나지 않도록 입력이 멈춘 뒤에 검색하고, Enter는 바로 검색합니다.
search.addEventListener('input', () => { clearTimeout(searchTimer); searchTimer = setTimeout(refresh, 500); });
search.addEventListener('keydown', event => { if (event.key === 'Enter' && !event.isComposing) { clearTimeout(searchTimer); refresh(); } });
categoryChecks.addEventListener('change', event => {
  const allInput = categoryChecks.querySelector('input[value="all"]');
  const categoryInputs = [...categoryChecks.querySelectorAll('input:not([value="all"])')];
  if (event.target === allInput) {
    allInput.checked = true;
    categoryInputs.forEach(input => { input.checked = false; });
    activeCategories = 'all';
  } else if (activeCategories === event.target.value) {
    // 이미 선택한 카테고리를 다시 누르면 전체 카테고리로 돌아갑니다.
    allInput.checked = true;
    categoryInputs.forEach(input => { input.checked = false; });
    activeCategories = 'all';
  } else {
    allInput.checked = false;
    categoryInputs.forEach(input => { input.checked = input === event.target; });
    activeCategories = event.target.value;
  }
  refresh();
});
includeAccessories.addEventListener('change', () => {
  // 부품 없는 제품 포함은 현재 선택한 연대 안에서만 결과를 확장합니다.
  refresh();
});
instructionsOnly.addEventListener('change', refresh);
sortYearButton.addEventListener('click', () => {
  yearDirection = yearDirection === 'desc' ? 'asc' : 'desc';
  sortMode = `year_${yearDirection}`;
  sortYearButton.innerHTML = `${yearDirection === 'desc' ? '최신 발매년도순' : '오래된 발매년도순'} <span>${yearDirection === 'desc' ? '↓' : '↑'}</span>`;
  sortYearButton.classList.add('active');
  sortNumberButton.classList.remove('active');
  sortPiecesButton.classList.remove('active');
  refresh();
});
sortNumberButton.addEventListener('click', () => {
  sortMode = sortMode === 'number_asc' ? 'number_desc' : 'number_asc';
  sortNumberButton.innerHTML = `${sortMode === 'number_asc' ? '오래된 번호부터' : '최신 번호부터'} <span>${sortMode === 'number_asc' ? '↑' : '↓'}</span>`;
  sortNumberButton.classList.add('active'); sortYearButton.classList.remove('active'); sortPiecesButton.classList.remove('active'); refresh();
});
sortPiecesButton.addEventListener('click', () => {
  sortMode = sortMode === 'pieces_asc' ? 'pieces_desc' : 'pieces_asc';
  sortPiecesButton.innerHTML = `${sortMode === 'pieces_asc' ? '부품 적은 순' : '부품 많은 순'} <span>${sortMode === 'pieces_asc' ? '↑' : '↓'}</span>`;
  sortPiecesButton.classList.add('active');
  sortYearButton.classList.remove('active');
  sortNumberButton.classList.remove('active');
  refresh();
});
loadMore.addEventListener('click', () => loadProducts(false));
backToTop.addEventListener('click', () => window.scrollTo({top: 0, behavior: 'smooth'}));
window.addEventListener('scroll', () => { backToTop.classList.toggle('visible', window.scrollY > 500); }, {passive: true});
// 자동 무한 스크롤은 사용하지 않고, 버튼 클릭으로만 다음 20개를 불러옵니다.

async function askAssistant() {
  const question = aiQuestion.value.trim();
  if (!question) return;
  askAi.disabled = true; askAi.textContent = '답변 생성 중…'; aiAnswer.textContent = '';
  try {
    const response = await fetch('/api/ask', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({question})});
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || 'AI 요청이 실패했습니다.');
    aiAnswer.textContent = data.answer;
  } catch (error) { aiAnswer.textContent = error.message; }
  finally { askAi.disabled = false; askAi.innerHTML = 'AI에게 물어보기 <span>↗</span>'; }
}
const restoredCatalogState = restoreCatalogState();
loadProducts(true).then(() => {
  if (restoredCatalogState?.scrollY) {
    setTimeout(() => window.scrollTo({top: restoredCatalogState.scrollY, behavior: 'auto'}), 350);
  }
});
