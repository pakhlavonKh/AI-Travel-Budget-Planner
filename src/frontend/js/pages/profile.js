(function () {
  'use strict';

  const user = Auth.guardProtectedPage();
  if (!user) return;

  document.addEventListener('DOMContentLoaded', async () => {
    const form = document.getElementById('profile-form');
    const name = document.getElementById('name');
    const email = document.getElementById('email');
    const currency = document.getElementById('default_currency');
    const interestsBox = document.getElementById('interests');
    const submit = document.getElementById('submit-btn');

    Auth.renderInterestChips(interestsBox, 'interests');

    function fill(u) {
      name.value = u.name || '';
      email.value = u.email || '';
      currency.value = u.default_currency || 'USD';
      interestsBox.querySelectorAll('input').forEach((box) => {
        box.checked = (u.default_interests || []).includes(box.value);
      });
    }

    function setError(input, message) {
      Auth.setFieldError(input, input.id + '-error', message);
    }

    fill(user);
    try {
      const fresh = await API.users.getProfile();
      Auth.updateUser(fresh);
      fill(fresh);
    } catch (err) {
      Auth.showAlert('alert', Auth.handleError(err), 'error');
    }
    Auth.renderNavbarAuth();

    document.getElementById('logout-btn').addEventListener('click', () => Auth.logout());

    form.addEventListener('submit', async (e) => {
      e.preventDefault();
      Auth.clearAlert('alert');
      const nameErr = name.value.trim() ? '' : 'Enter your name.';
      const emailErr = /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email.value.trim()) ? '' : 'Enter a valid email address.';
      setError(name, nameErr);
      setError(email, emailErr);
      if (nameErr || emailErr) return;

      Auth.setLoading(submit, true, 'Saving...');
      try {
        const updated = await API.users.updateProfile({
          name: name.value.trim(),
          email: email.value.trim(),
          default_currency: currency.value,
          default_interests: Array.from(interestsBox.querySelectorAll('input:checked')).map((i) => i.value),
        });
        Auth.updateUser(updated);
        fill(updated);
        Auth.renderNavbarAuth();
        Auth.showAlert('alert', 'Profile saved.', 'success');
      } catch (err) {
        Auth.showAlert('alert', Auth.handleError(err), 'error');
      }
      Auth.setLoading(submit, false);
    });
  });
})();
