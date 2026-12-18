(function () {
  'use strict';

  const currentUser = Auth.guardProtectedPage();
  if (!currentUser) return;
  if (!currentUser.is_admin) {
    location.replace('dashboard.html');
    return;
  }

  const esc = Auth.escapeHtml;
  const STATUS_BADGE = { planned: 'badge-info', completed: 'badge-success', cancelled: '' };

  let users = [];
  let trips = [];

  function renderStats(stats) {
    document.getElementById('stat-users').textContent = stats.total_users;
    document.getElementById('stat-trips').textContent = stats.total_trips;
    document.getElementById('stat-shares').textContent = stats.shared_trips;
    document.getElementById('stat-over').textContent = stats.over_budget_trips;
    document.getElementById('status-summary').textContent =
      stats.planned_trips + ' planned · ' + stats.completed_trips + ' completed · ' + stats.cancelled_trips + ' cancelled · ' + stats.admin_users + ' admins';

    const destBox = document.getElementById('top-destinations');
    if (!stats.top_destinations || !stats.top_destinations.length) {
      destBox.innerHTML = '<span class="text-muted">No trips created yet.</span>';
      return;
    }
    destBox.innerHTML = stats.top_destinations
      .map((d) => '<span class="badge">' + esc(d.destination) + ' &middot; ' + esc(d.count) + '</span>')
      .join('');
  }

  function renderUsers() {
    const q = (document.getElementById('search-users').value || '').trim().toLowerCase();
    const filtered = users.filter((u) => !q || u.name.toLowerCase().includes(q) || u.email.toLowerCase().includes(q));
    document.getElementById('users-count').textContent = filtered.length;
    const tbody = document.getElementById('users-tbody');
    if (!filtered.length) {
      tbody.innerHTML = '<tr><td colspan="6" class="text-muted">No matching users.</td></tr>';
      return;
    }
    tbody.innerHTML = filtered.map((u) => {
      const isSelf = u.id === currentUser.id;
      const roleBadge = u.is_admin ? '<span class="badge badge-info">Admin</span>' : '<span class="badge">Traveler</span>';
      const actionBtn = isSelf
        ? '<span class="text-muted" style="font-size:0.84rem;">Current session</span>'
        : '<button type="button" class="btn btn-secondary btn-sm" data-toggle-role="' + esc(u.id) + '" data-next-admin="' + (!u.is_admin) + '">' +
            (u.is_admin ? 'Remove admin' : 'Make admin') +
          '</button>';
      return (
        '<tr>' +
          '<td><strong>' + esc(u.name) + '</strong><div class="text-muted" style="font-size:0.84rem;">' + esc(u.email) + '</div></td>' +
          '<td>' + esc(u.default_currency) + '</td>' +
          '<td>' + esc(u.trip_count) + '</td>' +
          '<td>' + roleBadge + '</td>' +
          '<td>' + esc(Auth.formatDate(String(u.created_at).slice(0, 10))) + '</td>' +
          '<td>' + actionBtn + '</td>' +
        '</tr>'
      );
    }).join('');
  }

  function renderTrips() {
    const q = (document.getElementById('search-all-trips').value || '').trim().toLowerCase();
    const filtered = trips.filter((t) =>
      !q ||
      t.destination.toLowerCase().includes(q) ||
      t.owner_name.toLowerCase().includes(q) ||
      t.owner_email.toLowerCase().includes(q)
    );
    document.getElementById('trips-count').textContent = filtered.length;
    const tbody = document.getElementById('trips-tbody');
    if (!filtered.length) {
      tbody.innerHTML = '<tr><td colspan="6" class="text-muted">No matching trips.</td></tr>';
      return;
    }
    tbody.innerHTML = filtered.map((t) => {
      const statusLabel = t.status ? t.status.charAt(0).toUpperCase() + t.status.slice(1) : '';
      const budgetClass = t.over_budget ? 'badge-danger' : 'badge-success';
      return (
        '<tr>' +
          '<td><strong>' + esc(t.destination) + '</strong>' + (t.is_lower_cost_variant ? ' <span class="badge badge-warning">Lower-cost</span>' : '') + '</td>' +
          '<td>' + esc(t.owner_name) + '<div class="text-muted" style="font-size:0.82rem;">' + esc(t.owner_email) + '</div></td>' +
          '<td>' + esc(Auth.formatDate(t.start_date)) + ' &ndash; ' + esc(Auth.formatDate(t.end_date)) + '</td>' +
          '<td><strong>' + esc(Auth.formatMoney(t.estimated_total, t.currency)) + '</strong> / ' + esc(Auth.formatMoney(t.budget_total, t.currency)) +
            ' <div><span class="badge ' + budgetClass + '">' + (t.over_budget ? 'Over budget' : 'Within budget') + '</span></div></td>' +
          '<td><span class="badge ' + (STATUS_BADGE[t.status] || '') + '">' + esc(statusLabel) + '</span></td>' +
          '<td><button type="button" class="btn btn-danger btn-sm" data-admin-delete="' + esc(t.id) + '" data-name="' + esc(t.destination) + '">Delete</button></td>' +
        '</tr>'
      );
    }).join('');
  }

  async function loadAll() {
    Auth.clearAlert('alert');
    try {
      const [stats, userList, tripList] = await Promise.all([
        API.admin.stats(),
        API.admin.users(),
        API.admin.trips(),
      ]);
      users = userList;
      trips = tripList;
      renderStats(stats);
      renderUsers();
      renderTrips();
    } catch (err) {
      if (err && err.status === 403) {
        location.replace('dashboard.html');
        return;
      }
      Auth.showAlert('alert', Auth.handleError(err), 'error');
    }
  }

  document.addEventListener('DOMContentLoaded', () => {
    document.getElementById('refresh-admin-btn').addEventListener('click', loadAll);
    document.getElementById('search-users').addEventListener('input', renderUsers);
    document.getElementById('search-all-trips').addEventListener('input', renderTrips);

    document.getElementById('users-tbody').addEventListener('click', async (e) => {
      const btn = e.target.closest('[data-toggle-role]');
      if (!btn) return;
      const id = btn.dataset.toggleRole;
      const nextAdmin = btn.dataset.nextAdmin === 'true';
      Auth.setLoading(btn, true, 'Saving...');
      try {
        const updated = await API.admin.setRole(id, nextAdmin);
        users = users.map((u) => (u.id === updated.id ? updated : u));
        renderUsers();
        const stats = await API.admin.stats();
        renderStats(stats);
        Auth.showAlert('alert', updated.name + ' is now ' + (updated.is_admin ? 'an Admin.' : 'a regular Traveler.'), 'success');
      } catch (err) {
        Auth.setLoading(btn, false);
        Auth.showAlert('alert', Auth.handleError(err), 'error');
      }
    });

    document.getElementById('trips-tbody').addEventListener('click', async (e) => {
      const btn = e.target.closest('[data-admin-delete]');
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
        await API.admin.deleteTrip(btn.dataset.adminDelete);
        trips = trips.filter((t) => String(t.id) !== btn.dataset.adminDelete);
        renderTrips();
        const stats = await API.admin.stats();
        renderStats(stats);
        Auth.showAlert('alert', 'Deleted trip to ' + btn.dataset.name + '.', 'success');
      } catch (err) {
        Auth.setLoading(btn, false);
        Auth.showAlert('alert', Auth.handleError(err), 'error');
      }
    });

    loadAll();
  });
})();
