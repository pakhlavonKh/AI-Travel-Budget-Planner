(function () {
  'use strict';

  // `?share=<token>` opens a read-only shared trip without signing in (Issue #37).
  const shareToken = new URLSearchParams(location.search).get('share');
  const readOnly = Boolean(shareToken);
  if (!readOnly && !Auth.requireAuth()) return;

  const esc = Auth.escapeHtml;
  const money = (amount, currency) => esc(Auth.formatMoney(amount, currency));
  const PERIOD_ORDER = { Morning: 0, Afternoon: 1, Evening: 2 };

  let trip = null;
  let activeDay = 'all';

  function header(t) {
    const variant = t.is_lower_cost_variant ? ' <span class="badge badge-warning">Lower-cost alternative</span>' : '';
    const sharedBadge = readOnly ? ' <span class="badge">Shared &middot; read-only</span>' : '';
    const ownerActions = readOnly
      ? ''
      : '<button type="button" class="btn btn-secondary" id="share-btn">' +
          '<svg class="icon icon-sm" viewBox="0 0 24 24" aria-hidden="true"><circle cx="18" cy="5" r="3"/><circle cx="6" cy="12" r="3"/><circle cx="18" cy="19" r="3"/><line x1="8.59" y1="13.51" x2="15.42" y2="17.49"/><line x1="15.41" y1="6.51" x2="8.59" y2="10.49"/></svg>' +
          'Share' +
        '</button>' +
        '<button type="button" class="btn btn-secondary" id="lower-cost-btn">' +
          '<svg class="icon icon-sm" viewBox="0 0 24 24" aria-hidden="true"><polyline points="23 18 13.5 8.5 8.5 13.5 1 6"/><polyline points="17 18 23 18 23 12"/></svg>' +
          'Find a lower-cost alternative' +
        '</button>';
    const interests = (t.interests || []).map((i) => esc(Auth.INTEREST_LABELS[i] || i)).join(', ');
    return (
      '<div class="page-header">' +
        '<div>' +
          '<h1>' + esc(t.destination) + variant + sharedBadge + '</h1>' +
          '<div class="trip-meta" style="margin-top:0.35rem;">' +
            '<span>' + esc(Auth.formatDate(t.start_date)) + ' &ndash; ' + esc(Auth.formatDate(t.end_date)) + '</span>' +
            '<span>' + esc(t.duration_days) + (t.duration_days === 1 ? ' day' : ' days') + '</span>' +
            '<span>' + esc(t.travelers_count) + (t.travelers_count === 1 ? ' traveler' : ' travelers') + '</span>' +
            '<span>Pace: ' + esc(t.pace) + '</span>' +
            (interests ? '<span>Interests: ' + interests + '</span>' : '') +
          '</div>' +
        '</div>' +
        '<div class="trip-actions no-print">' +
          '<button type="button" class="btn btn-secondary" id="export-pdf-btn">' +
            '<svg class="icon icon-sm" viewBox="0 0 24 24" aria-hidden="true"><polyline points="6 9 6 2 18 2 18 9"/><path d="M6 18H4a2 2 0 0 1-2-2v-5a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2v5a2 2 0 0 1-2 2h-2"/><rect x="6" y="14" width="12" height="8"/></svg>' +
            'Export PDF' +
          '</button>' +
          ownerActions +
        '</div>' +
      '</div>' +
      '<div id="share-panel" class="no-print"></div>' +
      (t.notes ? '<p class="text-muted"><strong>Notes:</strong> ' + esc(t.notes) + '</p>' : '')
    );
  }

  function metrics(t) {
    const pct = Number(t.consumption_percentage) || 0;
    const barClass = t.over_budget ? 'is-over' : pct > 90 ? 'is-warning' : '';
    return (
      '<div class="card" style="margin-bottom:1.25rem;">' +
        '<div class="grid grid-3">' +
          '<div><div class="metric-label">Your budget</div><div class="metric-value">' + money(t.budget_total, t.currency) + '</div></div>' +
          '<div><div class="metric-label">Estimated total</div><div class="metric-value">' + money(t.estimated_total, t.currency) + '</div></div>' +
          '<div><div class="metric-label">' + (t.over_budget ? 'Over budget by' : 'Remaining') + '</div>' +
            '<div class="metric-value ' + (t.over_budget ? 'is-negative' : 'is-positive') + '">' + money(Math.abs(t.remaining_budget), t.currency) + '</div></div>' +
        '</div>' +
        '<div style="margin-top:1.25rem;">' +
          '<div style="display:flex;justify-content:space-between;font-size:0.9rem;margin-bottom:0.35rem;">' +
            '<span>Budget used</span><strong>' + esc(pct) + '%</strong>' +
          '</div>' +
          '<div class="progress" role="progressbar" aria-valuenow="' + esc(pct) + '" aria-valuemin="0" aria-valuemax="100">' +
            '<div class="progress-bar ' + barClass + '" style="width:' + Math.min(100, pct) + '%"></div>' +
          '</div>' +
        '</div>' +
      '</div>'
    );
  }

  function categories(t) {
    const cards = (t.budget_breakdown || []).map((c) => {
      const share = t.estimated_total > 0 ? Math.round((c.estimated_amount / t.estimated_total) * 100) : 0;
      return (
        '<div class="card category-card" data-category="' + esc(c.category) + '">' +
          '<div class="category-name">' + esc(c.category) + '</div>' +
          '<div class="category-amount">' + money(c.estimated_amount, t.currency) + '</div>' +
          '<div class="category-share">' + share + '% of total</div>' +
        '</div>'
      );
    });
    return '<h2 style="font-size:1.25rem;">Budget breakdown</h2><div class="grid grid-5" style="margin-bottom:1.25rem;">' + cards.join('') + '</div>';
  }

  const FX_SOURCES = {
    ecb_frankfurter: 'European Central Bank reference rate (via Frankfurter)',
    ecb_frankfurter_cached: 'last available European Central Bank rate (live rates temporarily unavailable)',
    static_fallback: 'built-in reference rate (live rates unavailable)',
  };

  /** "Exchange rate: 1 USD = 0.9213 EUR · <source>, <date>" (Issue #36). */
  function exchangeRateNote(m, currency) {
    const cur = m.currency || currency;
    const base = m.exchange_rate_base || 'USD';
    if (!m.exchange_rate || cur === base) return '';
    const rate = Number(m.exchange_rate);
    const digits = rate >= 100 ? 2 : 4;
    let when = '';
    if (m.exchange_rate_timestamp) {
      const d = new Date(m.exchange_rate_timestamp);
      if (!Number.isNaN(d.getTime())) {
        when = ', ' + d.toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'UTC' });
      }
    }
    const source = FX_SOURCES[m.exchange_rate_source] || 'reference rate';
    return 'Exchange rate used: <strong>1 ' + esc(base) + ' = ' + esc(rate.toFixed(digits)) + ' ' + esc(cur) + '</strong> &middot; ' +
      esc(source) + esc(when) + '. Destination baseline costs are converted from USD.';
  }

  function disclaimer(t) {
    const m = t.budget_metadata || {};
    const items = [
      'All amounts are estimates in ' + esc(m.currency || t.currency) + ' for ' + esc(t.travelers_count) + (t.travelers_count === 1 ? ' traveler' : ' travelers') + '.',
      m.includes_flights ? 'Flights are included.' : 'International flights are <strong>not</strong> included.',
      m.includes_accommodation === false ? 'Accommodation is not included.' : 'Accommodation is included.',
    ];
    const fx = exchangeRateNote(m, t.currency);
    if (fx) items.push(fx);
    if (m.notes) items.push(esc(m.notes));
    return (
      '<div class="disclaimer" style="margin-bottom:2rem;">' +
        '<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="10"/><line x1="12" y1="8" x2="12" y2="12"/><line x1="12" y1="16" x2="12.01" y2="16"/></svg>' +
        '<div><strong>About these estimates</strong><ul>' + items.map((i) => '<li>' + i + '</li>').join('') + '</ul></div>' +
      '</div>'
    );
  }

  function tabs(t) {
    const buttons = ['<button type="button" class="tab" role="tab" data-day="all" aria-selected="' + (activeDay === 'all') + '">All days</button>'];
    t.days.forEach((d) => {
      buttons.push('<button type="button" class="tab" role="tab" data-day="' + esc(d.day_number) + '" aria-selected="' + (String(activeDay) === String(d.day_number)) + '">Day ' + esc(d.day_number) + '</button>');
    });
    return '<h2 style="font-size:1.25rem;">Itinerary</h2><div class="tabs no-print" role="tablist" id="day-tabs">' + buttons.join('') + '</div>';
  }

  function dayCard(d, currency) {
    const activities = d.activities.slice().sort((a, b) => PERIOD_ORDER[a.period] - PERIOD_ORDER[b.period] || a.sort_order - b.sort_order);
    const dayTotal = activities.reduce((sum, a) => sum + Number(a.cost || 0), 0);
    const rows = activities.map((a) =>
      '<div class="activity">' +
        '<div class="activity-period">' + esc(a.period) + '</div>' +
        '<div>' +
          '<h4>' + esc(a.title) + '</h4>' +
          '<p>' + esc(a.description) + '</p>' +
          (a.location
            ? '<span class="activity-location"><svg class="icon icon-sm" viewBox="0 0 24 24" aria-hidden="true"><path d="M21 10c0 7-9 13-9 13s-9-6-9-13a9 9 0 0 1 18 0z"/><circle cx="12" cy="10" r="3"/></svg>' + esc(a.location) + '</span>'
            : '') +
        '</div>' +
        '<div class="activity-cost">' +
          (Number(a.cost) === 0 ? 'Free' : money(a.cost, currency)) +
          '<div><span class="badge">' + esc(a.category) + '</span></div>' +
        '</div>' +
      '</div>'
    );
    return (
      '<section class="card day-card">' +
        '<div class="day-header">' +
          '<h3>Day ' + esc(d.day_number) + ': ' + esc(d.title) + '</h3>' +
          '<span class="text-muted">' + esc(Auth.formatDate(d.date)) + ' &middot; Activities: ' + money(dayTotal, currency) + '</span>' +
        '</div>' +
        rows.join('') +
      '</section>'
    );
  }

  function renderDays() {
    const days = activeDay === 'all' ? trip.days : trip.days.filter((d) => String(d.day_number) === String(activeDay));
    document.getElementById('days').innerHTML = days.map((d) => dayCard(d, trip.currency)).join('');
    document.querySelectorAll('#day-tabs .tab').forEach((tab) => {
      tab.setAttribute('aria-selected', String(tab.dataset.day === String(activeDay)));
    });
  }

  function render() {
    document.title = trip.destination + ' - AI Travel Planner';
    document.getElementById('content').innerHTML =
      header(trip) + metrics(trip) + categories(trip) + disclaimer(trip) + tabs(trip) + '<div id="days"></div>';
    renderDays();

    document.getElementById('day-tabs').addEventListener('click', (e) => {
      const tab = e.target.closest('.tab');
      if (!tab) return;
      activeDay = tab.dataset.day;
      renderDays();
    });
    document.getElementById('export-pdf-btn').addEventListener('click', exportPdf);
    if (!readOnly) {
      document.getElementById('lower-cost-btn').addEventListener('click', requestLowerCost);
      document.getElementById('share-btn').addEventListener('click', createShareLink);
      loadShareStatus();
    }
  }

  /* ---------------- PDF export (browser print -> "Save as PDF") ---------------- */

  let dayBeforePrint = null;

  function showAllDaysForPrint() {
    if (!trip || dayBeforePrint !== null) return;
    dayBeforePrint = activeDay;
    activeDay = 'all';
    renderDays();
  }

  function restoreDayAfterPrint() {
    if (dayBeforePrint === null) return;
    activeDay = dayBeforePrint;
    dayBeforePrint = null;
    renderDays();
  }

  function exportPdf() {
    showAllDaysForPrint();
    window.print();
  }

  window.addEventListener('beforeprint', showAllDaysForPrint);
  window.addEventListener('afterprint', restoreDayAfterPrint);

  /* ---------------- Read-only share links (owner only) ---------------- */

  function shareUrl(token) {
    return new URL('itinerary.html?share=' + encodeURIComponent(token), location.href).href;
  }

  function renderSharePanel(state) {
    const panel = document.getElementById('share-panel');
    if (!panel) return;
    if (!state || !state.shared) {
      panel.innerHTML = '';
      return;
    }
    const linkHtml = state.token
      ? '<div class="share-link-row">' +
          '<input type="text" class="input" id="share-link" readonly value="' + esc(shareUrl(state.token)) + '" aria-label="Share link">' +
          '<button type="button" class="btn btn-primary btn-sm" id="copy-share-btn">Copy link</button>' +
        '</div>' +
        '<p class="text-muted share-hint">Anyone with this link can view this trip but cannot edit it. Save it now &mdash; for security it is shown only once.</p>'
      : '<p class="text-muted share-hint">This trip has an active read-only link. Click <strong>Share</strong> to create a new link (the old one will stop working).</p>';
    panel.innerHTML =
      '<div class="card share-panel">' +
        '<div class="share-panel-header"><strong>Read-only share link</strong>' +
          '<button type="button" class="btn btn-ghost btn-sm" id="revoke-share-btn">Stop sharing</button>' +
        '</div>' +
        linkHtml +
      '</div>';

    const copyBtn = document.getElementById('copy-share-btn');
    if (copyBtn) copyBtn.addEventListener('click', copyShareLink);
    document.getElementById('revoke-share-btn').addEventListener('click', revokeShareLink);
  }

  async function loadShareStatus() {
    try {
      renderSharePanel(await API.trips.shareStatus(trip.id));
    } catch (_) {
      /* sharing status is optional; ignore errors */
    }
  }

  async function createShareLink() {
    const btn = document.getElementById('share-btn');
    Auth.clearAlert('alert');
    Auth.setLoading(btn, true, 'Creating link...');
    try {
      const result = await API.trips.share(trip.id);
      renderSharePanel({ shared: true, token: result.token });
    } catch (err) {
      Auth.showAlert('alert', Auth.handleError(err), 'error');
    } finally {
      Auth.setLoading(btn, false);
    }
  }

  async function copyShareLink() {
    const input = document.getElementById('share-link');
    const btn = document.getElementById('copy-share-btn');
    try {
      await navigator.clipboard.writeText(input.value);
    } catch (_) {
      input.select();
      document.execCommand('copy');
    }
    btn.textContent = 'Copied!';
    setTimeout(() => { btn.textContent = 'Copy link'; }, 2000);
  }

  async function revokeShareLink() {
    if (!window.confirm('Stop sharing this trip? The link will stop working.')) return;
    try {
      await API.trips.unshare(trip.id);
      renderSharePanel({ shared: false });
      Auth.showAlert('alert', 'Sharing stopped. The old link no longer works.', 'success');
    } catch (err) {
      Auth.showAlert('alert', Auth.handleError(err), 'error');
    }
  }

  async function requestLowerCost() {
    const btn = document.getElementById('lower-cost-btn');
    Auth.clearAlert('alert');
    Auth.setLoading(btn, true, 'Finding savings...');
    try {
      const alternative = await API.itineraries.alternatives({ trip_id: trip.id });
      const saved = await API.trips.create(alternative);
      const savings = trip.estimated_total - saved.estimated_total;
      history.replaceState(null, '', 'itinerary.html?id=' + encodeURIComponent(saved.id));
      trip = saved;
      activeDay = 'all';
      render();
      Auth.showAlert(
        'alert',
        'Lower-cost alternative saved as a new trip. Estimated savings: ' + Auth.formatMoney(savings, trip.currency) + '.',
        'success'
      );
      window.scrollTo({ top: 0, behavior: 'smooth' });
    } catch (err) {
      Auth.setLoading(btn, false);
      Auth.showAlert('alert', Auth.handleError(err), 'error');
    }
  }

  async function loadShared() {
    const back = document.querySelector('main a[href="dashboard.html"]');
    if (back && !Auth.isAuthenticated()) back.parentElement.remove();
    try {
      trip = await API.shared.get(shareToken);
      render();
    } catch (err) {
      document.getElementById('content').innerHTML = '';
      Auth.showAlert(
        'alert',
        err.status === 404 ? 'This share link is invalid or has been revoked.' : (err.message || 'Could not load the shared trip.'),
        'error'
      );
    }
    Auth.renderNavbarAuth();
  }

  async function load() {
    if (readOnly) return loadShared();
    const id = new URLSearchParams(location.search).get('id');
    if (!id || !/^\d+$/.test(id)) {
      document.getElementById('content').innerHTML = '';
      Auth.showAlert('alert', 'No trip selected. Go back to your trips and choose one.', 'warning');
      return;
    }
    try {
      trip = await API.trips.get(id);
      render();
    } catch (err) {
      document.getElementById('content').innerHTML = '';
      Auth.showAlert('alert', err.status === 404 ? 'Trip not found.' : Auth.handleError(err), 'error');
    }
    Auth.renderNavbarAuth();
  }

  document.addEventListener('DOMContentLoaded', load);
})();
