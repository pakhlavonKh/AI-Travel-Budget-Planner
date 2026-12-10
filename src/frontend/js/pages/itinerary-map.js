/**
 * Interactive itinerary map (Issue #34).
 *
 * - Geocodes activity locations with OpenStreetMap Nominatim (max 1 request/second,
 *   results cached in localStorage so each place is looked up only once per browser).
 * - Shows numbered, day-coloured pins and route lines with Leaflet + OpenStreetMap tiles.
 * - Follows the day tabs of itinerary.js: the selected day's pins and route are highlighted,
 *   other days are faded ("All days" shows every day in its own colour).
 * - Estimates travel time between consecutive activities (walk / public transport).
 *
 * Works without changes to itinerary.js: it watches the rendered page and the selected tab.
 * If Leaflet or geocoding is unavailable, the map section hides itself and the page works as before.
 */
(function () {
  'use strict';

  const GEOCODE_URL = 'https://nominatim.openstreetmap.org/search';
  const CACHE_KEY = 'atp_geocode_cache_v1';
  const GEOCODE_INTERVAL_MS = 1100; // Nominatim usage policy: max 1 request per second
  const DAY_COLORS = ['#0f766e', '#f97316', '#6366f1', '#e11d48', '#0ea5e9', '#a855f7', '#65a30d', '#ca8a04'];
  const PERIOD_ORDER = { Morning: 0, Afternoon: 1, Evening: 2 };
  const WALK_KMH = 4.8;
  const TRANSIT_KMH = 18;
  const TRANSIT_WAIT_MIN = 5;
  const DETOUR_FACTOR = 1.3; // straight line -> street distance
  const WALK_LIMIT_KM = 2;

  let trip = null;
  let tripKey = null;
  let map = null;
  let layers = null;
  let points = []; // { day, index, activity, lat, lng }
  let loadToken = 0;

  /* ------------------------------------------------------------------ */
  /* Helpers                                                             */
  /* ------------------------------------------------------------------ */

  const esc = (value) => (window.Auth && Auth.escapeHtml ? Auth.escapeHtml(value) : String(value ?? ''));

  function dayColor(dayNumber) {
    return DAY_COLORS[(Number(dayNumber) - 1) % DAY_COLORS.length];
  }

  function selectedDay() {
    const tab = document.querySelector('#day-tabs .tab[aria-selected="true"]');
    return tab ? tab.dataset.day : 'all';
  }

  function sortedActivities(day) {
    return (day.activities || [])
      .slice()
      .sort((a, b) => (PERIOD_ORDER[a.period] ?? 9) - (PERIOD_ORDER[b.period] ?? 9) || (a.sort_order || 0) - (b.sort_order || 0));
  }

  function haversineKm(a, b) {
    const R = 6371;
    const toRad = (d) => (d * Math.PI) / 180;
    const dLat = toRad(b.lat - a.lat);
    const dLng = toRad(b.lng - a.lng);
    const h = Math.sin(dLat / 2) ** 2 + Math.cos(toRad(a.lat)) * Math.cos(toRad(b.lat)) * Math.sin(dLng / 2) ** 2;
    return 2 * R * Math.asin(Math.sqrt(h));
  }

  /** Estimated door-to-door travel between two points. */
  function estimateTravel(a, b) {
    const km = haversineKm(a, b) * DETOUR_FACTOR;
    if (km <= WALK_LIMIT_KM) {
      return { km, minutes: Math.max(1, Math.round((km / WALK_KMH) * 60)), mode: 'walk' };
    }
    return { km, minutes: Math.round((km / TRANSIT_KMH) * 60 + TRANSIT_WAIT_MIN), mode: 'transit' };
  }

  function formatMinutes(min) {
    if (min < 60) return min + ' min';
    const h = Math.floor(min / 60);
    const m = min % 60;
    return h + ' h' + (m ? ' ' + m + ' min' : '');
  }

  /* ------------------------------------------------------------------ */
  /* Geocoding (Nominatim + localStorage cache)                          */
  /* ------------------------------------------------------------------ */

  function readCache() {
    try {
      return JSON.parse(localStorage.getItem(CACHE_KEY) || '{}');
    } catch (_) {
      return {};
    }
  }

  function writeCache(cache) {
    try {
      localStorage.setItem(CACHE_KEY, JSON.stringify(cache));
    } catch (_) {
      /* storage full or blocked: ignore */
    }
  }

  let lastRequestAt = 0;
  const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

  async function geocode(query) {
    const key = query.trim().toLowerCase();
    if (!key) return null;
    const cache = readCache();
    if (Object.prototype.hasOwnProperty.call(cache, key)) return cache[key];

    const wait = lastRequestAt + GEOCODE_INTERVAL_MS - Date.now();
    if (wait > 0) await sleep(wait);
    lastRequestAt = Date.now();

    let result = null;
    try {
      const url = GEOCODE_URL + '?format=jsonv2&limit=1&q=' + encodeURIComponent(query);
      const response = await fetch(url, { headers: { Accept: 'application/json' } });
      if (!response.ok) return null; // do not cache temporary failures
      const data = await response.json();
      if (Array.isArray(data) && data.length) {
        const lat = Number(data[0].lat);
        const lng = Number(data[0].lon);
        if (Number.isFinite(lat) && Number.isFinite(lng)) result = { lat, lng };
      }
    } catch (_) {
      return null;
    }
    cache[key] = result; // cache "not found" too, so it is not requested again
    writeCache(cache);
    return result;
  }

  /** Returns true when b is a plausible location for this trip (within ~150 km of the destination). */
  function nearDestination(center, b) {
    return !center || haversineKm(center, b) <= 150;
  }

  async function geocodeActivity(activity, destination, center) {
    const candidates = [];
    if (activity.location) candidates.push(activity.location + ', ' + destination);
    if (activity.title) candidates.push(activity.title + ', ' + destination);
    for (const query of candidates) {
      const hit = await geocode(query);
      if (hit && nearDestination(center, hit)) return hit;
    }
    return null;
  }

  /* ------------------------------------------------------------------ */
  /* DOM                                                                  */
  /* ------------------------------------------------------------------ */

  function injectStyles() {
    if (document.getElementById('itinerary-map-styles')) return;
    const style = document.createElement('style');
    style.id = 'itinerary-map-styles';
    style.textContent = [
      '.map-card{margin-bottom:1.25rem;padding:0;overflow:hidden}',
      '.map-card-header{display:flex;justify-content:space-between;align-items:center;gap:1rem;padding:.85rem 1.25rem;border-bottom:1px solid var(--color-border,#e2e8f0)}',
      '.map-card-header h3{margin:0;font-size:1.05rem}',
      '.map-status{font-size:.85rem;color:var(--color-muted,#64748b)}',
      '#itinerary-map{height:380px;width:100%;background:#e2e8f0}',
      '.map-legs{list-style:none;margin:0;padding:.75rem 1.25rem 1rem;display:grid;gap:.35rem;font-size:.9rem}',
      '.map-legs li{display:flex;justify-content:space-between;gap:1rem;border-bottom:1px dashed var(--color-border,#e2e8f0);padding-bottom:.35rem}',
      '.map-legs .leg-time{white-space:nowrap;font-weight:600}',
      '.map-legs .leg-day{font-weight:700;margin-top:.4rem;border:0}',
      '.map-pin{display:flex;align-items:center;justify-content:center;width:28px;height:28px;border-radius:50% 50% 50% 0;transform:rotate(-45deg);border:2px solid #fff;box-shadow:0 1px 4px rgba(0,0,0,.35)}',
      '.map-pin span{transform:rotate(45deg);color:#fff;font:700 12px/1 system-ui,sans-serif}',
      '.map-pin.is-faded{opacity:.35}',
      '.map-note{padding:0 1.25rem 1rem;margin:0;font-size:.8rem;color:var(--color-muted,#64748b)}',
      '@media (max-width:720px){#itinerary-map{height:300px}}',
      '@media print{.map-card{display:none!important}}',
    ].join('\n');
    document.head.appendChild(style);
  }

  function ensureContainer() {
    const tabs = document.getElementById('day-tabs');
    if (!tabs) return null;
    let card = document.getElementById('map-card');
    if (card && card.isConnected) return card;
    card = document.createElement('section');
    card.id = 'map-card';
    card.className = 'card map-card';
    card.innerHTML =
      '<div class="map-card-header"><h3>Map &amp; routes</h3><span class="map-status" id="map-status" role="status">Locating places...</span></div>' +
      '<div id="itinerary-map" role="region" aria-label="Map of the itinerary"></div>' +
      '<ul class="map-legs" id="map-legs" aria-label="Estimated travel times"></ul>' +
      '<p class="map-note">Pins are approximate (OpenStreetMap search). Travel times are rough estimates: walking up to 2 km, otherwise public transport.</p>';
    tabs.insertAdjacentElement('afterend', card);
    map = null;
    return card;
  }

  function setStatus(text) {
    const el = document.getElementById('map-status');
    if (el) el.textContent = text;
  }

  /* ------------------------------------------------------------------ */
  /* Map rendering                                                        */
  /* ------------------------------------------------------------------ */

  function createMap() {
    map = L.map('itinerary-map', { scrollWheelZoom: false });
    L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
      maxZoom: 19,
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
    }).addTo(map);
    layers = L.layerGroup().addTo(map);
  }

  function pinIcon(number, color, faded) {
    return L.divIcon({
      className: '',
      html: '<div class="map-pin' + (faded ? ' is-faded' : '') + '" style="background:' + color + '"><span>' + number + '</span></div>',
      iconSize: [28, 28],
      iconAnchor: [14, 28],
      popupAnchor: [0, -26],
    });
  }

  function draw() {
    if (!map || !layers) return;
    layers.clearLayers();
    const active = selectedDay();
    const highlighted = [];
    const byDay = new Map();
    points.forEach((p) => {
      if (!byDay.has(p.day)) byDay.set(p.day, []);
      byDay.get(p.day).push(p);
    });

    byDay.forEach((dayPoints, day) => {
      const isActive = active === 'all' || String(day) === String(active);
      const color = dayColor(day);
      const latlngs = dayPoints.map((p) => [p.lat, p.lng]);
      if (latlngs.length > 1) {
        L.polyline(latlngs, {
          color,
          weight: isActive ? 4 : 2,
          opacity: isActive ? 0.85 : 0.25,
          dashArray: isActive ? null : '4 6',
        }).addTo(layers);
      }
      dayPoints.forEach((p) => {
        const marker = L.marker([p.lat, p.lng], {
          icon: pinIcon(p.index, color, !isActive),
          zIndexOffset: isActive ? 1000 : 0,
          keyboard: true,
          title: 'Day ' + day + ' #' + p.index + ': ' + p.activity.title,
          alt: 'Day ' + day + ' stop ' + p.index,
        });
        marker.bindPopup(
          '<strong>Day ' + esc(day) + ' &middot; ' + esc(p.activity.period) + '</strong><br>' +
          esc(p.activity.title) + (p.activity.location ? '<br><small>' + esc(p.activity.location) + '</small>' : '')
        );
        marker.addTo(layers);
        if (isActive) highlighted.push([p.lat, p.lng]);
      });
    });

    if (highlighted.length === 1) map.setView(highlighted[0], 15);
    else if (highlighted.length > 1) map.fitBounds(highlighted, { padding: [40, 40], maxZoom: 16 });
    drawLegs(active);
  }

  function drawLegs(active) {
    const list = document.getElementById('map-legs');
    if (!list || !trip) return;
    const items = [];
    (trip.days || []).forEach((day) => {
      if (active !== 'all' && String(day.day_number) !== String(active)) return;
      const dayPoints = points.filter((p) => p.day === day.day_number);
      const legs = [];
      for (let i = 1; i < dayPoints.length; i += 1) {
        const from = dayPoints[i - 1];
        const to = dayPoints[i];
        const t = estimateTravel(from, to);
        legs.push(
          '<li><span>' + esc(from.activity.title) + ' &rarr; ' + esc(to.activity.title) + '</span>' +
          '<span class="leg-time">' + (t.mode === 'walk' ? '&#x1F6B6; ' : '&#x1F68C; ') +
          formatMinutes(t.minutes) + ' &middot; ' + t.km.toFixed(1) + ' km</span></li>'
        );
      }
      if (legs.length) {
        if (active === 'all') items.push('<li class="leg-day" style="color:' + dayColor(day.day_number) + '">Day ' + esc(day.day_number) + '</li>');
        items.push(...legs);
      }
    });
    list.innerHTML = items.join('') || '<li>No travel estimates for this day (fewer than two places found on the map).</li>';
  }

  /* ------------------------------------------------------------------ */
  /* Loading                                                              */
  /* ------------------------------------------------------------------ */

  async function fetchTrip() {
    const params = new URLSearchParams(location.search);
    const share = params.get('share');
    const id = params.get('id');
    if (share && API.shared) return { key: 'share:' + share, data: await API.shared.get(share) };
    if (id && /^\d+$/.test(id)) return { key: 'id:' + id, data: await API.trips.get(id) };
    return null;
  }

  async function loadPoints(token) {
    points = [];
    const center = await geocode(trip.destination);
    if (token !== loadToken) return;
    if (center && map) map.setView([center.lat, center.lng], 12);

    const total = trip.days.reduce((n, d) => n + (d.activities || []).length, 0);
    let done = 0;
    for (const day of trip.days) {
      let index = 0;
      for (const activity of sortedActivities(day)) {
        index += 1;
        const hit = await geocodeActivity(activity, trip.destination, center);
        if (token !== loadToken) return;
        done += 1;
        if (hit) points.push({ day: day.day_number, index, activity, lat: hit.lat, lng: hit.lng });
        setStatus('Locating places... ' + done + '/' + total);
        draw();
      }
    }
    const missing = total - points.length;
    setStatus(points.length ? points.length + ' of ' + total + ' places on the map' + (missing ? ' (' + missing + ' not found)' : '') : 'Places could not be located');
    if (!points.length && center) map.setView([center.lat, center.lng], 12);
  }

  function currentKey() {
    const params = new URLSearchParams(location.search);
    if (params.get('share')) return 'share:' + params.get('share');
    if (params.get('id')) return 'id:' + params.get('id');
    return null;
  }

  async function refresh() {
    if (typeof window.L === 'undefined') return; // Leaflet not loaded (offline): keep page as is
    const card = ensureContainer();
    if (!card) return;

    const key = currentKey();
    if (!key) return;
    if (tripKey !== key) {
      tripKey = key;
      trip = null;
      points = [];
      loadToken += 1;
      try {
        const fetched = await fetchTrip();
        if (!fetched || tripKey !== key) return;
        trip = fetched.data;
      } catch (_) {
        card.remove();
        return;
      }
      if (map) {
        map.remove();
        map = null;
      }
    }
    if (!trip) return;

    if (!map) {
      createMap();
      if (points.length) {
        draw();
        setStatus(points.length + ' places on the map');
      } else {
        loadToken += 1;
        loadPoints(loadToken);
      }
    } else {
      draw();
    }
  }

  function start() {
    const content = document.getElementById('content');
    if (!content) return;
    injectStyles();
    let scheduled = false;
    const observer = new MutationObserver((mutations) => {
      // Ignore DOM changes made by the map itself (tiles, markers, status text).
      const relevant = mutations.some((m) => {
        const card = document.getElementById('map-card');
        return !(card && card.contains(m.target));
      });
      if (!relevant || scheduled) return;
      scheduled = true;
      requestAnimationFrame(() => {
        scheduled = false;
        if (document.getElementById('day-tabs')) refresh();
      });
    });
    observer.observe(content, { childList: true, subtree: true, attributes: true, attributeFilter: ['aria-selected'] });
    window.addEventListener('atp:trip-updated', (event) => {
      trip = event && event.detail ? event.detail : null;
      tripKey = trip ? currentKey() : null;
      points = [];
      loadToken += 1;
      if (map) {
        map.remove();
        map = null;
      }
      if (trip && document.getElementById('day-tabs')) refresh();
    });
  }

  document.addEventListener('DOMContentLoaded', start);
})();
