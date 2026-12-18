(function () {
  'use strict';

  const user = Auth.guardProtectedPage();
  if (!user) return;

  const esc = Auth.escapeHtml;
  const STATUS_BADGE = { planned: 'badge-info', completed: 'badge-success', cancelled: '' };

  function todayIso() {
    const d = new Date();
    return new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
  }

  function renderStats(trips) {
    const today = todayIso();
    document.getElementById('stat-total').textContent = trips.length;
    document.getElementById('stat-upcoming').textContent = trips.filter((t) => t.end_date >= today && t.status === 'planned').length;
    document.getElementById('stat-days').textContent = trips.reduce((sum, t) => sum + t.duration_days, 0);
    document.getElementById('stat-within').textContent = trips.filter((t) => !t.over_budget).length;
  }

  function tripCard(t) {
    const budgetBadge = t.over_budget
      ? '<span class="badge badge-danger">Over budget</span>'
      : '<span class="badge badge-success">Within budget</span>';
    const variant = t.is_lower_cost_variant ? '<span class="badge badge-warning">Lower-cost</span>' : '';
    const statusLabel = t.status ? t.status.charAt(0).toUpperCase() + t.status.slice(1) : '';
    return (
      '<article class="card trip-card">' +
        '<div class="trip-card-header">' +
          '<h3>' + esc(t.destination) + '</h3>' +
          '<span class="badge ' + (STATUS_BADGE[t.status] || '') + '">' + esc(statusLabel) + '</span>' +
        '</div>' +
        '<div class="trip-meta">' +
          '<span>' + esc(Auth.formatDate(t.start_date)) + ' &ndash; ' + esc(Auth.formatDate(t.end_date)) + '</span>' +
          '<span>' + esc(t.duration_days) + (t.duration_days === 1 ? ' day' : ' days') + '</span>' +
          '<span>' + esc(t.travelers_count) + (t.travelers_count === 1 ? ' traveler' : ' travelers') + '</span>' +
        '</div>' +
        '<div>' +
          '<div style="display:flex;justify-content:space-between;font-size:0.92rem;margin-bottom:0.35rem;">' +
            '<span>' + esc(Auth.formatMoney(t.estimated_total, t.currency)) + ' of ' + esc(Auth.formatMoney(t.budget_total, t.currency)) + '</span>' +
            '<span class="text-muted">' + esc(t.consumption_percentage) + '%</span>' +
          '</div>' +
          '<div class="progress"><div class="progress-bar ' + (t.over_budget ? 'is-over' : t.consumption_percentage > 90 ? 'is-warning' : '') +
            '" style="width:' + Math.min(100, Number(t.consumption_percentage) || 0) + '%"></div></div>' +
        '</div>' +
        '<div style="display:flex;gap:0.4rem;flex-wrap:wrap;">' + budgetBadge + variant + '</div>' +
        '<div class="trip-card-actions">' +
          '<a class="btn btn-primary btn-sm" href="itinerary.html?id=' + encodeURIComponent(t.id) + '">View itinerary</a>' +
          '<button type="button" class="btn btn-danger btn-sm" data-delete="' + esc(t.id) + '" data-name="' + esc(t.destination) + '">Delete</button>' +
        '</div>' +
      '</article>'
    );
  }

  function renderTrips(list) {
    const filters = document.getElementById('trip-filters');
    if (filters) filters.hidden = trips.length === 0;
    const countEl = document.getElementById('trip-count');
    if (countEl) {
      countEl.textContent = list.length === trips.length
        ? trips.length + (trips.length === 1 ? ' trip' : ' trips')
        : 'Showing ' + list.length + ' of ' + trips.length;
    }
    const container = document.getElementById('trips');
    if (!trips.length) {
      container.innerHTML =
        '<div class="card empty-state">' +
          '<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M21 10c0 7-9 13-9 13s-9-6-9-13a9 9 0 0 1 18 0z"/><circle cx="12" cy="10" r="3"/></svg>' +
          '<h2>No trips yet</h2>' +
          '<p class="text-muted">Plan your first trip and it will appear here.</p>' +
          '<a class="btn btn-primary" href="create-trip.html">Plan a trip</a>' +
        '</div>';
      return;
    }
    if (!list.length) {
      container.innerHTML =
        '<div class="card empty-state">' +
          '<h2>No matching trips</h2>' +
          '<p class="text-muted">Try another destination or status filter.</p>' +
          '<button type="button" class="btn btn-secondary" id="clear-filters-btn">Clear filters</button>' +
        '</div>';
      document.getElementById('clear-filters-btn').addEventListener('click', () => {
        document.getElementById('search-trips').value = '';
        document.getElementById('filter-status').value = 'all';
        applyFilters();
      });
      return;
    }
    container.innerHTML = '<div class="grid grid-3">' + list.map(tripCard).join('') + '</div>';
  }

  let trips = [];

  function applyFilters() {
    const query = (document.getElementById('search-trips')?.value || '').trim().toLowerCase();
    const status = document.getElementById('filter-status')?.value || 'all';
    const filtered = trips.filter((t) => {
      const matchDest = !query || String(t.destination || '').toLowerCase().includes(query);
      const matchStatus = status === 'all' || t.status === status;
      return matchDest && matchStatus;
    });
    renderTrips(filtered);
  }

  async function load() {
    try {
      trips = await API.trips.list();
      renderStats(trips);
      applyFilters();
    } catch (err) {
      document.getElementById('trips').innerHTML = '';
      Auth.showAlert('alert', Auth.handleError(err), 'error');
    }
    Auth.renderNavbarAuth();
  }

  document.addEventListener('DOMContentLoaded', () => {
    document.getElementById('greeting').textContent = 'Hi, ' + user.name.split(' ')[0];
    document.getElementById('search-trips')?.addEventListener('input', applyFilters);
    document.getElementById('filter-status')?.addEventListener('change', applyFilters);

    // Two-step inline delete confirmation (no blocking browser dialogs).
    document.getElementById('trips').addEventListener('click', async (e) => {
      const btn = e.target.closest('[data-delete]');
      if (!btn) return;
      if (btn.dataset.confirming !== '1') {
        btn.dataset.confirming = '1';
        btn.textContent = 'Confirm delete';
        setTimeout(() => {
          if (btn.isConnected && btn.dataset.confirming === '1') {
            btn.dataset.confirming = '';
            btn.textContent = 'Delete';
          }
        }, 4000);
        return;
      }
      Auth.setLoading(btn, true, 'Deleting...');
      try {
        await API.trips.remove(btn.dataset.delete);
        trips = trips.filter((t) => String(t.id) !== btn.dataset.delete);
        renderStats(trips);
        applyFilters();
        Auth.showAlert('alert', 'Trip to ' + btn.dataset.name + ' deleted.', 'success');
      } catch (err) {
        Auth.setLoading(btn, false);
        Auth.showAlert('alert', Auth.handleError(err), 'error');
      }
    });

    load();
  });
})();
