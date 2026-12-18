(function () {
  'use strict';

  const SAMPLES = {
    rome: {
      title: 'Rome, Italy',
      meta: '3 days · 2 travelers · Balanced pace',
      currency: 'EUR',
      budget: 1500,
      estimated: 1325,
      categories: [
        { name: 'Accommodation', amount: 540 },
        { name: 'Food', amount: 360 },
        { name: 'Transportation', amount: 85 },
        { name: 'Attractions & Activities', amount: 250 },
        { name: 'Miscellaneous', amount: 90 },
      ],
      activities: [
        { period: 'Morning', title: 'Colosseum & Roman Forum', desc: 'Guided entry through the amphitheater and Palatine Hill.', cost: 48 },
        { period: 'Afternoon', title: 'Pantheon & Piazza Navona', desc: 'Self-guided walk through historic piazzas and espresso stops.', cost: 12 },
        { period: 'Evening', title: 'Trastevere Trattoria Dinner', desc: 'Classic Roman pasta and gelato along cobblestone lanes.', cost: 65 },
      ],
    },
    tokyo: {
      title: 'Tokyo, Japan',
      meta: '5 days · 2 travelers · Fast pace',
      currency: 'JPY',
      budget: 220000,
      estimated: 185000,
      categories: [
        { name: 'Accommodation', amount: 82000 },
        { name: 'Food', amount: 46000 },
        { name: 'Transportation', amount: 18000 },
        { name: 'Attractions & Activities', amount: 27000 },
        { name: 'Miscellaneous', amount: 12000 },
      ],
      activities: [
        { period: 'Morning', title: 'Senso-ji Temple & Nakamise', desc: 'Early visit to Asakusa’s oldest Buddhist temple and market.', cost: 0 },
        { period: 'Afternoon', title: 'Meiji Shrine & Harajuku', desc: 'Forested shrine walk followed by Omotesando architecture.', cost: 1800 },
        { period: 'Evening', title: 'Shinjuku Omoide Yokocho', desc: 'Yakitori alley dinner and Tokyo Metropolitan night view.', cost: 6400 },
      ],
    },
    istanbul: {
      title: 'Istanbul, Türkiye',
      meta: '4 days · 2 travelers · Balanced pace',
      currency: 'TRY',
      budget: 32000,
      estimated: 28400,
      categories: [
        { name: 'Accommodation', amount: 11200 },
        { name: 'Food', amount: 7800 },
        { name: 'Transportation', amount: 2100 },
        { name: 'Attractions & Activities', amount: 5200 },
        { name: 'Miscellaneous', amount: 2100 },
      ],
      activities: [
        { period: 'Morning', title: 'Hagia Sophia & Sultanahmet', desc: 'Explore the historic peninsula and Basilica Cistern.', cost: 1450 },
        { period: 'Afternoon', title: 'Bosphorus Ferry to Kadıköy', desc: 'Scenic public ferry crossing and spice market tasting.', cost: 320 },
        { period: 'Evening', title: 'Karaköy Seaside Dinner', desc: 'Meze, grilled sea bass, and Turkish tea by the water.', cost: 1850 },
      ],
    },
  };

  function renderSample(key) {
    const s = SAMPLES[key] || SAMPLES.rome;
    const body = document.getElementById('sample-body');
    if (!body) return;
    const esc = Auth.escapeHtml;
    const money = (v) => esc(Auth.formatMoney(v, s.currency));
    const pct = Math.round((s.estimated / s.budget) * 100);

    const bar = s.categories.map((c) => {
      const w = ((c.amount / s.estimated) * 100).toFixed(1);
      return '<div class="category-bar-segment" data-category="' + esc(c.name) + '" style="width:' + w + '%"></div>';
    }).join('');

    const rows = s.categories.map((c) =>
      '<div class="preview-row" style="display:flex;justify-content:space-between;padding:0.45rem 0;border-bottom:1px dashed var(--color-border);font-size:0.94rem;">' +
        '<span>' + esc(c.name) + '</span><strong>' + money(c.amount) + '</strong>' +
      '</div>'
    ).join('');

    const acts = s.activities.map((a) =>
      '<div class="showcase-day-item">' +
        '<div><span class="activity-period-badge" data-period="' + esc(a.period) + '" style="font-size:0.78rem;font-weight:700;">' + esc(a.period) + '</span></div>' +
        '<div style="flex:1;">' +
          '<strong>' + esc(a.title) + '</strong>' +
          '<div class="text-muted" style="font-size:0.88rem;">' + esc(a.desc) + '</div>' +
        '</div>' +
        '<div style="font-weight:700;white-space:nowrap;">' + (a.cost === 0 ? 'Free' : money(a.cost)) + '</div>' +
      '</div>'
    ).join('');

    body.innerHTML =
      '<div>' +
        '<div style="display:flex;justify-content:space-between;align-items:baseline;gap:0.5rem;margin-bottom:0.75rem;">' +
          '<div><h3 style="margin:0;">' + esc(s.title) + '</h3><div class="text-muted" style="font-size:0.88rem;">' + esc(s.meta) + '</div></div>' +
          '<span class="badge badge-success">' + pct + '% of budget</span>' +
        '</div>' +
        '<div class="category-bar" aria-hidden="true">' + bar + '</div>' +
        rows +
        '<div style="display:flex;justify-content:space-between;padding-top:0.65rem;font-size:1.02rem;">' +
          '<strong>Estimated total</strong><strong>' + money(s.estimated) + ' / ' + money(s.budget) + '</strong>' +
        '</div>' +
      '</div>' +
      '<div>' +
        '<div style="font-size:0.82rem;font-weight:700;text-transform:uppercase;letter-spacing:0.05em;color:var(--color-muted);margin-bottom:0.6rem;">Day 1 Preview</div>' +
        acts +
      '</div>';

    document.querySelectorAll('#sample-tabs .tab').forEach((tab) => {
      tab.setAttribute('aria-selected', String(tab.dataset.sample === key));
    });
  }

  document.addEventListener('DOMContentLoaded', () => {
    const tabs = document.getElementById('sample-tabs');
    if (tabs) {
      renderSample('rome');
      tabs.addEventListener('click', (e) => {
        const btn = e.target.closest('[data-sample]');
        if (btn) renderSample(btn.dataset.sample);
      });
    }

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
