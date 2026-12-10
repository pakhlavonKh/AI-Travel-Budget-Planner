/**
 * Weather summary on the itinerary page (Issue #35).
 *
 * Calls GET /api/trips/{id}/weather (backend adapter for Open-Meteo, no API key needed)
 * and shows a forecast, recorded weather, or a seasonal estimate for the trip dates.
 * If the weather service is unavailable the card is simply not shown: the itinerary
 * and budget keep working. Weather never changes the budget.
 */
(function () {
  'use strict';

  const ICONS = [
    [[0, 1], '☀️'],            // sun
    [[2], '⛅'],                     // sun behind cloud
    [[3, 45, 48], '☁️'],       // cloud / fog
    [[51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 80, 81, 82], '🌧️'], // rain
    [[71, 73, 75, 77, 85, 86], '❄️'],   // snow
    [[95, 96, 99], '⛈️'],      // thunderstorm
  ];
  const KIND_LABEL = {
    forecast: 'Forecast',
    seasonal: 'Seasonal estimate',
    observed: 'Recorded weather',
  };

  let loadedFor = null;
  let weather = null;
  let loading = false;

  const esc = (value) => (window.Auth && Auth.escapeHtml ? Auth.escapeHtml(value) : String(value ?? ''));

  function icon(code) {
    for (const [codes, emoji] of ICONS) if (codes.includes(code)) return emoji;
    return '🌡️'; // thermometer
  }

  function temp(value) {
    return value === null || value === undefined ? '–' : Math.round(value) + '°';
  }

  function shortDate(iso) {
    const d = new Date(iso + 'T00:00:00');
    return d.toLocaleDateString(undefined, { weekday: 'short', day: 'numeric', month: 'short' });
  }

  function injectStyles() {
    if (document.getElementById('itinerary-weather-styles')) return;
    const style = document.createElement('style');
    style.id = 'itinerary-weather-styles';
    style.textContent = [
      '.weather-card{margin-bottom:1.25rem}',
      '.weather-head{display:flex;flex-wrap:wrap;justify-content:space-between;align-items:baseline;gap:.5rem;margin-bottom:.6rem}',
      '.weather-head h3{margin:0;font-size:1.05rem}',
      '.weather-summary{margin:.1rem 0 .75rem}',
      '.weather-tips{margin:0 0 .75rem;padding-left:1.1rem;font-size:.9rem}',
      '.weather-days{display:flex;gap:.5rem;overflow-x:auto;padding-bottom:.25rem}',
      '.weather-day{flex:0 0 auto;min-width:96px;text-align:center;border:1px solid var(--color-border,#e2e8f0);border-radius:var(--radius,10px);padding:.5rem .4rem;font-size:.85rem}',
      '.weather-day .w-icon{font-size:1.5rem;line-height:1.4}',
      '.weather-day .w-temp{font-weight:700}',
      '.weather-day .w-rain{color:var(--color-info,#1e40af);font-size:.78rem}',
      '.weather-source{margin:.6rem 0 0;font-size:.78rem;color:var(--color-muted,#64748b)}',
      '@media print{.weather-day{break-inside:avoid}}',
    ].join('\n');
    document.head.appendChild(style);
  }

  function render() {
    const tabs = document.getElementById('day-tabs');
    if (!tabs || !weather || !weather.available) return;
    const heading = tabs.previousElementSibling; // "Itinerary" <h2>
    if (!heading) return;
    let card = document.getElementById('weather-card');
    if (card && card.isConnected) return;

    const s = weather.summary || {};
    const days = (weather.days || []).map((d) =>
      '<div class="weather-day" title="' + esc(d.description) + '">' +
        '<div>' + esc(shortDate(d.date)) + '</div>' +
        '<div class="w-icon" aria-hidden="true">' + icon(d.weather_code) + '</div>' +
        '<div class="w-temp">' + temp(d.temp_max) + ' / ' + temp(d.temp_min) + '</div>' +
        '<div class="text-muted">' + esc(d.description) + '</div>' +
        (d.precipitation_probability !== null && d.precipitation_probability !== undefined
          ? '<div class="w-rain">Rain ' + Math.round(d.precipitation_probability) + '%</div>'
          : d.precipitation_mm ? '<div class="w-rain">' + esc(d.precipitation_mm) + ' mm</div>' : '') +
      '</div>'
    );
    const place = weather.location ? weather.location.name + (weather.location.country ? ', ' + weather.location.country : '') : '';

    card = document.createElement('section');
    card.id = 'weather-card';
    card.className = 'card weather-card';
    card.setAttribute('aria-label', 'Weather for the trip dates');
    card.innerHTML =
      '<div class="weather-head"><h3>Weather</h3>' +
        '<span class="badge">' + esc(KIND_LABEL[weather.kind] || 'Weather') + '</span></div>' +
      '<p class="weather-summary">' + esc(s.text || '') + '</p>' +
      ((s.tips || []).length ? '<ul class="weather-tips">' + s.tips.map((t) => '<li>' + esc(t) + '</li>').join('') + '</ul>' : '') +
      '<div class="weather-days">' + days.join('') + '</div>' +
      '<p class="weather-source">' + esc(place) + ' &middot; Weather data by ' +
        '<a href="https://open-meteo.com/" target="_blank" rel="noopener noreferrer">Open-Meteo.com</a>' +
        (weather.kind === 'seasonal' ? ' &middot; based on the same dates in previous years, not a forecast' : '') +
        ' &middot; does not affect the budget</p>';
    heading.insertAdjacentElement('beforebegin', card);
  }

  async function refresh() {
    const params = new URLSearchParams(location.search);
    const id = params.get('id');
    if (params.get('share') || !id || !/^\d+$/.test(id)) return; // owner-only endpoint
    if (!document.getElementById('day-tabs')) return;

    if (loadedFor === id) {
      render();
      return;
    }
    if (loading) return;
    loading = true;
    try {
      const data = await API.trips.weather(id);
      loadedFor = id;
      weather = data;
      render();
    } catch (_) {
      loadedFor = id; // do not retry on every re-render; page works without weather
      weather = null;
    } finally {
      loading = false;
    }
  }

  function start() {
    const content = document.getElementById('content');
    if (!content || !window.API) return;
    injectStyles();
    let scheduled = false;
    new MutationObserver((mutations) => {
      const card = document.getElementById('weather-card');
      const relevant = mutations.some((m) => !(card && card.contains(m.target)) && m.target !== card);
      if (!relevant || scheduled) return;
      scheduled = true;
      requestAnimationFrame(() => {
        scheduled = false;
        refresh();
      });
    }).observe(content, { childList: true, subtree: true });
    window.addEventListener('atp:trip-updated', () => {
      loadedFor = null;
      weather = null;
      loading = false;
      const existing = document.getElementById('weather-card');
      if (existing) existing.remove();
      refresh();
    });
  }

  document.addEventListener('DOMContentLoaded', start);
})();
