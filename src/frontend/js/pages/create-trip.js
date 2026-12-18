(function () {
  'use strict';

  const user = Auth.guardProtectedPage();
  if (!user) return;

  function todayIso() {
    const d = new Date();
    return new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
  }

  function dayDiff(start, end) {
    return Math.round((Date.parse(end + 'T00:00:00Z') - Date.parse(start + 'T00:00:00Z')) / 86400000);
  }

  document.addEventListener('DOMContentLoaded', () => {
    const form = document.getElementById('trip-form');
    const f = {
      destination: document.getElementById('destination'),
      start_date: document.getElementById('start_date'),
      end_date: document.getElementById('end_date'),
      travelers_count: document.getElementById('travelers_count'),
      budget_total: document.getElementById('budget_total'),
      currency: document.getElementById('currency'),
      notes: document.getElementById('notes'),
      prompt: document.getElementById('prompt'),
    };
    const durationEl = document.getElementById('duration');
    const budgetHintEl = document.getElementById('budget-hint');
    const notesCount = document.getElementById('notes-count');
    const promptCount = document.getElementById('prompt-count');
    const submit = document.getElementById('submit-btn');
    const overlay = document.getElementById('loading-overlay');

    // Interests chips
    const interestsBox = document.getElementById('interests');
    Auth.renderInterestChips(interestsBox, 'interests');

    // Defaults from the user's profile (refreshed from backend if untouched by the user)
    let touchedCurrency = false;
    let touchedInterests = false;
    f.currency.addEventListener('change', () => { touchedCurrency = true; });
    interestsBox.addEventListener('change', () => { touchedInterests = true; });

    function applyProfileDefaults(profile) {
      if (!touchedCurrency && profile.default_currency) {
        f.currency.value = profile.default_currency;
      }
      if (!touchedInterests) {
        const defaults = new Set(profile.default_interests || []);
        interestsBox.querySelectorAll('input').forEach((box) => {
          box.checked = defaults.has(box.value);
        });
      }
    }

    applyProfileDefaults(user);
    API.users.getProfile()
      .then((profile) => {
        Auth.updateUser(profile);
        applyProfileDefaults(profile);
      })
      .catch((err) => {
        Auth.showAlert('alert', Auth.handleError(err), 'error');
      });

    const today = todayIso();
    f.start_date.min = today;
    f.end_date.min = today;

    // Support prefill from curated destination cards on the landing page
    const urlParams = new URLSearchParams(location.search);
    const qDest = urlParams.get('destination');
    const qBudget = urlParams.get('budget');
    const qCurrency = urlParams.get('currency');
    if (qDest) f.destination.value = qDest;
    if (qBudget && Number(qBudget) > 0) f.budget_total.value = qBudget;
    if (qCurrency && Array.from(f.currency.options).some((o) => o.value === qCurrency)) {
      f.currency.value = qCurrency;
      touchedCurrency = true;
    }

    function updateBudgetHint() {
      if (!budgetHintEl) return;
      const budget = Number(f.budget_total.value);
      const travelers = Number(f.travelers_count.value);
      if (!(budget > 0) || !(travelers >= 1)) {
        budgetHintEl.innerHTML = '';
        return;
      }
      const cur = f.currency.value || 'USD';
      const parts = [Auth.formatMoney(budget / travelers, cur) + ' / person'];
      if (f.start_date.value && f.end_date.value) {
        const days = dayDiff(f.start_date.value, f.end_date.value) + 1;
        if (days > 0) parts.push(Auth.formatMoney(budget / days, cur) + ' / day');
      }
      budgetHintEl.innerHTML = '<span class="budget-estimate-hint">&approx; ' + Auth.escapeHtml(parts.join(' \u00b7 ')) + '</span>';
    }

    function updateDuration() {
      const s = f.start_date.value;
      const e = f.end_date.value;
      if (s) f.end_date.min = s;
      if (s && e) {
        const days = dayDiff(s, e) + 1;
        durationEl.textContent = days > 0 ? days + (days === 1 ? ' day' : ' days') : 'Invalid dates';
      } else {
        durationEl.textContent = '—';
      }
      updateBudgetHint();
    }
    document.querySelectorAll('[data-quick-destination]').forEach((btn) => {
      btn.addEventListener('click', () => {
        f.destination.value = btn.dataset.quickDestination;
        setError('destination', '');
        if (!f.start_date.value) f.start_date.focus();
      });
    });
    f.start_date.addEventListener('change', () => {
      if (f.start_date.value && (!f.end_date.value || f.end_date.value < f.start_date.value)) {
        f.end_date.value = f.start_date.value;
      }
      updateDuration();
    });
    f.end_date.addEventListener('change', updateDuration);
    f.budget_total.addEventListener('input', updateBudgetHint);
    f.travelers_count.addEventListener('input', updateBudgetHint);
    f.currency.addEventListener('change', updateBudgetHint);
    f.notes.addEventListener('input', () => (notesCount.textContent = f.notes.value.length));
    if (f.prompt && promptCount) {
      f.prompt.addEventListener('input', () => (promptCount.textContent = f.prompt.value.length));
    }

    function setError(name, message) {
      Auth.setFieldError(f[name], name + '-error', message);
    }

    function validate() {
      const errors = {};
      const dest = f.destination.value.trim();
      if (dest.length < 2) errors.destination = 'Enter a destination (at least 2 characters).';
      if (!f.start_date.value) errors.start_date = 'Choose a start date.';
      else if (f.start_date.value < today) errors.start_date = 'Start date cannot be in the past.';
      if (!f.end_date.value) errors.end_date = 'Choose an end date.';
      else if (f.start_date.value && f.end_date.value < f.start_date.value) errors.end_date = 'End date must be after the start date.';
      else if (f.start_date.value && dayDiff(f.start_date.value, f.end_date.value) + 1 > 30) errors.end_date = 'Trips can be at most 30 days.';
      const travelers = Number(f.travelers_count.value);
      if (!Number.isInteger(travelers) || travelers < 1 || travelers > 30) errors.travelers_count = 'Travelers must be between 1 and 30.';
      const budget = Number(f.budget_total.value);
      if (!(budget > 0)) errors.budget_total = 'Enter a budget greater than 0.';

      ['destination', 'start_date', 'end_date', 'travelers_count', 'budget_total'].forEach((k) => setError(k, errors[k] || ''));
      const first = Object.keys(errors)[0];
      if (first) f[first].focus();
      return !first;
    }

    form.addEventListener('submit', async (e) => {
      e.preventDefault();
      Auth.clearAlert('alert');
      if (!validate()) return;

      const request = {
        destination: f.destination.value.trim(),
        start_date: f.start_date.value,
        end_date: f.end_date.value,
        travelers_count: Number(f.travelers_count.value),
        budget_total: Number(f.budget_total.value),
        currency: f.currency.value,
        pace: form.querySelector('input[name="pace"]:checked').value,
        interests: Array.from(form.querySelectorAll('input[name="interests"]:checked')).map((i) => i.value),
        notes: f.notes.value.trim(),
        prompt: f.prompt ? f.prompt.value.trim() : '',
      };

      Auth.setLoading(submit, true, 'Generating...');
      overlay.classList.add('is-visible');
      try {
        const generated = await API.itineraries.generate(request);
        const saved = await API.trips.create(generated);
        location.href = 'itinerary.html?id=' + encodeURIComponent(saved.id);
      } catch (err) {
        overlay.classList.remove('is-visible');
        Auth.setLoading(submit, false);
        if (err.errors && err.errors.length) {
          err.errors.forEach((fe) => setError(fe.field, fe.message));
        }
        Auth.showAlert('alert', Auth.handleError(err), 'error');
        window.scrollTo({ top: 0, behavior: 'smooth' });
      }
      Auth.renderNavbarAuth();
    });
  });
})();
