(function () {
  'use strict';

  Auth.redirectIfAuthenticated();

  // Only allow redirects to pages inside /pages/ (prevents open redirects).
  function safeNext() {
    const next = new URLSearchParams(location.search).get('next') || '';
    return /^[a-z-]+\.html(\?[\w=&-]*)?$/.test(next) ? next : 'dashboard.html';
  }

  document.addEventListener('DOMContentLoaded', () => {
    const form = document.getElementById('login-form');
    const email = document.getElementById('email');
    const password = document.getElementById('password');
    const submit = document.getElementById('submit-btn');

    if (new URLSearchParams(location.search).get('expired')) {
      Auth.showAlert('alert', 'Your session has expired. Please sign in again.', 'warning');
    }

    function setError(input, message) {
      document.getElementById(input.id + '-error').textContent = message;
      input.classList.toggle('is-invalid', !!message);
    }

    form.addEventListener('submit', async (e) => {
      e.preventDefault();
      Auth.clearAlert('alert');
      let valid = true;
      const emailValue = email.value.trim();
      if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(emailValue)) {
        setError(email, 'Enter a valid email address.');
        valid = false;
      } else setError(email, '');
      if (!password.value) {
        setError(password, 'Enter your password.');
        valid = false;
      } else setError(password, '');
      if (!valid) return;

      Auth.setLoading(submit, true, 'Signing in...');
      try {
        const res = await API.auth.login({ email: emailValue, password: password.value });
        Auth.setSession(res.token, res.user);
        location.href = safeNext();
      } catch (err) {
        Auth.showAlert('alert', Auth.handleError(err), 'error');
        Auth.setLoading(submit, false);
      }
    });
  });
})();
