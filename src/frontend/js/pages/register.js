(function () {
  'use strict';

  Auth.redirectIfAuthenticated();

  document.addEventListener('DOMContentLoaded', () => {
    const form = document.getElementById('register-form');
    const fields = ['name', 'email', 'password', 'confirm'].reduce((acc, id) => {
      acc[id] = document.getElementById(id);
      return acc;
    }, {});
    const submit = document.getElementById('submit-btn');

    function setError(input, message) {
      document.getElementById(input.id + '-error').textContent = message;
      input.classList.toggle('is-invalid', !!message);
    }

    function validate() {
      const errors = {
        name: fields.name.value.trim() ? '' : 'Enter your name.',
        email: /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(fields.email.value.trim()) ? '' : 'Enter a valid email address.',
        password: fields.password.value.length >= 6 ? '' : 'Password must be at least 6 characters.',
        confirm: fields.confirm.value === fields.password.value && fields.confirm.value ? '' : 'Passwords do not match.',
      };
      Object.keys(errors).forEach((k) => setError(fields[k], errors[k]));
      return Object.values(errors).every((m) => !m);
    }

    form.addEventListener('submit', async (e) => {
      e.preventDefault();
      Auth.clearAlert('alert');
      if (!validate()) return;

      Auth.setLoading(submit, true, 'Creating account...');
      try {
        const res = await API.auth.register({
          name: fields.name.value.trim(),
          email: fields.email.value.trim(),
          password: fields.password.value,
        });
        Auth.setSession(res.token, res.user);
        Auth.showAlert('alert', 'Account created! Redirecting...', 'success');
        setTimeout(() => (location.href = 'create-trip.html'), 600);
      } catch (err) {
        Auth.showAlert('alert', Auth.handleError(err), 'error');
        Auth.setLoading(submit, false);
      }
    });
  });
})();
