(() => {
  'use strict';

  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => Array.from(root.querySelectorAll(selector));
  const root = document.documentElement;
  const state = {
    result: null,
    results: [],
    filtered: [],
    imageFile: null,
    currentView: 'home',
    sort: 'best',
    maxPrice: '',
    ratedOnly: false,
    mode: localStorage.getItem('dealit-mode') || 'dark',
    palette: localStorage.getItem('dealit-palette') || 'mint',
    monitorCollapsed: false,
    currentJob: null,
    pollAbort: false,
    lastQuery: '',
    jobStart: 0,
  };
  const labelMap = {
    prompt: 'Request received', image: 'Image scan & text extraction', url: 'Product link analysis',
    intent: 'Product & intent parsing', search: 'Marketplace research', normalize: 'Price & review extraction',
    rank: 'Comparison rankings', history: 'Price history recording', summary: 'Recommendation summary',
  };
  const stepOrder = ['prompt', 'image', 'url', 'intent', 'search', 'normalize', 'rank', 'history', 'summary'];
  let monitorTimer = null;
  const dotBackground = document.getElementById('dot-background');
  if (dotBackground && !window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
    window.addEventListener('pointermove', event => { dotBackground.style.setProperty('--x', `${event.clientX}px`); dotBackground.style.setProperty('--y', `${event.clientY}px`); }, { passive: true });
    window.addEventListener('pointerleave', () => { dotBackground.style.setProperty('--x', '-1000px'); dotBackground.style.setProperty('--y', '-1000px'); });
  }

  function safeUrl(url) {
    try { const u = new URL(url, location.href); return ['http:', 'https:'].includes(u.protocol) ? u.href : '#'; }
    catch { return '#'; }
  }
  function esc(value) {
    return String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  }
  function money(value) {
    if (value === null || value === undefined || value === '' || !Number.isFinite(Number(value))) return null;
    return '₹' + new Intl.NumberFormat('en-IN', { maximumFractionDigits: 0 }).format(Number(value));
  }
  function number(value) {
    if (value === null || value === undefined || !Number.isFinite(Number(value))) return null;
    return new Intl.NumberFormat('en-IN').format(Number(value));
  }
  function toast(message, type = 'ok') {
    const region = $('#toast-region');
    const item = document.createElement('div'); item.className = `toast ${type === 'error' ? 'error' : ''}`;
    item.textContent = message; region.appendChild(item);
    window.setTimeout(() => item.remove(), 3600);
  }
  function applyAppearance() {
    let mode = state.mode;
    if (mode === 'system') mode = window.matchMedia('(prefers-color-scheme: light)').matches ? 'light' : 'dark';
    root.dataset.theme = mode; root.dataset.palette = state.palette;
    localStorage.setItem('dealit-mode', state.mode); localStorage.setItem('dealit-palette', state.palette);
    $$('[data-mode]').forEach(button => button.classList.toggle('selected', button.dataset.mode === state.mode));
    $$('[data-palette]').forEach(button => button.classList.toggle('selected', button.dataset.palette === state.palette));
    $('#quick-theme-toggle').textContent = mode === 'dark' ? '☼' : '☾';
    $('#quick-theme-toggle').title = `Switch to ${mode === 'dark' ? 'light' : 'dark'} mode`;
    const themeMeta = $('meta[name="theme-color"]'); if (themeMeta) themeMeta.content = mode === 'dark' ? '#141b1a' : '#f0f0e8';
  }
  function switchView(viewName) {
    const view = ['home','history','themes','legal'].includes(viewName) ? viewName : 'home';
    state.currentView = view;
    root.dataset.viewState = view;
    $$('.view').forEach(v => v.classList.remove('active-view'));
    const active = $(`#${view}-view`); if (active) active.classList.add('active-view');
    $$('.nav-item[data-view]').forEach(btn => btn.classList.toggle('active', btn.dataset.view === view));
    const titles = {home:'Discover', history:'History', themes:'Themes', legal:'Legal'};
    $('#breadcrumb-label').textContent = titles[view] || 'Discover';
    if (view === 'history') loadRecentHistory();
    if (view === 'themes') loadHealth();
    closeMobileNav();
    window.scrollTo({ top: 0, behavior: 'smooth' });
  }
  function closeMobileNav() {
    $('#sidebar').classList.remove('open'); $('#mobile-scrim').classList.remove('show');
  }
  function initDate() {
    const now = new Date();
    $('#today-date').textContent = now.toLocaleDateString('en-IN', { day: '2-digit', month: 'short' });
  }
  function setAttachedFile(file) {
    state.imageFile = file || null;
    const chip = $('#attached-file');
    if (file) {
      const label = `${file.name} · ${(file.size / 1024 / 1024).toFixed(1)} MB`;
      chip.hidden = false; chip.textContent = label;
    } else {
      chip.hidden = true; chip.textContent = '';
      $('#image-input').value = '';
    }
  }

  function setMonitorReady(message = 'Ready for your search') {
    const steps = [
      {key:'boot', label:'App initialised', state:'done', detail:'Local workspace and database ready.'},
      {key:'pipeline', label:'Search pipeline ready', state:'done', detail:'10 retailer domains configured; provider fallbacks checked.'},
      {key:'waiting', label:'Waiting for a product', state:'pending', detail:'No search is running.'},
    ];
    renderMonitorSteps(steps, message, 'Ready · local workspace', 100, 'ready');
    $('#monitor-foot-note').textContent = '10 retailer domains configured';
  }
  function renderMonitorSteps(steps, current, statusText, percent, status = 'running') {
    const host = $('#monitor-steps');
    host.innerHTML = steps.map(step => {
      const style = ['done','running','warning','error','pending'].includes(step.state) ? step.state : 'pending';
      const sign = style === 'done' ? '✓' : style === 'running' ? '↻' : style === 'warning' ? '!' : style === 'error' ? '×' : '·';
      const elapsed = step.started_at ? Math.max(0, Math.round((step.finished_at || Date.now()/1000) - step.started_at)) + 's' : style === 'done' ? 'done' : '—';
      return `<div class="monitor-step ${style}"><span class="step-state">${sign}</span><span><strong>${esc(step.label || labelMap[step.key] || step.key)}</strong><small>${esc(step.detail || '')}</small></span><time>${esc(elapsed)}</time></div>`;
    }).join('');
    const pulse = $('#monitor-pulse'); pulse.className = `monitor-pulse ${status === 'running' ? 'running' : status === 'error' ? 'error' : ''}`;
    $('#monitor-current-stage').textContent = current;
    $('#monitor-status-label').textContent = statusText;
    $('#monitor-percent').textContent = `${Math.max(0, Math.min(100, percent))}%`;
    $('#monitor-progress-fill').style.width = `${Math.max(0, Math.min(100, percent))}%`;
    $('#monitor-bubble').classList.toggle('running', status === 'running');
  }
  function updateMonitor(job) {
    const steps = (job.steps || []).map(s => ({...s, label: labelMap[s.key] || s.label || s.key}));
    const done = steps.filter(s => ['done','warning','error'].includes(s.state)).length;
    const running = steps.find(s => s.state === 'running');
    const error = job.status === 'error';
    const status = job.status === 'running' ? 'running' : error ? 'error' : 'ready';
    const pct = job.status === 'done' ? 100 : Math.round(done / Math.max(steps.length,1) * 100);
    const current = running?.label || (job.status === 'done' ? 'Research complete' : error ? 'Search needs attention' : 'Preparing pipeline');
    const statusText = job.status === 'running' ? 'Working through the request' : error ? 'Stopped · attention needed' : 'Completed · results ready';
    renderMonitorSteps(steps, current, statusText, pct, status);
    $('#monitor-time').textContent = job.status === 'running' ? `${Math.max(0, Math.round((Date.now()-state.jobStart)/1000))}s elapsed` : 'Current run finished';
    const source = job.result?.source;
    $('#monitor-foot-note').textContent = source ? source : 'Each stage reports its actual result';
  }
  function productFavicon(p) {
    const domain = (p.domain || getDomain(p.url)).replace(/^www\./, '');
    if (!domain) return `<span>D</span>`;
    return `<img src="https://www.google.com/s2/favicons?domain=${encodeURIComponent(domain)}&sz=64" alt="" loading="lazy" onerror="this.remove();this.parentElement.innerHTML='<span>D</span>'">`;
  }
  function getDomain(url) { try { return new URL(url).hostname; } catch { return ''; } }
  function normalizedText(p) { return `${p.title || ''} ${p.snippet || ''} ${p.merchant || ''}`.toLowerCase(); }
  function overallScore(p, all) {
    const hasPrice = p.price !== null && p.price !== undefined && p.price !== '' && Number.isFinite(Number(p.price));
    const priced = all.filter(x => x.price !== null && x.price !== undefined && x.price !== '' && Number.isFinite(Number(x.price)));
    const min = priced.length ? Math.min(...priced.map(x => Number(x.price))) : 0;
    const max = priced.length ? Math.max(...priced.map(x => Number(x.price))) : 0;
    const priceScore = hasPrice ? (max > min ? 1 - (Number(p.price) - min)/(max-min) : .5) : 0;
    const hasRating = p.rating !== null && p.rating !== undefined && p.rating !== '' && Number.isFinite(Number(p.rating));
    const rateScore = hasRating ? Math.max(0, Math.min(5, Number(p.rating)))/5 : 0;
    const maxReviews = Math.max(1, ...all.map(x => x.review_count == null ? 0 : Number(x.review_count) || 0));
    const reviewCount = p.review_count == null ? 0 : Number(p.review_count) || 0;
    const reviewScore = Math.log1p(Math.max(0, reviewCount)) / Math.log1p(maxReviews);
    const completeness = [hasPrice, hasRating, p.review_count != null].filter(Boolean).length / 3;
    return priceScore * .35 + rateScore * .40 + reviewScore * .15 + completeness * .10;
  }
  function retailerActions(p, all = state.results) {
    const query = String(p.title || state.lastQuery || '').trim();
    const q = encodeURIComponent(query);
    const stores = [
      ['Amazon', `https://www.amazon.in/s?k=${q}`],
      ['Flipkart', `https://www.flipkart.com/search?q=${q}`],
      ['Myntra', `https://www.myntra.com/${q.toLowerCase().replace(/[^a-z0-9]+/g, '-')}`],
      ['Meesho', `https://www.meesho.com/search?q=${q}`],
    ];
    const priced = all.filter(x => x.price != null && Number.isFinite(Number(x.price)) && !x.demo && !x.user_dataset);
    const lowest = priced.length ? Math.min(...priced.map(x => Number(x.price))) : null;
    const best = lowest != null && p.price != null && Number(p.price) === lowest && !p.demo && !p.user_dataset;
    const priceHistoryInput = p.url && p.url_kind !== 'store_search' ? p.url : query;
    const historyTarget = (p.url && p.url_kind !== 'store_search' && /^https?:\/\//i.test(p.url)) ? p.url : priceHistoryInput;
    const historyUrl = `https://pricehistory.app/?search=${encodeURIComponent(historyTarget)}`;
    return `<div class="store-action-row" aria-label="More buying options">${best ? '<span class="best-buy-ribbon">Lowest surfaced price</span>' : ''}${stores.map(([name,url]) => `<a href="${safeUrl(url)}" target="_blank" rel="noopener noreferrer"${best && /amazon|flipkart/i.test(name) && name.toLowerCase() === String(p.merchant||'').toLowerCase() ? ' class="best-buy-link"' : ''}>${name} search ↗</a>`).join('')}<a class="price-history-external" href="${safeUrl(historyUrl)}" target="_blank" rel="noopener noreferrer">Price history ↗</a></div>`;
  }
  function productCard(p, all = state.results) {
    const title = esc(p.title || 'Untitled retailer listing');
    const sourceUrl = safeUrl(p.url || '#');
    const price = money(p.price);
    const rating = p.rating == null ? null : Number(p.rating);
    const reviews = p.review_count == null ? null : Number(p.review_count);
    const description = esc((p.snippet || p.description || '').slice(0, 220));
    const demo = !!p.demo;
    const userDataset = !!p.user_dataset;
    const id = esc(p.product_id || '');
    const budgetTag = p.budget_match === true ? '<span class="budget-tag">Within budget</span>' : '';
    const metrics = [
      rating === null ? '<span class="metric-pill missing">Rating not surfaced</span>' : `<span class="metric-pill rating">★ ${rating.toFixed(1)} / 5</span>`,
      reviews === null ? '<span class="metric-pill missing">Review count unknown</span>' : `<span class="metric-pill">${number(reviews)} ratings</span>`,
      demo ? '<span class="metric-pill">Sample data</span>' : '',
      userDataset ? '<span class="metric-pill">Dataset record</span>' : '',
    ].filter(Boolean).join('');
    const storeName = esc(p.merchant || 'Retailer');
    return `<article class="product-card" data-id="${id}">
      <div class="product-card-head"><div class="merchant-favicon">${productFavicon(p)}</div><div class="merchant-meta"><strong>${storeName}</strong><small>${esc(p.domain || getDomain(p.url) || 'Source details')}</small></div>${demo ? '<span class="metric-pill">DEMO</span>' : ''}</div>
      ${p.image && safeUrl(p.image) !== '#' ? `<div class="product-image-wrap"><img src="${safeUrl(p.image)}" alt="${title}" loading="lazy" onerror="this.closest('.product-image-wrap').remove()"></div>` : ''}
      <div class="product-card-body"><h3 class="product-title">${title}</h3>${description ? `<p class="product-description">${description}</p>` : ''}<div class="product-price ${price ? '' : 'unknown'}">${price || 'Price not surfaced'}</div><div class="product-metrics">${metrics}</div>${budgetTag}${description ? `<p class="product-snippet">Source note: ${description}</p>` : '<p class="product-snippet">Open the retailer page to check variant, seller, stock and delivery terms.</p>'}</div>
      <div class="product-card-foot"><a class="card-primary-link ${retailerActions(p, all).includes('Lowest surfaced price') ? 'best-buy-link' : ''}" href="${sourceUrl}" target="_blank" rel="noopener noreferrer">${retailerActions(p, all).includes('Lowest surfaced price') ? 'Best buy · lowest listed price' : (userDataset || p.url_kind === 'store_search' ? 'Search retailer' : 'View listing')} <span>↗</span></a><button class="card-action" data-history="${id}" data-demo="${demo}" title="View price history" aria-label="View price history" ${(demo || (!userDataset && id)) ? '' : 'disabled'} ${userDataset ? 'disabled' : ''}>⌁</button><button class="card-action" data-copy-link="${sourceUrl}" title="Copy listing link" aria-label="Copy listing link">▢</button></div>
      ${retailerActions(p, all)}
      <div class="product-data-footer">${esc(p.data_source || (demo ? 'Bundled illustrative demo dataset' : 'Source details'))}${p.source_reported_price ? ' · Source-reported price; verify at retailer' : p.price != null && !demo && !userDataset ? ' · Price observed in listing' : userDataset ? ' · Reference data, not live price' : ''}</div>
    </article>`;
  }
  function bestSort(list) {
    if (list.some(p => Number.isFinite(Number(p.ranking_score)))) {
      return [...list].sort((a,b) => (Number(b.ranking_score) || 0) - (Number(a.ranking_score) || 0));
    }
    return [...list].sort((a,b) => overallScore(b, list) - overallScore(a, list));
  }
  function sortProducts(products) {
    const list = [...products];
    switch (state.sort) {
      case 'price-asc': return list.sort((a,b) => (a.price ?? Infinity) - (b.price ?? Infinity));
      case 'price-desc': return list.sort((a,b) => (b.price ?? -Infinity) - (a.price ?? -Infinity));
      case 'rating': return list.sort((a,b) => (b.rating ?? -Infinity) - (a.rating ?? -Infinity));
      case 'reviews': return list.sort((a,b) => (b.review_count ?? -Infinity) - (a.review_count ?? -Infinity));
      default: return bestSort(list);
    }
  }
  function applyFilters() {
    let list = [...state.results];
    if (state.maxPrice !== '' && Number.isFinite(Number(state.maxPrice))) list = list.filter(p => p.price != null && Number(p.price) <= Number(state.maxPrice));
    if (state.ratedOnly) list = list.filter(p => p.rating != null);
    state.filtered = sortProducts(list);
    renderProductGrid();
  }
  function renderResponseList(list = state.filtered) {
    const host = $('#response-list');
    if (!host) return;
    if (!list.length) { host.classList.add('hidden'); host.innerHTML = ''; return; }
    host.classList.remove('hidden');
    host.innerHTML = `<div class="response-list-heading">Product matches · one by one</div><ol class="response-product-list">${list.map((p, i) => {
      const title = esc(p.title || 'Untitled retailer listing');
      const store = esc(p.merchant || 'Retailer');
      const price = money(p.price) || 'Price not surfaced';
      const rating = p.rating == null ? 'Rating not surfaced' : `★ ${Number(p.rating).toFixed(1)}/5`;
      const reviews = p.review_count == null ? 'Review count not surfaced' : `${number(p.review_count)} ratings/reviews`;
      const link = safeUrl(p.url || '#');
      const linkLabel = p.url_kind === 'store_search' ? `Search ${store} for this model ↗` : 'Open product listing ↗';
      const sourceUrl = safeUrl(p.price_source_url || p.rating_source_url || '#');
      const sourceTitle = esc(p.price_source_title || p.rating_source_title || '');
      const sourceLine = sourceTitle && sourceUrl !== '#' ? `<div class="response-product-source">Source: <a href="${sourceUrl}" target="_blank" rel="noopener noreferrer">${sourceTitle} ↗</a>${p.source_reported_price ? ' · source-reported price; verify at checkout' : ''}</div>` : '';
      const otherLinks = (Array.isArray(p.alternate_store_links) ? p.alternate_store_links : []).slice(0, 4);
      const otherStores = otherLinks.length ? `<div class="response-product-source">Also check: ${otherLinks.map(storeLink => `<a href="${safeUrl(storeLink.url)}" target="_blank" rel="noopener noreferrer">${esc(storeLink.name)}</a>`).join(' · ')}</div>` : '';
      const pid = esc(p.product_id || '');
      const demo = p.demo ? 'true' : 'false';
      return `<li class="response-product-item"><span class="response-product-number">${i + 1}</span><div class="response-product-details"><strong>${title}</strong><div class="response-product-store">${store}</div><div class="response-product-link-line"><span>Link:</span> <a href="${link}" target="_blank" rel="noopener noreferrer">${linkLabel}</a></div><div class="response-product-price"><b>Price: ${esc(price)}</b></div>${sourceLine}${otherStores}<div class="response-product-evidence"><span>${esc(rating)}</span><span class="response-separator">·</span><span>${esc(reviews)}</span></div></div><div class="response-product-actions"><a class="response-history-link" href="https://pricehistory.app/?search=${encodeURIComponent(p.url && p.url_kind !== 'store_search' ? p.url : (p.title || state.lastQuery))}" target="_blank" rel="noopener noreferrer">Price history ↗</a></div></li>`;
    }).join('')}</ol>`;
  }

  function canonicalProductUrl(url) {
    try {
      const parsed = new URL(url, location.href);
      parsed.hash = ''; parsed.search = '';
      return parsed.origin.toLowerCase() + parsed.pathname.replace(/\/+$/, '').toLowerCase();
    } catch { return ''; }
  }
  function renderAssistantAnswer(text) {
    const raw = String(text || '');
    const tokenPattern = /(\[[^\]]{1,200}\]\(https?:\/\/[^)\s]+\)|https?:\/\/[^\s<>"')\]]+)/g;
    const trusted = new Set(state.results.map(p => canonicalProductUrl(p.url)).filter(Boolean));
    const renderPlain = value => esc(value).replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>');
    let html = '', cursor = 0, match;
    while ((match = tokenPattern.exec(raw)) !== null) {
      html += renderPlain(raw.slice(cursor, match.index));
      let label = '', url = match[0];
      const markdown = url.match(/^\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)$/);
      if (markdown) { label = markdown[1]; url = markdown[2]; }
      url = url.replace(/[.,;:!?]+$/, '');
      const canonical = canonicalProductUrl(url);
      if (canonical && trusted.has(canonical) && safeUrl(url) !== '#') {
        html += `<a href="${esc(safeUrl(url))}" target="_blank" rel="noopener noreferrer">${esc(label || url)}</a>`;
      } else {
        html += renderPlain(label ? `${label} (${url})` : url);
      }
      cursor = match.index + match[0].length;
    }
    html += renderPlain(raw.slice(cursor));
    return html.replace(/\r?\n/g, '<br>');
  }

  function renderProductGrid(target = '#product-grid', list = state.filtered) {
    const grid = $(target); if (!grid) return;
    grid.innerHTML = list.map(p => productCard(p, state.results)).join('');
    if (target === '#product-grid') {
      $('#result-count').textContent = `${list.length} listing${list.length === 1 ? '' : 's'} shown`;
      $('#no-results').classList.toggle('hidden', state.result?.is_demo || state.results.length > 0);
      renderResponseList(list);
    }
  }
  function renderStoreLinks(links) {
    const host = $('#store-links');
    const storeList = Array.isArray(links) ? links : [];
    const hasVerifiedProducts = Array.isArray(state.results) && state.results.length > 0;
    if (hasVerifiedProducts && !state.result?.is_demo) { host.innerHTML = ''; return; }
    if (!hasVerifiedProducts && !state.result?.is_demo) {
      host.innerHTML = `<div class="store-links-title">Open the same search directly at a major Indian retailer</div><div class="store-search-grid">${storeList.map(link => {
        const domain = String(link.domain || getDomain(link.url)).replace(/^www\./, '');
        const favicon = `https://www.google.com/s2/favicons?domain=${encodeURIComponent(domain)}&sz=64`;
        return `<a class="store-search-card" href="${safeUrl(link.url)}" target="_blank" rel="noopener noreferrer"><img src="${favicon}" alt="" loading="lazy" onerror="this.style.display='none'"><span class="store-search-card-copy"><strong>${esc(link.name)}</strong><small>Search this store</small></span><span class="store-search-arrow" aria-hidden="true">↗</span></a>`;
      }).join('')}</div>`;
      return;
    }
    host.innerHTML = `<div class="store-links-title">Search this query at another retailer</div><div class="store-link-list">${storeList.map(link => `<a href="${safeUrl(link.url)}" target="_blank" rel="noopener noreferrer">${esc(link.name)} ↗</a>`).join('')}</div>`;
  }
  function renderOffers(result) {
    const box = $('#offers-panel'); const offers = result.offer_hints || [];
    if (!offers.length) { box.classList.add('hidden'); box.innerHTML = ''; return; }
    box.classList.remove('hidden');
    box.innerHTML = `<h3>Offer clues from retrieved snippets</h3><div class="muted-text">These snippets are hints, not confirmed coupon eligibility. Verify terms at checkout.</div>${offers.map(p => `<div class="offer-list-item"><strong>${esc(p.merchant)} · ${esc(p.title)}</strong><p>${esc(p.snippet || 'Offer detail surfaced in the listing.')}</p><a href="${safeUrl(p.url)}" target="_blank" rel="noopener noreferrer">Open source ↗</a></div>`).join('')}`;
  }
  function renderFollowupActions(result) {
    const host = $('#follow-up-actions');
    if (!host) return;
    if (!result || result.is_demo) { host.classList.add('hidden'); host.innerHTML = ''; return; }
    host.classList.remove('hidden');
    host.innerHTML = [
      ['lowest', 'Lowest price'], ['rating', 'Highest rating'], ['reviews', 'Most reviewed'],
      ['similar', 'Similar alternatives'], ['same', 'Same product elsewhere'], ['offers', 'Coupons & bank offers']
    ].map(([action, label]) => `<button type="button" class="follow-up-chip" data-followup="${action}">${label}</button>`).join('');
  }
  function sortCurrentResults(sortKey) {
    state.sort = sortKey;
    $('#sort-select').value = sortKey;
    applyFilters();
    $('#results-area').scrollIntoView({behavior:'smooth', block:'start'});
  }
  function renderResults(result, context = 'home') {
    state.result = result; state.results = Array.isArray(result.products) ? result.products : [];
    // Keep structured result data with the conversation so cards, links and controls
    // can be reconstructed when the user reopens this chat.
    if (currentChatId) {
      const items = chatSessions();
      const chat = items.find(item => item.id === currentChatId);
      if (chat) { chat.result = result; chat.updatedAt = Date.now(); saveChatSessions(items); }
    }
    state.sort = 'best'; state.maxPrice = ''; state.ratedOnly = false;
    $('#sort-select').value = 'best'; $('#max-price').value = ''; $('#rated-only').checked = false; $('#filter-row').classList.add('hidden');
    state.filtered = sortProducts(state.results);
    if (context === 'home') {
      $('#results-area').classList.remove('hidden');
      const hasProducts = state.results.length > 0;
      $('#home-view').classList.add('has-results');
      $('#results-title').textContent = result.is_demo ? 'Sample comparison' : hasProducts ? `Results for “${result.query || 'your search'}”` : `Search “${result.query || 'your product'}” across stores`;
      $('#results-subtitle').textContent = `${result.is_demo ? 'Illustrative dataset' : (result.source || 'Search results')} · ${result.searched_at ? new Date(result.searched_at).toLocaleString('en-IN', {dateStyle:'medium', timeStyle:'short'}) : 'just now'}`;
      $('#source-label').textContent = result.is_demo ? 'Bundled sample data · not live' : hasProducts ? `${result.source || 'Retrieved listing data'}${result.ranking_engine ? ` · ${result.ranking_engine}` : ''}` : (result.source || 'No search source returned listings');
      $('#summary-text').textContent = result.summary || '';
      $('#summary-panel').classList.toggle('hidden', !hasProducts);
      $('#results-controls').classList.toggle('hidden', !hasProducts);
      $('#filter-row').classList.add('hidden');
      const notice = $('#data-notice'); notice.classList.toggle('hidden', !result.data_notice); notice.textContent = result.data_notice || '';
      renderProductGrid(); renderResponseList(state.filtered); renderStoreLinks(result.store_links); renderOffers(result); renderFollowupActions(result);
      $('#assistant-answer-panel').classList.add('hidden'); $('#assistant-answer').textContent = '';
    } else if (context === 'compare') {
      $('#compare-results-shortcut').innerHTML = `<div class="summary-panel"><div class="summary-heading"><span class="summary-icon">D</span><div><strong>Comparison notes</strong><small>${esc(result.source || 'Search results')}</small></div></div><div class="summary-text">${esc(result.summary || '')}</div></div>${result.data_notice ? `<div class="data-notice">${esc(result.data_notice)}</div>` : ''}<div class="product-grid">${state.filtered.map(p => productCard(p, state.results)).join('')}</div><div class="store-links-panel"><div class="store-links-title">Direct retailer search links</div><div class="store-link-list">${(result.store_links||[]).map(l=>`<a href="${safeUrl(l.url)}" target="_blank" rel="noopener noreferrer">${esc(l.name)} ↗</a>`).join('')}</div></div>`;
    } else if (context === 'deals') renderDealsPage(result);
    if (result.is_demo) {
      const hasWarning = 'Sample data only. Prices, ratings, review counts and chart points are illustrative; they are not current retailer listings.';
      if (context === 'home') { $('#data-notice').classList.remove('hidden'); $('#data-notice').textContent = hasWarning; }
    }
  }
  function renderDealsPage(result) {
    const offers = result.offer_hints || [];
    $('#deals-content').innerHTML = offers.length ? `<div class="data-notice">Offer mentions are extracted from public result snippets; eligibility and final payable price must be confirmed at checkout.</div>${offers.map(p => `<div class="offer-list-item"><strong>${esc(p.merchant)} · ${esc(p.title)}</strong><p>${esc(p.snippet || 'Offer details may be present on the source listing.')}</p><a href="${safeUrl(p.url)}" target="_blank" rel="noopener noreferrer">Verify at retailer ↗</a></div>`).join('')}<div class="store-links-panel"><div class="store-links-title">Search more retailer pages</div><div class="store-link-list">${(result.store_links||[]).map(l=>`<a href="${safeUrl(l.url)}" target="_blank" rel="noopener noreferrer">${esc(l.name)} ↗</a>`).join('')}</div></div>` : `<div class="empty-state"><div class="empty-mark">%</div><h3>No verifiable offer clues surfaced</h3><p>${esc(result.summary || 'Search results did not contain clear offer language. Open retailer pages to check current coupons, bank offers and eligibility.')}</p><button class="submit-button" id="deals-retry">Search again ↗</button></div><div class="store-links-panel"><div class="store-links-title">Search offers directly</div><div class="store-link-list">${(result.store_links||[]).map(l=>`<a href="${safeUrl(l.url)}" target="_blank" rel="noopener noreferrer">${esc(l.name)} ↗</a>`).join('')}</div></div>`;
    const retry = $('#deals-retry'); if (retry) retry.addEventListener('click', () => runSearch($('#deals-query').value || result.query, 'deals'));
  }
  function renderMonitorForDemo(result) {
    const steps = [
      {key:'prompt',label:'Sample mode selected',state:'done',detail:'No external search was performed.'},
      {key:'search',label:'Load bundled sample data',state:'done',detail:'Read illustrative sample products from the local dataset.'},
      {key:'normalize',label:'Rank sample records',state:'done',detail:'Sorted sample prices and ratings; values are fictional.'},
      {key:'history',label:'Load sample chart points',state:'done',detail:'Illustrative monthly points are explicitly marked as demo.'},
      {key:'summary',label:'Show transparency note',state:'done',detail:'Sample results are not current offers.'},
    ];
    renderMonitorSteps(steps, 'Sample comparison loaded', 'Demo data · no live search', 100, 'ready');
    $('#monitor-foot-note').textContent = 'No external calls made';
  }
  async function loadDemo(query) {
    try {
      const response = await fetch('/api/demo', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({query:query || 'smartphone'})});
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || 'Could not load demo records');
      renderMonitorForDemo(data); renderResults(data, 'home'); toast('Sample data loaded. It is clearly marked as illustrative.');
    } catch (err) { toast(err.message || 'Sample data could not load.', 'error'); }
  }
  const CHAT_STORAGE_KEY = 'dealit-chat-sessions-v1';
  let currentChatId = null;
  let activeSearchToken = 0;
  function chatSessions() {
    try { const value = JSON.parse(localStorage.getItem(CHAT_STORAGE_KEY) || '[]'); return Array.isArray(value) ? value : []; }
    catch (_) { return []; }
  }
  function saveChatSessions(items) {
    try { localStorage.setItem(CHAT_STORAGE_KEY, JSON.stringify(items.slice(0, 80))); } catch (_) {}
    renderChatSessions();
  }
  function currentChat() { return chatSessions().find(x => x.id === currentChatId) || null; }
  function ensureChat(title = 'New chat') {
    let chat = currentChat();
    if (chat) return chat;
    chat = {id: `chat-${Date.now()}-${Math.random().toString(36).slice(2,7)}`, title, updatedAt: Date.now(), messages: []};
    currentChatId = chat.id;
    const items = chatSessions(); items.unshift(chat); saveChatSessions(items);
    return chat;
  }
  function renderChatSessions() {
    const host = $('#recent-searches'); if (!host) return;
    const items = chatSessions().sort((a,b) => (b.updatedAt || 0) - (a.updatedAt || 0));
    host.innerHTML = items.length ? items.map(chat => `<div class="chat-history-row ${chat.id === currentChatId ? 'active' : ''}"><button class="recent-item chat-history-open" data-chat-open="${esc(chat.id)}" title="${esc(chat.title)}">${esc(chat.title || 'New chat')}</button><button class="chat-history-delete" data-chat-delete="${esc(chat.id)}" title="Delete chat" aria-label="Delete ${esc(chat.title || 'chat')}">×</button></div>`).join('') : '<div class="side-muted">Your chats will show here.</div>';
  }
  function persistChatHistory() {
    const thread = $('#chat-thread'); if (!thread) return;
    const messages = $$('.chat-message', thread).map(node => ({role: node.classList.contains('chat-message-user') ? 'user' : 'assistant', text: node.querySelector('.chat-message-content')?.textContent || '', ...(node.dataset.resultKey ? {resultKey: node.dataset.resultKey} : {})})).filter(x => x.text.trim()).slice(-160);
    const chat = ensureChat(messages.find(x => x.role === 'user')?.text.slice(0, 42) || 'New chat');
    chat.messages = messages; chat.updatedAt = Date.now();
    if (chat.title === 'New chat' && messages.some(x => x.role === 'user')) chat.title = messages.find(x => x.role === 'user').text.slice(0, 42);
    const items = chatSessions().filter(x => x.id !== chat.id); items.unshift(chat); saveChatSessions(items);
  }
  function clearConversationUI() {
    const thread = $('#chat-thread');
    if (thread) { thread.innerHTML = ''; thread.classList.remove('has-messages'); }
    state.result = null; state.results = []; state.filtered = []; state.lastQuery = '';
    activeSearchToken += 1;
    state.pendingChatReply = null; state.currentJob = null; state.pollAbort = true;
    const submit = $('#submit-search'); if (submit) { submit.disabled = false; const label = submit.querySelector('span:first-child'); if (label) label.textContent = 'Find my deal'; }
    ['#results-area','#assistant-answer-panel','#follow-up-actions','#response-list','#store-links','#offers-panel'].forEach(selector => { const el = $(selector); if (el) { el.classList.add('hidden'); if (['#store-links','#offers-panel'].includes(selector)) el.innerHTML = ''; } });
    $('#home-view').classList.remove('has-results');
    $('#product-grid').innerHTML = ''; $('#response-list').innerHTML = '';
    $('#summary-text').textContent = ''; $('#query-input').value = '';
    setAttachedFile(null);
  }
  function startNewChat() {
    // Save the previous thread before switching, then give this conversation a fresh ID.
    persistChatHistory();
    clearConversationUI();
    currentChatId = null;
    ensureChat('New chat');
    renderChatSessions();
    switchView('home');
    window.scrollTo({top: 0, behavior: 'smooth'});
    $('#query-input').focus();
  }
  function showChat(chat) {
    currentChatId = chat.id;
    clearConversationUI();
    state.pollAbort = true;
    const thread = $('#chat-thread'); thread.innerHTML = ''; thread.classList.remove('has-messages');
    (chat.messages || []).forEach(item => { if (item && ['user','assistant'].includes(item.role) && typeof item.text === 'string' && item.text.trim()) { const node = addChatMessage(item.role, item.text, {skipPersist:true, skipScroll:true, resultKey:item.resultKey}); if (node && item.resultKey && (chat.resultSnapshots || []).some(snapshot => snapshot.key === item.resultKey)) addResultShortcut(node, item.resultKey); } });
    if (chat.result && typeof chat.result === 'object') renderResults(chat.result, 'home');
    renderChatSessions(); switchView('home');
    if (thread.lastElementChild) thread.lastElementChild.scrollIntoView({behavior:'auto', block:'nearest'});
  }
  function restoreChatHistory() {
    const items = chatSessions();
    if (items.length) { showChat(items.sort((a,b)=>(b.updatedAt||0)-(a.updatedAt||0))[0]); return; }
    // Migrate the older single-transcript format into one named chat.
    try {
      const old = JSON.parse(localStorage.getItem('dealit-chat-history-v2') || '[]');
      if (Array.isArray(old) && old.length) {
        const chat = {id:`chat-${Date.now()}`, title:(old.find(x=>x.role==='user')?.text || 'Previous chat').slice(0,42), updatedAt:Date.now(), messages:old};
        currentChatId = chat.id; saveChatSessions([chat]); showChat(chat);
      } else renderChatSessions();
    } catch (_) { renderChatSessions(); }
  }
  function addChatMessage(role, text, options = {}) {
    const thread = $('#chat-thread');
    if (!thread || !String(text || '').trim()) return;
    thread.classList.add('has-messages');
    const item = document.createElement('article');
    item.className = `chat-message ${role === 'user' ? 'chat-message-user' : 'chat-message-assistant'}`;
    const label = role === 'user' ? 'You' : 'Deal-It';
    item.innerHTML = `<div class="chat-message-label">${label}</div><div class="chat-message-content"></div>`;
    item.querySelector('.chat-message-content').textContent = String(text);
    if (options.pending) item.classList.add('chat-message-pending');
    if (options.id) item.dataset.messageId = options.id;
    if (options.resultKey) item.dataset.resultKey = options.resultKey;
    thread.appendChild(item);
    if (!options.skipPersist) persistChatHistory();
    if (!options.skipScroll) item.scrollIntoView({behavior:'smooth', block:'nearest'});
    return item;
  }
  function addResultShortcut(message, resultKey) {
    if (!message || message.querySelector('[data-chat-result]')) return;
    const button = document.createElement('button');
    button.type = 'button'; button.className = 'chat-result-shortcut';
    button.dataset.chatResult = resultKey; button.textContent = 'Open interactive product results ↓';
    message.appendChild(button);
  }
  function updateChatMessage(item, text) {
    if (!item) return;
    item.querySelector('.chat-message-content').textContent = String(text || 'Search finished. See the verified listings below.');
    item.classList.remove('chat-message-pending');
    persistChatHistory();
  }

  async function runSearch(query, context = 'home') {
    const cleanQuery = String(query || '').trim();
    const file = state.imageFile;
    if (!cleanQuery && !file) { toast('Type a product or attach an image first.', 'error'); $('#query-input').focus(); return; }
    const searchToken = ++activeSearchToken;
    const originatingChatId = currentChatId || ensureChat('New chat').id;
    const displayedQuery = cleanQuery || (file ? 'Find this product from the attached photo' : '');
    addChatMessage('user', displayedQuery);
    const pendingReply = addChatMessage('assistant', 'Searching stores and checking available product evidence…', {pending:true});
    state.pendingChatReply = pendingReply;
    state.lastQuery = cleanQuery || (file ? 'Image-based product search' : ''); state.jobStart = Date.now(); state.pollAbort = false;
    $('#submit-search').disabled = true; $('#submit-search').querySelector('span:first-child').textContent = 'Researching…';
    $('#assistant-answer-panel').classList.add('hidden');
    if (context === 'deals') $('#deals-content').innerHTML = '<div class="empty-state"><div class="empty-mark">↻</div><h3>Checking offer clues</h3><p>Deal-It is querying supported retailer domains.</p></div>';
    const payload = file ? new FormData() : {query: cleanQuery};
    if (file) { payload.append('query', cleanQuery); payload.append('image', file); }
    try {
      const response = await fetch('/api/search/start', {method:'POST', ...(file ? {} : {headers:{'Content-Type':'application/json'}}), body:file ? payload : JSON.stringify(payload)});
      const start = await response.json();
      if (!response.ok) throw new Error(start.error || 'Search could not start');
      state.currentJob = start.job_id; $('#monitor-time').textContent = 'Started just now';
      if (state.monitorCollapsed) toggleMonitor(true);
      await pollJob(start.job_id, context, searchToken, originatingChatId);
      if (searchToken === activeSearchToken) $('#query-input').value = '';
    } catch (err) {
      if (searchToken !== activeSearchToken) return;
      updateChatMessage(pendingReply, `Search failed: ${err.message || 'Check the app server and provider configuration.'}`);
      toast(err.message || 'Search failed. Check the app server.', 'error');
      setMonitorReady('Search could not start'); $('#monitor-status-label').textContent = 'Error · try again'; $('#monitor-pulse').className = 'monitor-pulse error';
    } finally {
      if (searchToken === activeSearchToken) {
        $('#submit-search').disabled = false; $('#submit-search').querySelector('span:first-child').textContent = 'Find my deal';
        setAttachedFile(null);
      }
    }
  }
  const sleep = ms => new Promise(resolve => window.setTimeout(resolve, ms));
  async function pollJob(jobId, context, searchToken, originatingChatId) {
    const deadline = Date.now() + 150000;
    while (Date.now() < deadline && searchToken === activeSearchToken && !state.pollAbort) {
      const response = await fetch(`/api/jobs/${encodeURIComponent(jobId)}`, {cache:'no-store'});
      const job = await response.json();
      if (!response.ok) throw new Error(job.error || 'Search session expired');
      updateMonitor(job);
      if (searchToken !== activeSearchToken || currentChatId !== originatingChatId) return;
      if (job.status === 'done') {
        const resultKey = `result-${jobId}`;
        const chat = currentChat();
        if (chat) {
          const snapshots = Array.isArray(chat.resultSnapshots) ? chat.resultSnapshots.filter(snapshot => snapshot.key !== resultKey) : [];
          snapshots.push({key: resultKey, result: job.result});
          chat.resultSnapshots = snapshots.slice(-30);
          const assistantMessage = $$('.chat-message', $('#chat-thread')).find(node => node === state.pendingChatReply);
          if (assistantMessage) { assistantMessage.dataset.resultKey = resultKey; addResultShortcut(assistantMessage, resultKey); }
          const messages = $$('.chat-message', $('#chat-thread')).map(node => ({role: node.classList.contains('chat-message-user') ? 'user' : 'assistant', text: node.querySelector('.chat-message-content')?.textContent || '', ...(node.dataset.resultKey ? {resultKey: node.dataset.resultKey} : {})})).filter(message => message.text.trim()).slice(-160);
          chat.messages = messages;
          saveChatSessions(chatSessions().map(item => item.id === chat.id ? chat : item));
        }
        renderResults(job.result, context); await refreshRecentSearches();
        const count = Array.isArray(job.result.products) ? job.result.products.length : 0;
        const listingNotes = (job.result.products || []).slice(0, 8).map((p, i) => `${i + 1}. ${p.title || 'Listing'}${p.price != null ? ` — ₹${Number(p.price).toLocaleString('en-IN')}` : ''}${p.merchant ? ` (${p.merchant})` : ''}`).join('\n');
        const reply = count
          ? `${job.result.summary || `Found ${count} product listing(s).`}\n\nTop retrieved listings:\n${listingNotes}${count > 8 ? `\n…and ${count - 8} more listing(s) shown in the results below.` : ''}`
          : `${job.result.summary || 'No verified product listings were returned.'} Use the retailer search buttons below, or retry after checking provider quota and API settings.`;
        updateChatMessage(state.pendingChatReply, reply);
        state.pendingChatReply = null;
        if (count) toast(`Research complete · ${count} listing(s) returned.`);
        else toast('Search finished, but no verified listings were returned. Direct store links are available.', 'error');
        return;
      }
      if (job.status === 'error') { updateChatMessage(state.pendingChatReply, `Search failed: ${job.error || 'Unknown error.'}`); state.pendingChatReply = null; toast(job.error || 'Search failed.', 'error'); return; }
      await sleep(450);
    }
    if (searchToken !== activeSearchToken) return;
    throw new Error('Search polling stopped. Check the work monitor and try again.');
  }
  async function fetchHistory(pid, demo) {
    if (!pid) { toast('No product identifier available for price history.', 'error'); return; }
    try {
      const response = await fetch(`/api/product/${encodeURIComponent(pid)}/history`);
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || 'No price history is available yet.');
      switchView('history');
      renderHistoryChart(data);
    } catch (err) {
      toast(demo ? 'Sample chart is unavailable for this item.' : (err.message || 'No observed price history yet. Search again when a price is surfaced.'), 'error');
    }
  }
  function createChart(points) {
    if (!points || points.length === 0) return '<p class="muted-text">No chart points yet. A trend needs observed prices.</p>';
    const width = 760, height = 210, pad = {l: 54, r: 20, t: 16, b: 34};
    const vals = points.map(p => Number(p.price)).filter(Number.isFinite);
    if (!vals.length) return '<p class="muted-text">No numeric price observations available.</p>';
    const min = Math.min(...vals), max = Math.max(...vals), range = max - min || Math.max(min * .08, 1);
    const x = i => pad.l + (points.length === 1 ? 0 : (width-pad.l-pad.r) * i/(points.length-1));
    const y = value => pad.t + (height-pad.t-pad.b) * (1 - (value-min)/range);
    const path = points.map((p,i) => `${i?'L':'M'} ${x(i).toFixed(1)} ${y(Number(p.price)).toFixed(1)}`).join(' ');
    const area = `${path} L ${x(points.length-1)} ${height-pad.b} L ${x(0)} ${height-pad.b} Z`;
    const ticks = [min, min+(max-min)/2, max];
    const grid = ticks.map(v => `<line class="chart-grid-line" x1="${pad.l}" y1="${y(v)}" x2="${width-pad.r}" y2="${y(v)}"/><text class="chart-label" x="${pad.l-8}" y="${y(v)+3}" text-anchor="end">${money(v)}</text>`).join('');
    const dots = points.map((p,i) => `<circle class="chart-point" cx="${x(i)}" cy="${y(Number(p.price))}" r="3.6"><title>${esc(p.label)}: ${money(p.price)}</title></circle>`).join('');
    const labels = points.map((p,i) => (i===0 || i===points.length-1 || (points.length > 4 && i===Math.floor(points.length/2))) ? `<text class="chart-label" x="${x(i)}" y="${height-9}" text-anchor="${i===0?'start':i===points.length-1?'end':'middle'}">${esc((p.label || '').slice(0, 17))}</text>` : '').join('');
    return `<svg class="price-chart" viewBox="0 0 ${width} ${height}" role="img" aria-label="Observed product price history chart">${grid}<path class="chart-area" d="${area}"/><path class="chart-line" d="${path}"/>${dots}${labels}</svg>`;
  }
  function renderHistoryChart(data) {
    const product = data.product || {};
    const points = data.points || [];
    const vals = points.map(p=>Number(p.price)).filter(Number.isFinite);
    const latest = vals.length ? vals[vals.length-1] : null;
    const min = vals.length ? Math.min(...vals) : null;
    const isDemo = !!data.is_demo;
    $('#history-content').innerHTML = `<div class="history-chart-card"><div class="history-chart-head"><div><h3>${esc(product.title || 'Product price history')}</h3><p>${esc(product.merchant || 'Price observations')} · ${points.length} point(s)</p></div><div><strong>${money(latest) || '—'}</strong><p>Latest recorded price</p></div></div>${createChart(points)}<div class="data-notice">${esc(data.notice || (isDemo ? 'Illustrative data.' : 'Observed data.'))}</div>${min != null ? `<p class="muted-text">Lowest recorded in this local history: <strong>${money(min)}</strong>. This is only the lowest point Deal-It has seen, not necessarily the all-time lowest price.</p>` : ''}<button class="quiet-button" data-view="home">← Back to search</button></div>`;
    $$('[data-view="home"]', $('#history-content')).forEach(b=>b.addEventListener('click',()=>switchView('home')));
  }
  async function loadRecentHistory() {
    const host = $('#history-content');
    if (state.result?.is_demo && state.result.demo_histories) {
      const entries = state.result.products || [];
      host.innerHTML = `<div class="data-notice">Sample charts below use fictional values and are not live market history.</div>${entries.map(p=>`<div class="history-chart-card"><div class="history-chart-head"><div><h3>${esc(p.title)}</h3><p>${esc(p.merchant)}</p></div><button class="quiet-button" data-history="${esc(p.product_id)}" data-demo="true">Open chart ↗</button></div><p class="muted-text">Current sample price: <strong>${money(p.price)}</strong> · not a live offer</p></div>`).join('')}`;
      return;
    }
    try {
      const res = await fetch('/api/recent-searches'); const data = await res.json();
      if (!data.items?.length) return;
      host.innerHTML = `<div class="history-intro"><div class="history-icon">↗</div><div><strong>Recent research sessions</strong><p>Choose a search and run it again to record new price observations. Only prices that appeared in the returned listing snippets are stored.</p></div></div><div class="saved-list">${data.items.map(item=>`<div class="history-chart-card"><div class="history-chart-head"><div><h3>${esc(item.query)}</h3><p>${esc(new Date(item.searched_at).toLocaleString('en-IN'))} · ${item.result_count} listing(s)</p></div><button class="quiet-button" data-rerun="${esc(item.query)}">Search again ↗</button></div></div>`).join('')}</div>`;
    } catch { /* Local history panel remains usable offline. */ }
  }
  async function loadSaved() {
    const host = $('#saved-content');
    try {
      const response = await fetch('/api/saved'); const data = await response.json();
      if (!data.items?.length) {
        host.innerHTML = '<div class="empty-state"><div class="empty-mark">♡</div><h3>Your watchlist is empty</h3><p>Save a real listing from search results to keep it here. Listings without a surfaced price cannot currently be saved.</p><button class="submit-button" data-view="home">Find products ↗</button></div>';
        $$('[data-view="home"]', host).forEach(b=>b.addEventListener('click',()=>switchView('home'))); return;
      }
      host.innerHTML = `<div class="product-grid">${data.items.map(p=>productCard(p, data.items)).join('')}</div>`;
    } catch { host.innerHTML = '<div class="empty-state"><h3>Watchlist unavailable</h3><p>The local service could not read the saved product list.</p></div>'; }
  }
  async function refreshDatasetStatus() {
    try {
      const response = await fetch('/api/dataset'); const data = await response.json();
      const host = $('#dataset-status');
      if (host) host.textContent = `${data.count} imported record(s) · ${data.storage}. ${data.note}${data.last_imported_at ? ' Last import: ' + new Date(data.last_imported_at).toLocaleString('en-IN') + '.' : ''}`;
    } catch { const host = $('#dataset-status'); if (host) host.textContent = 'Local dataset service is unavailable.'; }
  }
  async function importDataset() {
    const input = $('#dataset-file'); const file = input.files?.[0];
    if (!file) { toast('Choose a CSV or JSON dataset file first.', 'error'); return; }
    if (file.size > 10 * 1024 * 1024) { toast('Dataset exceeds the 10 MB limit.', 'error'); return; }
    const payload = new FormData(); payload.append('dataset', file);
    const button = $('#import-dataset'); button.disabled = true; button.querySelector('span:first-child').textContent = 'Importing…';
    try {
      const response = await fetch('/api/dataset/import', {method:'POST', body:payload}); const data = await response.json();
      if (!response.ok) throw new Error(data.error || 'Dataset import failed');
      toast(`Imported ${data.imported} record(s); skipped ${data.skipped}.`); input.value=''; await refreshDatasetStatus();
    } catch (err) { toast(err.message || 'Dataset import failed.', 'error'); }
    finally { button.disabled=false; button.querySelector('span:first-child').textContent='Import dataset'; }
  }
  async function clearDataset() {
    const yes = await confirmAction('Clear imported dataset?', 'This deletes the project-specific product and review reference records stored in Deal-It. It does not delete captured live-price observations.', 'Clear dataset');
    if (!yes) return;
    try { const response = await fetch('/api/dataset', {method:'DELETE'}); const data=await response.json(); if(!response.ok) throw new Error(data.error || 'Could not clear dataset'); toast('Imported dataset cleared.'); await refreshDatasetStatus(); }
    catch(err) { toast(err.message || 'Could not clear dataset.', 'error'); }
  }

  function isFollowupQuestion(message) {
    if (!state.result || !state.results.length || state.result.is_demo) return false;
    const q = String(message || '').trim().toLowerCase();
    return /^(what|which|why|how|should|is|are|can|could|would|tell me|explain|summari[sz]e|rank|sort|compare these|from these|among these|based on these)\b/.test(q)
      || /\b(these results|these options|these products|which one|best of these|ratings summary|review summary|pros and cons of these)\b/.test(q);
  }

  async function askAssistant(message) {
    const panel = $('#assistant-answer-panel');
    const answer = $('#assistant-answer');
    const submit = $('#submit-search');
    const question = String(message || $('#query-input').value || '').trim();
    if (!question) { toast('Type a question for Deal-It first.', 'error'); $('#query-input').focus(); return; }
    addChatMessage('user', question);
    const pendingReply = addChatMessage('assistant', 'Thinking about your question…', {pending:true});
    panel.classList.remove('hidden');
    $('#assistant-answer-title').textContent = question;
    $('#assistant-answer-meta').textContent = `Reviewing ${state.results.length} retrieved listing(s) · concise, source-aware answer`;
    answer.textContent = 'Checking the current listings…';
    submit.disabled = true; submit.querySelector('span:first-child').textContent = 'Thinking…';
    try {
      const products = state.results.slice(0, 16).map(p => ({title:p.title, merchant:p.merchant, price:p.price, rating:p.rating, review_count:p.review_count, snippet:p.snippet, url:p.url}));
      const response = await fetch('/api/assistant/chat', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({message:question, products})});
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || 'Deal-It could not answer that follow-up.');
      answer.innerHTML = renderAssistantAnswer(data.answer || 'No answer was returned.');
      updateChatMessage(pendingReply, data.answer || 'No answer was returned.');
      $('#assistant-answer-meta').textContent = `Based on ${products.length} retrieved listing(s) · ${data.provider || 'Gemini'}${data.model ? ` · ${data.model}` : ''}`;
      $('#ai-provider-chip-card').textContent = data.provider || 'Gemini';
      $('#query-input').value = '';
      panel.scrollIntoView({behavior:'smooth', block:'nearest'});
    } catch (err) {
      answer.textContent = err.message || 'Deal-It could not answer. Check your Gemini key and network connection.';
      updateChatMessage(pendingReply, answer.textContent);
      toast(answer.textContent, 'error');
    } finally {
      submit.disabled = false; submit.querySelector('span:first-child').textContent = 'Find my deal';
    }
  }

  async function loadHealth() {
    const chip = $('#provider-chip');
    const cardChip = $('#ai-provider-chip-card');
    try {
      const response = await fetch('/api/health'); const data = await response.json();
      const provider = data.ai_provider || (data.gemini_configured ? 'Gemini API' : 'AI not configured');
      const geminiError = data.gemini_last_error || '';
      if (chip) chip.textContent = data.gemini_configured ? `Gemini configured · ${data.gemini_model || 'model set'}` : `${provider} · configure .env`;
      if (chip) chip.title = geminiError ? `Last Gemini request failed: ${geminiError}` : `Configuration only; live connectivity is checked when you search. Web search: ${data.search_provider || 'public fallback'}`;
      if (cardChip) cardChip.textContent = geminiError ? 'Gemini request failed' : provider;
      const sidebarStatus = $('#sidebar-status-text');
      if (sidebarStatus) sidebarStatus.textContent = geminiError ? 'Gemini request failed — details in search notice' : data.gemini_configured ? 'Gemini configured' : data.ai_configured ? 'Local AI ready' : 'Add Gemini API key';
    } catch {
      if (chip) chip.textContent = 'AI status unavailable';
      if (chip) chip.title = 'Could not reach the local Deal-It API.';
      const sidebarStatus = $('#sidebar-status-text');
      if (sidebarStatus) sidebarStatus.textContent = 'Local API unavailable';
    }
  }

  async function refreshRecentSearches() { renderChatSessions(); }

  async function saveProduct(pid) {
    const p = state.results.find(item => item.product_id === pid);
    if (!p) return toast('Listing data is no longer in this view. Run the search again.', 'error');
    if (p.demo) return toast('Sample records cannot be saved to your real watchlist.', 'error');
    try {
      const response = await fetch('/api/saved', {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({product:p})});
      const data = await response.json(); if (!response.ok) throw new Error(data.error || 'Could not save listing');
      toast('Listing saved to your local watchlist.'); if (state.currentView === 'saved') loadSaved();
    } catch (err) { toast(err.message || 'Could not save listing.', 'error'); }
  }
  async function copyText(text) {
    try {
      if (navigator.clipboard && window.isSecureContext) await navigator.clipboard.writeText(text);
      else { const input = document.createElement('textarea'); input.value = text; input.style.position='fixed'; input.style.opacity='0'; document.body.appendChild(input); input.select(); const ok = document.execCommand('copy'); input.remove(); if (!ok) throw new Error('Copy not supported'); }
      toast('Copied to clipboard.');
    } catch { toast('Clipboard access was blocked by the browser.', 'error'); }
  }
  function confirmAction(title, message, confirmLabel = 'Confirm') {
    return new Promise(resolve => {
      const dlg = $('#confirm-dialog'); $('#dialog-title').textContent = title; $('#dialog-message').textContent = message; $('#dialog-confirm').textContent = confirmLabel;
      const onClose = () => { dlg.removeEventListener('close', onClose); resolve(dlg.returnValue === 'confirm'); };
      dlg.addEventListener('close', onClose); dlg.showModal();
    });
  }
  async function clearLocalData() {
    const yes = await confirmAction('Clear local records?', 'This removes saved search history, price observations and saved products from this computer. It does not clear this browser’s appearance preferences.', 'Clear records');
    if (!yes) return;
    try {
      const response = await fetch('/api/local-data/clear', {method:'POST'}); const data = await response.json();
      if (!response.ok) throw new Error(data.error || 'Could not clear records');
      await refreshRecentSearches(); loadSaved(); $('#history-content').innerHTML = '<div class="empty-state"><div class="empty-mark">⌁</div><h3>No observed prices yet</h3><p>Search a product to begin recording actual price observations.</p></div>';
      toast('Local records cleared.');
    } catch (err) { toast(err.message || 'Could not clear records.', 'error'); }
  }
  function toggleMonitor(open) {
    const panel = $('#work-monitor'), bubble = $('#monitor-bubble');
    const panelRect = panel.getBoundingClientRect();
    const shouldCollapse = typeof open === 'boolean' ? !open : !state.monitorCollapsed;
    state.monitorCollapsed = shouldCollapse;
    localStorage.setItem('dealit-monitor-collapsed', String(shouldCollapse));
    panel.classList.toggle('hidden', shouldCollapse);
    bubble.classList.toggle('hidden', !shouldCollapse);
    panel.setAttribute('aria-hidden', String(shouldCollapse));
    bubble.setAttribute('aria-hidden', String(!shouldCollapse));
    if (!shouldCollapse) bubble.dataset.dragged = 'false';
    if (shouldCollapse && !bubble.dataset.positioned) {
      bubble.style.left = `${Math.max(8, Math.min(window.innerWidth - 65, panelRect.left + Math.max(0, panelRect.width - 62)))}px`;
      bubble.style.top = `${Math.max(8, Math.min(window.innerHeight - 65, panelRect.top + 8))}px`;
      bubble.style.right = 'auto'; bubble.style.bottom = 'auto'; bubble.dataset.positioned = 'true';
    }
  }

  function setupDraggable(element, handle, collapsed = false) {
    let startX=0, startY=0, initialLeft=0, initialTop=0, active=false, moved=false;
    handle.addEventListener('pointerdown', e => {
      if (e.button !== 0) return;
      if (element !== handle && e.target.closest('button, a, input, textarea, select')) return;
      const rect = element.getBoundingClientRect(); startX=e.clientX; startY=e.clientY; initialLeft=rect.left; initialTop=rect.top; active=true; moved=false;
      try { handle.setPointerCapture(e.pointerId); } catch {}
    });
    handle.addEventListener('pointermove', e => {
      if (!active) return;
      const dx=e.clientX-startX, dy=e.clientY-startY;
      if (Math.abs(dx)+Math.abs(dy)>4) moved=true;
      if (!moved) return;
      const maxLeft=window.innerWidth-element.offsetWidth-4, maxTop=window.innerHeight-element.offsetHeight-4;
      element.style.left=`${Math.max(4,Math.min(maxLeft,initialLeft+dx))}px`;
      element.style.top=`${Math.max(4,Math.min(maxTop,initialTop+dy))}px`;
      element.style.right='auto'; element.style.bottom='auto';
    });
    const end = () => { if (collapsed && moved) element.dataset.dragged = 'true'; active=false; };
    handle.addEventListener('pointerup',end); handle.addEventListener('pointercancel',end);
    if (collapsed) handle.addEventListener('click', e => { if (moved) { e.preventDefault(); e.stopPropagation(); } });
  }
  function renderLegal() {
    const path = location.pathname;
    if (!['/privacy','/terms'].includes(path)) return;
    switchView('legal');
    if (path === '/privacy') {
      $('#legal-title').textContent = 'Privacy, without the mystery.';
      $('#legal-subtitle').textContent = 'How this local-first build handles product queries, uploads and saved records.';
      $('#legal-document').innerHTML = `<h2>Where your data lives</h2><p>Deal-It is designed to run on your computer. Search history, saved listings and observed price records are stored in a local SQLite database inside the project folder. Appearance preferences are stored in this browser’s local storage.</p><h2>Search queries and retailer links</h2><p>When you run a live search, the app sends the product query to its configured search provider. Without a configured key, it attempts public web search requests. Retailer links open on the retailer’s website. Their own privacy policies apply there.</p><h2>Local AI and images</h2><p>Deal-It uses Gemini for grounded web discovery, concise shopping analysis and image understanding when GEMINI_API_KEY is configured. The query and optional uploaded image are sent to Google Gemini. An Ollama fallback may be used if configured; Gemini keys remain in the local .env file and are not sent to the browser. Do not upload private documents or images containing sensitive information.</p><h2>Data quality</h2><p>Retailer pages may block automated access, search snippets can be incomplete, and results can change. Deal-It records only prices it actually sees. Demo values are explicitly labelled illustrative and are not current prices.</p><h2>Deleting local records</h2><p>Use the local database file to remove local search history, price observations and saved listings. You can also delete the SQLite file after closing the app. Clearing browser data separately may remove theme preferences.</p><h2>Network and security</h2><p>By default, the local server binds to 127.0.0.1 and is intended for one user on their own computer, not direct internet exposure. No account or analytics service is required by this build.</p><h2>Last updated</h2><p>17 October 2026 · Deal-It local application 1.5.0.</p>`;
    } else {
      $('#legal-title').textContent = 'Use it wisely.';
      $('#legal-subtitle').textContent = 'Terms of use for the Deal-It project build.';
      $('#legal-document').innerHTML = `<h2>Informational comparison tool</h2><p>Deal-It provides shopping research and comparison assistance. It is not a retailer, seller, payment processor or guarantee of product quality. Listings, availability, seller identity, discounts and ratings must be verified on the linked retailer website.</p><h2>Prices, ratings and offers</h2><p>Prices can change at any time. Some sources do not expose price, review volume or rating information, and the app intentionally leaves unknown values blank. Ranking is a convenience, not a guarantee or endorsement. Offers may have eligibility, bank, payment, location or seller conditions.</p><h2>Retailer access and acceptable use</h2><p>Use the app in accordance with applicable law and each website’s terms. Do not use it to bypass access controls, overwhelm websites, or collect data in ways that violate a provider’s rules. Search provider keys and usage fees are your responsibility.</p><h2>AI-generated content</h2><p>AI summaries, when configured, are generated from retrieved snippets and can be incomplete or mistaken. Always check original sources before purchasing. Do not rely on Deal-It for financial, legal or other high-stakes decisions.</p><h2>No warranty</h2><p>This is an educational project and is provided as-is, without a guarantee of uninterrupted access, perfect accuracy, or fitness for a particular purpose. The developers are not responsible for third-party websites or transactions completed with them.</p><h2>Local data</h2><p>Saved records are stored locally. You are responsible for backups and for deleting local records when no longer needed.</p><h2>Last updated</h2><p>17 October 2026 · Deal-It local application 1.5.0.</p>`;
    }
  }
  function init() {
    applyAppearance(); initDate(); restoreChatHistory();
    const collapseButton = $('#collapse-sidebar');
    if (localStorage.getItem('dealit-sidebar-collapsed') === 'true') document.body.classList.add('sidebar-collapsed');
    if (collapseButton) collapseButton.addEventListener('click', () => { document.body.classList.toggle('sidebar-collapsed'); localStorage.setItem('dealit-sidebar-collapsed', String(document.body.classList.contains('sidebar-collapsed'))); });
    const clearChatButton = $('#clear-chat');
    if (clearChatButton) clearChatButton.addEventListener('click', async () => { const yes = await confirmAction('Delete conversation?', 'This removes the chat messages saved in this browser. Your product search history and price observations remain.', 'Delete chat'); if (!yes) return; $('#chat-thread').innerHTML = ''; $('#chat-thread').classList.remove('has-messages'); const chat=currentChat(); if(chat){chat.messages=[];chat.updatedAt=Date.now();saveChatSessions(chatSessions().map(x=>x.id===chat.id?chat:x));} toast('Conversation cleared.'); });
    // Keep the diagnostic monitor out of the way by default; users can reopen it when needed.
    toggleMonitor(false);
    setMonitorReady();
    setupDraggable($('#work-monitor'), $('#monitor-drag-handle'));
    setupDraggable($('#monitor-bubble'), $('#monitor-bubble'), true);
    refreshRecentSearches(); loadHealth(); renderLegal();

    $$('.nav-item[data-view], [data-view]').forEach(button => {
      button.addEventListener('click', () => { const view = button.dataset.view; if (view) switchView(view); });
    });
    $('#new-search').addEventListener('click', startNewChat);

    const closeSidebarButton = $('#close-sidebar'); if (closeSidebarButton) closeSidebarButton.addEventListener('click', closeMobileNav); $('#mobile-scrim').addEventListener('click', closeMobileNav);
    $('#quick-theme-toggle').addEventListener('click', () => { const current = root.dataset.theme; state.mode = current === 'dark' ? 'light' : 'dark'; applyAppearance(); });
    $('#open-settings-shortcut').addEventListener('click', () => switchView('themes'));
    $('#monitor-minimize').addEventListener('click', e => { e.stopPropagation(); toggleMonitor(false); });
    $('#monitor-bubble').addEventListener('click', () => { if ($('#monitor-bubble').dataset.dragged === 'true') { $('#monitor-bubble').dataset.dragged = 'false'; return; } toggleMonitor(true); });
    $('#monitor-details').addEventListener('click', () => switchView('history'));

    $('#attach-image-button').addEventListener('click', () => $('#image-input').click());
    $('#image-input').addEventListener('change', e => { const file = e.target.files[0]; if (!file) return; if (!file.type.startsWith('image/')) return toast('Please choose an image file.', 'error'); if (file.size > 10*1024*1024) return toast('Image is over the 10 MB limit.', 'error'); setAttachedFile(file); });
    const dropTarget = $('#main-content');
    ['dragenter','dragover'].forEach(name => dropTarget.addEventListener(name, e => {
      if (![...(e.dataTransfer?.types || [])].includes('Files')) return;
      e.preventDefault(); dropTarget.classList.add('dragging-image');
    }));
    ['dragleave','drop'].forEach(name => dropTarget.addEventListener(name, e => { e.preventDefault(); dropTarget.classList.remove('dragging-image'); }));
    dropTarget.addEventListener('drop', e => {
      const file = [...(e.dataTransfer?.files || [])].find(f => f.type.startsWith('image/'));
      if (!file) return toast('Drop an image file to use product image search.', 'error');
      if (file.size > 10*1024*1024) return toast('Image is over the 10 MB limit.', 'error');
      setAttachedFile(file); toast('Product image attached. Enter a product hint or press Find my deal.');
    });
    $('#demo-button').addEventListener('click', () => loadDemo(state.lastQuery || 'smartphone'));
    $('#query-input').addEventListener('keydown', e => {
      if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
        e.preventDefault();
        $('#search-form').requestSubmit();
      }
    });
    $('#search-form').addEventListener('submit', e => {
      e.preventDefault();
      const query = $('#query-input').value.trim();
      if (isFollowupQuestion(query) && !state.imageFile) askAssistant(query);
      else runSearch(query, 'home');
    });
    $$('.task-item').forEach(button => button.addEventListener('click', () => {
      const prompt = button.dataset.prompt || ''; $('#query-input').value = prompt; switchView('home'); runSearch(prompt, 'home');
    }));

    $('#sort-select').addEventListener('change', e => { state.sort = e.target.value; applyFilters(); });
    $('#toggle-filter').addEventListener('click', () => $('#filter-row').classList.toggle('hidden'));
    $('#apply-filters').addEventListener('click', () => { state.maxPrice = $('#max-price').value; state.ratedOnly = $('#rated-only').checked; applyFilters(); });
    $('#clear-results').addEventListener('click', () => {
      $('#results-area').classList.add('hidden'); $('#home-view').classList.remove('has-results');
      $('#follow-up-actions').classList.add('hidden'); $('#response-list').classList.add('hidden');
      $('#assistant-answer-panel').classList.add('hidden'); state.result = null; state.results = []; state.filtered = [];
      toast('Current results cleared. Previously observed prices remain in History.');
    });
    $('#copy-summary').addEventListener('click', () => copyText(state.result?.summary || 'No summary to copy.'));
    $('#print-page').addEventListener('click', () => window.print());
    $('#back-to-top').addEventListener('click', () => window.scrollTo({top:0, behavior:'smooth'}));
    $$('[data-mode]').forEach(button => button.addEventListener('click', () => { state.mode = button.dataset.mode; applyAppearance(); }));
    $$('[data-palette]').forEach(button => button.addEventListener('click', () => { state.palette = button.dataset.palette; applyAppearance(); }));
    window.matchMedia('(prefers-color-scheme: light)').addEventListener?.('change', () => { if (state.mode === 'system') applyAppearance(); });
    window.addEventListener('scroll', () => {
      const max = document.documentElement.scrollHeight - window.innerHeight;
      const percent = max > 0 ? window.scrollY / max * 100 : 0;
      $('#scroll-progress-bar').style.width = `${Math.max(0, Math.min(100, percent))}%`;
    }, {passive:true});
    document.addEventListener('click', async e => {
      const chatResultButton = e.target.closest('[data-chat-result]');
      if (chatResultButton) {
        const chat = currentChat();
        const snapshot = (chat?.resultSnapshots || []).find(item => item.key === chatResultButton.dataset.chatResult);
        if (snapshot?.result) { renderResults(snapshot.result, 'home'); $('#results-area').scrollIntoView({behavior:'smooth', block:'start'}); }
        return;
      }
      const openChat = e.target.closest('[data-chat-open]');
      if (openChat) { const chat = chatSessions().find(x => x.id === openChat.dataset.chatOpen); if (chat) showChat(chat); return; }
      const deleteChat = e.target.closest('[data-chat-delete]');
      if (deleteChat) {
        e.preventDefault(); e.stopPropagation();
        const id = deleteChat.dataset.chatDelete;
        const chat = chatSessions().find(x => x.id === id);
        const yes = await confirmAction('Delete chat?', `Delete “${chat?.title || 'this chat'}” and its messages?`, 'Delete chat');
        if (!yes) return;
        saveChatSessions(chatSessions().filter(x => x.id !== id));
        if (currentChatId === id) { clearConversationUI(); currentChatId = null; ensureChat('New chat'); }
        toast('Chat deleted.'); return;
      }
      const followup = e.target.closest('[data-followup]');
      if (followup) {
        e.preventDefault();
        const action = followup.dataset.followup;
        const q = String(state.result?.query || state.lastQuery || '').trim();
        if (!q) return toast('Run a product search before asking for a follow-up.', 'error');
        const prompts = {
          lowest: `Find the lowest-priced verified listing for ${q} and explain any trade-offs.`,
          rating: `Compare the ratings and review quality of these ${q} listings.`,
          reviews: `Compare the most-reviewed options for ${q}, including common pros and cons if available`,
          similar: `Find similar-looking alternatives to ${q}. Keep the same category and key visible features; show only retrieved retailer listings.`,
          same: `Find the same exact product or model on other major Indian stores: ${q}. Preserve brand, model, size and variant.`,
          offers: `Find coupon codes, bank offers and discounts for ${q} in India. Show only offer clues that appear in retrieved sources and link the source.`
        };
        $('#query-input').value = prompts[action] || q;
        $('#query-input').focus();
        $('#query-input').scrollIntoView({behavior:'smooth', block:'center'});
        toast('Follow-up added to the message box. Review it and press Find my deal.');
        return;
      }
      const history = e.target.closest('[data-history]'); if (history) { e.preventDefault(); await fetchHistory(history.dataset.history, history.dataset.demo === 'true'); return; }
      const copy = e.target.closest('[data-copy-link]'); if (copy) { e.preventDefault(); await copyText(copy.dataset.copyLink); return; }
      const rerun = e.target.closest('[data-rerun]'); if (rerun) { const q = rerun.dataset.rerun; $('#query-input').value = q; switchView('home'); await runSearch(q, 'home'); }
    });
  }

  document.addEventListener('DOMContentLoaded', init);
})();
