/**
 * Session management and shared UI helpers.
 * Depends on js/api.js (window.API).
 */
(function (global) {
  'use strict';

  const { TOKEN_KEY, USER_KEY } = global.API.storageKeys;

  const INTEREST_LABELS = {
    history: 'History', culture: 'Culture', food: 'Food & Drink', nature: 'Nature',
    art: 'Art & Museums', nightlife: 'Nightlife', shopping: 'Shopping', adventure: 'Adventure',
  };

  // True when the current page lives in /pages/; used to build relative links.
  function inPagesDir() {
    return /\/pages\/[^/]*$/.test(global.location.pathname);
  }
  function pageUrl(page) {
    return (inPagesDir() ? '' : 'pages/') + page;
  }
  function homeUrl() {
    return inPagesDir() ? '../index.html' : 'index.html';
  }

  function escapeHtml(value) {
    return String(value === null || value === undefined ? '' : value)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function formatMoney(amount, currency) {
    try {
      return new Intl.NumberFormat(undefined, {
        style: 'currency',
        currency,
        maximumFractionDigits: currency === 'JPY' ? 0 : 2,
      }).format(amount);
    } catch (_) {
      return amount + ' ' + currency;
    }
  }

  function formatDate(iso) {
    if (!iso) return '';
    const d = new Date(iso + 'T00:00:00');
    return d.toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' });
  }

  const Auth = {
    INTEREST_LABELS,
    escapeHtml,
    formatMoney,
    formatDate,
    pageUrl,
    homeUrl,

    getToken() {
      return localStorage.getItem(TOKEN_KEY);
    },

    getUser() {
      try {
        return JSON.parse(localStorage.getItem(USER_KEY));
      } catch (_) {
        return null;
      }
    },

    setSession(token, user) {
      localStorage.setItem(TOKEN_KEY, token);
      localStorage.setItem(USER_KEY, JSON.stringify(user));
    },

    updateUser(user) {
      localStorage.setItem(USER_KEY, JSON.stringify(user));
    },

    isAuthenticated() {
      return !!Auth.getToken() && !!Auth.getUser();
    },

    logout(redirect = true) {
      localStorage.removeItem(TOKEN_KEY);
      localStorage.removeItem(USER_KEY);
      if (redirect) global.location.href = pageUrl('login.html');
    },

    /** Redirects to the login page when there is no session. Returns the user otherwise. */
    requireAuth() {
      if (!Auth.isAuthenticated()) {
        const next = encodeURIComponent(global.location.pathname.split('/').pop() + global.location.search);
        global.location.replace(pageUrl('login.html') + '?next=' + next);
        return null;
      }
      return Auth.getUser();
    },

    /** Guards pages that require an authenticated user. */
    guardProtectedPage() {
      return Auth.requireAuth();
    },

    /** Sends an already-signed-in user away from login/register pages. */
    redirectIfAuthenticated() {
      if (Auth.isAuthenticated()) global.location.replace(pageUrl('dashboard.html'));
    },

    /** Handles API errors uniformly; a 401 ends the session. Returns a display message. */
    handleError(err) {
      if (err && err.status === 401 && Auth.getToken()) {
        Auth.logout(false);
        global.location.href = pageUrl('login.html') + '?expired=1';
        return 'Your session has expired. Please sign in again.';
      }
      if (err && err.errors && err.errors.length) {
        return err.errors.map((e) => e.message).join(' ');
      }
      return (err && err.message) || 'Something went wrong. Please try again.';
    },

    renderNavbarAuth() {
      const container = document.getElementById('nav-auth');
      if (!container) return;
      const demo = global.API.isMockMode()
        ? '<span class="badge badge-warning" title="Backend unreachable - data is stored in this browser only">Demo mode</span>'
        : '';
      if (Auth.isAuthenticated()) {
        const user = Auth.getUser();
        container.innerHTML =
          demo +
          '<a class="nav-link" href="' + pageUrl('dashboard.html') + '">My Trips</a>' +
          '<a class="nav-link" href="' + pageUrl('create-trip.html') + '">Plan a Trip</a>' +
          '<a class="nav-link nav-user" href="' + pageUrl('profile.html') + '">' + escapeHtml(user.name) + '</a>' +
          '<button type="button" class="btn btn-ghost btn-sm" id="nav-logout">Sign out</button>';
        document.getElementById('nav-logout').addEventListener('click', () => Auth.logout());
      } else {
        container.innerHTML =
          demo +
          '<a class="nav-link" href="' + pageUrl('login.html') + '">Sign in</a>' +
          '<a class="btn btn-primary btn-sm" href="' + pageUrl('register.html') + '">Get started</a>';
      }
      const toggle = document.getElementById('nav-toggle');
      if (toggle && !toggle.dataset.bound) {
        toggle.dataset.bound = '1';
        toggle.addEventListener('click', () => {
          const open = document.body.classList.toggle('nav-open');
          toggle.setAttribute('aria-expanded', String(open));
        });
      }
    },

    initPasswordToggles() {
      document.querySelectorAll('[data-toggle-password]').forEach((btn) => {
        btn.addEventListener('click', () => {
          const input = document.getElementById(btn.dataset.togglePassword);
          if (!input) return;
          const show = input.type === 'password';
          input.type = show ? 'text' : 'password';
          btn.textContent = show ? 'Hide' : 'Show';
          btn.setAttribute('aria-pressed', String(show));
        });
      });
    },

    /** Shows an inline alert inside `container` (element or id). type: success | error | info | warning */
    showAlert(container, message, type = 'info') {
      const el = typeof container === 'string' ? document.getElementById(container) : container;
      if (!el) return;
      el.innerHTML = '<div class="alert alert-' + type + '" role="' + (type === 'error' ? 'alert' : 'status') + '">' + escapeHtml(message) + '</div>';
    },

    clearAlert(container) {
      const el = typeof container === 'string' ? document.getElementById(container) : container;
      if (el) el.innerHTML = '';
    },

    setFieldError(input, errorEl, message) {
      const err = typeof errorEl === 'string' ? document.getElementById(errorEl) : errorEl;
      if (err) err.textContent = message || '';
      if (input) {
        input.classList.toggle('is-invalid', !!message);
        if (message) input.setAttribute('aria-invalid', 'true');
        else input.removeAttribute('aria-invalid');
      }
    },

    renderInterestChips(container, inputName = 'interests') {
      if (!container) return;
      container.innerHTML = '';
      global.API.constants.INTERESTS.forEach((key) => {
        const label = document.createElement('label');
        label.className = 'chip';
        const input = document.createElement('input');
        input.type = 'checkbox';
        input.name = inputName;
        input.value = key;
        const span = document.createElement('span');
        span.textContent = INTEREST_LABELS[key];
        label.append(input, span);
        container.appendChild(label);
      });
    },

    setLoading(button, loading, text) {
      if (!button) return;
      if (loading) {
        button.dataset.label = button.textContent;
        button.disabled = true;
        button.innerHTML = '<span class="spinner" aria-hidden="true"></span>' + escapeHtml(text || 'Loading...');
      } else {
        button.disabled = false;
        button.textContent = button.dataset.label || button.textContent;
      }
    },
  };

  global.Auth = Auth;

  document.addEventListener('DOMContentLoaded', () => {
    Auth.renderNavbarAuth();
    Auth.initPasswordToggles();
    const year = document.getElementById('year');
    if (year) year.textContent = new Date().getFullYear();
  });
})(window);
