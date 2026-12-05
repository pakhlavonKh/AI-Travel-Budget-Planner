(function () {
  'use strict';

  document.addEventListener('DOMContentLoaded', () => {
    if (!Auth.isAuthenticated()) return;
    ['hero-cta', 'bottom-cta'].forEach((id) => {
      const link = document.getElementById(id);
      if (link) {
        link.href = Auth.pageUrl('create-trip.html');
        link.textContent = 'Plan a new trip';
      }
    });
  });
})();
