const root = document.querySelector('#detailRoot');
const number = new URLSearchParams(location.search).get('set');
const IMAGE_CACHE_VERSION = '20261026-hq2';
const imageUrl = value => `${value}${String(value).includes('?') ? '&' : '?'}v=${IMAGE_CACHE_VERSION}`;
const escapeHtml = value => String(value ?? '').replace(/[&<>"']/g, char => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[char]));

async function loadDetail() {
  if (!number) { root.innerHTML = '<div class="detail-error">제품 번호가 없습니다.</div>'; return; }
  try {
    const response = await fetch(`/api/products/${encodeURIComponent(number)}`);
    const set = await response.json();
    if (!response.ok) throw new Error(set.error || '제품을 찾을 수 없습니다.');
    document.title = `${set.number} ${set.title} · BRICKLOG`;
    let links = {};
    root.classList.remove('detail-loading');
    try {
      const linkResponse = await fetch(`/api/links/${encodeURIComponent(set.number)}`);
      if (linkResponse.ok) links = await linkResponse.json();
    } catch (_) {}
    const bricklink = links.bricklink ? `<a href="https://www.bricklink.com/v2/catalog/catalogitem.page?S=${encodeURIComponent(set.number)}" target="_blank" rel="noreferrer">BrickLink ↗</a>` : '';
    const instructions = set.instructions_url ? `<a href="${escapeHtml(set.instructions_url)}" target="_blank" rel="noreferrer">조립설명서 ↗</a>` : '';
    const rebrickable = links.rebrickable ? `<a href="https://rebrickable.com/sets/${encodeURIComponent(set.number)}/" target="_blank" rel="noreferrer">Rebrickable ↗</a>` : '';
    root.innerHTML = `<section class="detail-card"><div class="detail-image"><img src="${imageUrl(escapeHtml(set.image))}" alt="${escapeHtml(set.title)}" /></div><div><p class="detail-kicker">NO. ${escapeHtml(set.number)} · ${escapeHtml(set.era)}</p><h1 class="detail-title">${escapeHtml(set.title)}</h1><div class="detail-meta"><div><small>THEME</small><strong>${escapeHtml(set.theme || '—')}</strong></div><div><small>YEAR</small><strong>${escapeHtml(set.year)}</strong></div><div><small>PIECES</small><strong>${escapeHtml(set.pieces || '—')}${set.bundle_sets ? ` (세트 ${escapeHtml(set.bundle_sets)}개 묶음)` : ''}</strong></div><div><small>SEARCH TAGS</small><strong>${escapeHtml(set.aliases || '—')}</strong></div></div><div class="source-links">${instructions}${bricklink}${rebrickable}</div></div></section>`;
  } catch (error) { root.innerHTML = `<div class="detail-error">${escapeHtml(error.message)}</div>`; }
}
loadDetail();
