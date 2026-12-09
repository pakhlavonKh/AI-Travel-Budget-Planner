(function () {
  'use strict';

  const user = Auth.guardProtectedPage();
  if (!user) return;

  const esc = Auth.escapeHtml;
  const money = (amount, currency) => esc(Auth.formatMoney(amount, currency));
  const PERIOD_ORDER = { Morning: 0, Afternoon: 1, Evening: 2 };

  let trip = null;
  let activeDay = 'all';

  function header(t) {
    const variant = t.is_lower_cost_variant ? ' <span class="badge badge-warning">Lower-cost alternative</span>' : '';
    const interests = (t.interests || []).map((i) => esc(Auth.INTEREST_LABELS[i] || i)).join(', ');
    return (
      '<div class="page-header">' +
        '<div>' +
          '<h1>' + esc(t.destination) + variant + '</h1>' +
          '<div class="trip-meta" style="margin-top:0.35rem;">' +
            '<span>' + esc(Auth.formatDate(t.start_date)) + ' &ndash; ' + esc(Auth.formatDate(t.end_date)) + '</span>' +
            '<span>' + esc(t.duration_days) + (t.duration_days === 1 ? ' day' : ' days') + '</span>' +
            '<span>' + esc(t.travelers_count) + (t.travelers_count === 1 ? ' traveler' : ' travelers') + '</span>' +
            '<span>Pace: ' + esc(t.pace) + '</span>' +
            (interests ? '<span>Interests: ' + interests + '</span>' : '') +
          '</div>' +
        '</div>' +
        '<div style="display:flex;gap:0.75rem;flex-wrap:wrap;">' +
          '<button type="button" class="btn btn-secondary" id="edit-trip-btn">Edit trip</button>' +
          '<button type="button" class="btn btn-secondary" id="lower-cost-btn">' +
            '<svg class="icon icon-sm" viewBox="0 0 24 24" aria-hidden="true"><polyline points="23 18 13.5 8.5 8.5 13.5 1 6"/><polyline points="17 18 23 18 23 12"/></svg>' +
            'Find a lower-cost alternative' +
          '</button>' +
        '</div>' +
      '</div>' +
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

  function disclaimer(t) {
    const m = t.budget_metadata || {};
    const items = [
      'All amounts are estimates in ' + esc(m.currency || t.currency) + ' for ' + esc(t.travelers_count) + (t.travelers_count === 1 ? ' traveler' : ' travelers') + '.',
      m.includes_flights ? 'Flights are included.' : 'International flights are <strong>not</strong> included.',
      m.includes_accommodation === false ? 'Accommodation is not included.' : 'Accommodation is included.',
    ];
    if (m.notes) items.push(esc(m.notes));
    if (m.cost_profile) items.push('Cost profile: ' + esc(m.cost_profile) + ' (' + esc(m.cost_basis || 'estimate') + ').');
    if (m.exchange_rate_timestamp) {
      const timestamp = new Date(m.exchange_rate_timestamp);
      const label = Number.isNaN(timestamp.getTime()) ? m.exchange_rate_timestamp : timestamp.toLocaleString();
      items.push('Exchange-rate reference: ' + esc(label) + '.');
    }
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
    return '<h2 style="font-size:1.25rem;">Itinerary</h2><div class="tabs" role="tablist" id="day-tabs">' + buttons.join('') + '</div>';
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
    document.getElementById('lower-cost-btn').addEventListener('click', requestLowerCost);
    document.getElementById('edit-trip-btn').addEventListener('click', openEditDialog);
  }

  function setEditError(field, message) {
    const input = document.getElementById('edit-' + field);
    const error = document.getElementById('edit-' + field + '-error');
    if (error) error.textContent = message;
    if (input) input.classList.toggle('is-invalid', !!message);
  }

  function openEditDialog() {
    const dialog = document.getElementById('edit-trip-dialog');
    document.getElementById('edit-destination').value = trip.destination;
    document.getElementById('edit-start-date').value = trip.start_date;
    document.getElementById('edit-end-date').value = trip.end_date;
    document.getElementById('edit-travelers').value = trip.travelers_count;
    document.getElementById('edit-budget').value = trip.budget_total;
    document.getElementById('edit-currency').value = trip.currency;
    document.getElementById('edit-status').value = trip.status;
    document.getElementById('edit-notes').value = trip.notes || '';
    Auth.clearAlert('edit-alert');
    ['destination', 'start-date', 'end-date', 'travelers', 'budget'].forEach((field) => setEditError(field, ''));
    dialog.showModal();
  }

  function closeEditDialog() {
    document.getElementById('edit-trip-dialog').close();
  }

  function validateEditForm() {
    const destination = document.getElementById('edit-destination').value.trim();
    const startDate = document.getElementById('edit-start-date').value;
    const endDate = document.getElementById('edit-end-date').value;
    const travelers = Number(document.getElementById('edit-travelers').value);
    const budget = Number(document.getElementById('edit-budget').value);
    const errors = {};

    if (destination.length < 2) errors.destination = 'Enter a destination (at least 2 characters).';
    if (!startDate) errors['start-date'] = 'Choose a start date.';
    if (!endDate) errors['end-date'] = 'Choose an end date.';
    else if (startDate && endDate < startDate) errors['end-date'] = 'End date must be on or after the start date.';
    else if (startDate && (Date.parse(endDate) - Date.parse(startDate)) / 86400000 + 1 !== trip.duration_days) {
      errors['end-date'] = 'Changing trip length requires a newly generated itinerary.';
    }
    if (!Number.isInteger(travelers) || travelers < 1 || travelers > 30) errors.travelers = 'Travelers must be between 1 and 30.';
    if (!(budget > 0)) errors.budget = 'Enter a budget greater than 0.';

    ['destination', 'start-date', 'end-date', 'travelers', 'budget'].forEach((field) => setEditError(field, errors[field] || ''));
    const first = Object.keys(errors)[0];
    if (first) document.getElementById('edit-' + first).focus();
    return !first;
  }

  async function saveEdit(event) {
    event.preventDefault();
    if (!validateEditForm()) return;

    const submit = document.getElementById('save-edit-trip');
    Auth.clearAlert('edit-alert');
    Auth.setLoading(submit, true, 'Saving...');
    try {
      trip = await API.trips.update(trip.id, {
        destination: document.getElementById('edit-destination').value.trim(),
        start_date: document.getElementById('edit-start-date').value,
        end_date: document.getElementById('edit-end-date').value,
        travelers_count: Number(document.getElementById('edit-travelers').value),
        budget_total: Number(document.getElementById('edit-budget').value),
        currency: document.getElementById('edit-currency').value,
        status: document.getElementById('edit-status').value,
        notes: document.getElementById('edit-notes').value.trim(),
      });
      closeEditDialog();
      activeDay = 'all';
      render();
      Auth.showAlert('alert', 'Trip updated and budget recalculated.', 'success');
    } catch (err) {
      Auth.showAlert('edit-alert', Auth.handleError(err), 'error');
    }
    Auth.setLoading(submit, false);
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

  async function load() {
    const id = new URLSearchParams(location.search).get('id');
    if (!id || !/^\d+$/.test(id)) {
      document.getElementById('content').innerHTML = '';
      Auth.showAlert('alert', 'No trip selected. Go back to your trips and choose one.', 'warning');
      return;
    }
    try {
      trip = await API.trips.get(id);
      render();
      document.getElementById('close-edit-dialog').addEventListener('click', closeEditDialog);
      document.getElementById('cancel-edit-trip').addEventListener('click', closeEditDialog);
      document.getElementById('edit-trip-form').addEventListener('submit', saveEdit);
    } catch (err) {
      document.getElementById('content').innerHTML = '';
      Auth.showAlert('alert', err.status === 404 ? 'Trip not found.' : Auth.handleError(err), 'error');
    }
    Auth.renderNavbarAuth();
  }

  document.addEventListener('DOMContentLoaded', load);
})();
