/**
 * Centralized HTTP client for the AI Travel Planner backend.
 *
 * Follows docs/api-contract.md. Connects to FastAPI by default, supports `?mock=1` / `?mock=0`,
 * and falls back to in-browser MockStorage when the backend is unreachable (network error only).
 */
(function (global) {
  'use strict';

  const API_BASE_URL = 'http://127.0.0.1:8000/api';
  const DEFAULT_TIMEOUT_MS = 15000;
  const LLM_TIMEOUT_MS = 60000;
  const PROBE_TIMEOUT_MS = 1500;
  const MOCK_REPROBE_MS = 5000;

  const TOKEN_KEY = 'atp_token';
  const USER_KEY = 'atp_user';
  const MOCK_MODE_KEY = 'atp_mock_mode';
  const MOCK_FORCED_KEY = 'atp_mock_mode_forced';
  const MOCK_SINCE_KEY = 'atp_mock_since';

  const mockParam = new URLSearchParams(global.location.search).get('mock');
  if (mockParam === '1') {
    sessionStorage.setItem(MOCK_MODE_KEY, '1');
    sessionStorage.setItem(MOCK_FORCED_KEY, '1');
  } else if (mockParam === '0') {
    sessionStorage.removeItem(MOCK_MODE_KEY);
    sessionStorage.removeItem(MOCK_FORCED_KEY);
    sessionStorage.removeItem(MOCK_SINCE_KEY);
  }

  const CURRENCIES = ['USD', 'EUR', 'GBP', 'TRY', 'JPY'];
  const PACES = ['relaxed', 'balanced', 'fast'];
  const PERIODS = ['Morning', 'Afternoon', 'Evening'];
  const CATEGORIES = ['Accommodation', 'Food', 'Transportation', 'Attractions & Activities', 'Miscellaneous'];
  const INTERESTS = ['history', 'culture', 'food', 'nature', 'art', 'nightlife', 'shopping', 'adventure'];
  const STATUSES = ['planned', 'completed', 'cancelled'];

  class ApiError extends Error {
    constructor(status, message, errors) {
      super(message || 'Request failed');
      this.name = 'ApiError';
      this.status = status;
      this.errors = errors || [];
    }
  }

  function isMockMode() {
    return sessionStorage.getItem(MOCK_MODE_KEY) === '1';
  }

  function isForcedMockMode() {
    return sessionStorage.getItem(MOCK_FORCED_KEY) === '1';
  }

  function responseErrors(data) {
    const items = data && Array.isArray(data.detail)
      ? data.detail
      : data && Array.isArray(data.errors)
        ? data.errors
        : [];
    return items.map((item) => {
      if (!item || typeof item !== 'object') {
        return { field: '', message: String(item) };
      }
      let field = typeof item.field === 'string' ? item.field : '';
      if (!field && Array.isArray(item.loc)) {
        field = item.loc.filter((part) => part !== 'body').map(String).join('.');
      }
      const message = item.msg || item.message || 'Invalid value.';
      return { field, message: field ? field + ': ' + message : message };
    });
  }

  async function shouldUseMock() {
    if (!isMockMode()) return false;
    if (isForcedMockMode()) return true;
    const since = Number(sessionStorage.getItem(MOCK_SINCE_KEY) || 0);
    if (Date.now() - since < MOCK_REPROBE_MS) return true;
    // Periodically check if the live backend has come back online.
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), PROBE_TIMEOUT_MS);
    try {
      const res = await fetch(API_BASE_URL + '/health', { method: 'GET', signal: controller.signal });
      clearTimeout(timer);
      if (res.ok) {
        sessionStorage.removeItem(MOCK_MODE_KEY);
        sessionStorage.removeItem(MOCK_SINCE_KEY);
        return false;
      }
    } catch (_) {
      clearTimeout(timer);
    }
    sessionStorage.setItem(MOCK_SINCE_KEY, String(Date.now()));
    return true;
  }

  async function apiRequest(path, options = {}) {
    const method = (options.method || 'GET').toUpperCase();
    const body = options.body;
    const auth = options.auth !== false;
    const timeout = options.timeout || DEFAULT_TIMEOUT_MS;
    const token = localStorage.getItem(TOKEN_KEY);

    if (await shouldUseMock()) {
      return MockStorage.handle(method, path, body, auth ? token : null);
    }

    const headers = { Accept: 'application/json' };
    if (body !== undefined) headers['Content-Type'] = 'application/json';
    if (auth && token) headers.Authorization = 'Bearer ' + token;

    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), timeout);
    let response;
    try {
      response = await fetch(API_BASE_URL + path, {
        method,
        headers,
        body: body !== undefined ? JSON.stringify(body) : undefined,
        signal: controller.signal,
      });
    } catch (err) {
      clearTimeout(timer);
      if (err.name === 'AbortError') {
        throw new ApiError(504, 'The server took too long to respond. Please try again.');
      }
      sessionStorage.setItem(MOCK_MODE_KEY, '1');
      sessionStorage.setItem(MOCK_SINCE_KEY, String(Date.now()));
      return MockStorage.handle(method, path, body, auth ? token : null);
    }
    clearTimeout(timer);

    if (response.status === 204) return null;
    let data = null;
    try {
      data = await response.json();
    } catch (_) {
      data = null;
    }
    if (!response.ok) {
      const errors = responseErrors(data);
      const detail = data && typeof data.detail === 'string' ? data.detail : '';
      let message = detail || 'Request failed (' + response.status + ')';
      if (response.status === 401) {
        message = path === '/auth/login'
          ? detail || 'Invalid email or password'
          : 'Your session has expired. Please sign in again.';
      } else if (response.status === 403) {
        message = 'You do not have permission to perform this action.';
      } else if (response.status === 422) {
        message = errors.length
          ? errors.map((error) => error.message).join(' ')
          : detail || 'Some submitted information is invalid. Please review it and try again.';
      }
      throw new ApiError(response.status, message, errors);
    }
    return data;
  }

  /* ------------------------------------------------------------------ */
  /* MockStorage: localStorage-backed stand-in for the FastAPI backend   */
  /* ------------------------------------------------------------------ */

  const MockStorage = (function () {
    const USERS_KEY = 'atp_mock_users';
    const TRIPS_KEY = 'atp_mock_trips';
    const SESSIONS_KEY = 'atp_mock_sessions';
    const SEQ_KEY = 'atp_mock_seq';

    // Approximate USD -> currency multipliers. Mock only; the backend owns real rates.
    const RATES = { USD: 1, EUR: 0.92, GBP: 0.79, TRY: 34, JPY: 150 };

    const ACTIVITY_LIBRARY = {
      history: [
        { title: 'Historic Old Town Walking Tour', description: 'Explore the historic centre of {city} on foot and learn the stories behind its landmarks.', category: 'Attractions & Activities', cost: 20, free: false, location: 'Old Town' },
        { title: 'National History Museum', description: 'Discover the history of {city} through archaeological finds and permanent exhibitions.', category: 'Attractions & Activities', cost: 18, free: false, location: 'Museum District' },
        { title: 'Self-Guided Heritage Trail', description: 'Follow a free heritage trail past monuments, churches, and historic squares of {city}.', category: 'Attractions & Activities', cost: 0, free: true, location: 'City Centre' },
      ],
      culture: [
        { title: 'Local Neighbourhood Discovery', description: 'Wander through a characterful neighbourhood of {city} and see everyday local life.', category: 'Attractions & Activities', cost: 0, free: true, location: 'Historic Quarter' },
        { title: 'Traditional Performance Evening', description: 'Watch a traditional music or dance performance showcasing the culture of {city}.', category: 'Attractions & Activities', cost: 35, free: false, location: 'Cultural Centre' },
        { title: 'Free Cathedral & Main Square Visit', description: 'Visit the main square and its landmark place of worship (free entry).', category: 'Attractions & Activities', cost: 0, free: true, location: 'Main Square' },
      ],
      food: [
        { title: 'Guided Food Tasting Tour', description: 'Sample regional specialities of {city} with a local food guide.', category: 'Food', cost: 55, free: false, location: 'Food District' },
        { title: 'Local Market Visit', description: 'Browse the central market of {city} and try affordable local snacks.', category: 'Food', cost: 10, free: true, location: 'Central Market' },
        { title: 'Cooking Class', description: 'Learn to cook a classic local dish in a hands-on class.', category: 'Attractions & Activities', cost: 60, free: false, location: 'Culinary Studio' },
      ],
      nature: [
        { title: 'City Park & Gardens Stroll', description: 'Relax in the largest park in {city} with its gardens and viewpoints.', category: 'Attractions & Activities', cost: 0, free: true, location: 'City Park' },
        { title: 'Scenic Viewpoint Hike', description: 'Hike up to a panoramic viewpoint overlooking {city}.', category: 'Attractions & Activities', cost: 0, free: true, location: 'Hilltop Viewpoint' },
        { title: 'Day Trip to Nature Reserve', description: 'Take a guided excursion to a nearby nature reserve outside {city}.', category: 'Transportation', cost: 45, free: false, location: 'Nature Reserve' },
      ],
      art: [
        { title: 'Fine Arts Museum', description: 'See the most important art collection in {city}.', category: 'Attractions & Activities', cost: 20, free: false, location: 'Arts District' },
        { title: 'Street Art & Galleries Walk', description: 'Explore murals and free independent galleries around {city}.', category: 'Attractions & Activities', cost: 0, free: true, location: 'Creative Quarter' },
        { title: 'Contemporary Art Gallery', description: 'Visit a contemporary gallery featuring local and international artists.', category: 'Attractions & Activities', cost: 15, free: false, location: 'Gallery Row' },
      ],
      nightlife: [
        { title: 'Rooftop Bar Evening', description: 'Enjoy drinks with a view over {city} at sunset.', category: 'Food', cost: 30, free: false, location: 'Rooftop Terrace' },
        { title: 'Live Music Venue', description: 'Catch a live band at a popular local music venue.', category: 'Attractions & Activities', cost: 25, free: false, location: 'Entertainment District' },
        { title: 'Evening Promenade', description: 'Join locals for an evening walk along the lively promenade of {city}.', category: 'Attractions & Activities', cost: 0, free: true, location: 'Waterfront' },
      ],
      shopping: [
        { title: 'Main Shopping Street', description: 'Browse shops and boutiques on the main shopping street of {city}.', category: 'Miscellaneous', cost: 40, free: false, location: 'Shopping Street' },
        { title: 'Flea & Craft Market', description: 'Hunt for souvenirs and handmade crafts at a local market.', category: 'Miscellaneous', cost: 15, free: true, location: 'Craft Market' },
      ],
      adventure: [
        { title: 'Guided Bike Tour', description: 'Cycle around the highlights of {city} with a local guide.', category: 'Attractions & Activities', cost: 35, free: false, location: 'Bike Hub' },
        { title: 'Kayak or Boat Excursion', description: 'Get out on the water for a different perspective of {city}.', category: 'Attractions & Activities', cost: 50, free: false, location: 'Harbour' },
        { title: 'Urban Hiking Route', description: 'Follow a challenging but free urban hiking route across {city}.', category: 'Attractions & Activities', cost: 0, free: true, location: 'City Trails' },
      ],
    };

    const DINNERS = [
      { title: 'Dinner at a Traditional Restaurant', description: 'Enjoy a sit-down dinner of local cuisine in {city}.', category: 'Food', cost: 35, free: false, location: 'Restaurant District' },
      { title: 'Street Food Dinner', description: 'Eat like a local at popular street food stalls.', category: 'Food', cost: 12, free: true, location: 'Night Market' },
    ];

    const THEME_LABELS = {
      history: 'History & Heritage', culture: 'Local Culture', food: 'Food & Flavours', nature: 'Parks & Nature',
      art: 'Art & Design', nightlife: 'Evenings Out', shopping: 'Markets & Shopping', adventure: 'Active Adventures',
    };

    const PACE_PERIODS = {
      relaxed: ['Morning', 'Evening'],
      balanced: ['Morning', 'Afternoon', 'Evening'],
      fast: ['Morning', 'Morning', 'Afternoon', 'Evening'],
    };

    function read(key, fallback) {
      try {
        const raw = localStorage.getItem(key);
        return raw ? JSON.parse(raw) : fallback;
      } catch (_) {
        return fallback;
      }
    }
    function write(key, value) {
      localStorage.setItem(key, JSON.stringify(value));
    }
    function nextId(name) {
      const seq = read(SEQ_KEY, {});
      seq[name] = (seq[name] || 0) + 1;
      write(SEQ_KEY, seq);
      return seq[name];
    }
    function nowIso() {
      return new Date().toISOString().replace(/\.\d{3}Z$/, 'Z');
    }
    function delay(ms) {
      return new Promise((resolve) => setTimeout(resolve, ms));
    }
    // Non-cryptographic hash: the mock never stores plaintext passwords.
    function mockHash(text) {
      let h = 2166136261;
      for (let i = 0; i < text.length; i++) {
        h ^= text.charCodeAt(i);
        h = Math.imul(h, 16777619);
      }
      return 'mock$' + (h >>> 0).toString(16);
    }
    function publicUser(u) {
      const { password_hash, ...rest } = u;
      return { ...rest };
    }
    function validationError(field, message) {
      return new ApiError(422, 'Validation failed', [{ field, message }]);
    }

    function ensureSeed() {
      const users = read(USERS_KEY, null);
      if (users) return;
      const ts = nowIso();
      write(USERS_KEY, [{
        id: nextId('user'),
        name: 'Alex Morgan',
        email: 'traveler@example.com',
        password_hash: mockHash('password123'),
        default_currency: 'USD',
        default_interests: ['history', 'food'],
        created_at: ts,
        updated_at: ts,
      }]);
      write(TRIPS_KEY, []);
      write(SESSIONS_KEY, {});
    }

    function currentUser(token) {
      if (!token) throw new ApiError(401, 'Not authenticated');
      const sessions = read(SESSIONS_KEY, {});
      const userId = sessions[token];
      const user = read(USERS_KEY, []).find((u) => u.id === userId);
      if (!user) throw new ApiError(401, 'Session expired. Please sign in again.');
      return user;
    }

    function createSession(user) {
      const token = 'mock.' + user.id + '.' + Math.random().toString(36).slice(2);
      const sessions = read(SESSIONS_KEY, {});
      sessions[token] = user.id;
      write(SESSIONS_KEY, sessions);
      return { token, token_type: 'bearer', user: publicUser(user) };
    }

    /* ---------------- validation ---------------- */

    function isEmail(v) {
      return typeof v === 'string' && /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(v);
    }
    function isIsoDate(v) {
      return typeof v === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(v) && !isNaN(Date.parse(v + 'T00:00:00Z'));
    }
    function daysBetween(start, end) {
      return Math.round((Date.parse(end + 'T00:00:00Z') - Date.parse(start + 'T00:00:00Z')) / 86400000);
    }
    function addDays(iso, n) {
      const d = new Date(iso + 'T00:00:00Z');
      d.setUTCDate(d.getUTCDate() + n);
      return d.toISOString().slice(0, 10);
    }
    function todayIso() {
      const d = new Date();
      return new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
    }

    function validateTripRequest(r) {
      if (!r || typeof r !== 'object') throw new ApiError(400, 'Malformed request');
      const destination = typeof r.destination === 'string' ? r.destination.trim() : '';
      if (destination.length < 2 || destination.length > 100) throw validationError('destination', 'Destination must be 2-100 characters');
      if (!isIsoDate(r.start_date)) throw validationError('start_date', 'Invalid start date');
      if (!isIsoDate(r.end_date)) throw validationError('end_date', 'Invalid end date');
      if (r.start_date < todayIso()) throw validationError('start_date', 'Start date cannot be in the past');
      const duration = daysBetween(r.start_date, r.end_date) + 1;
      if (duration < 1) throw validationError('end_date', 'End date must be on or after start date');
      if (duration > 30) throw validationError('end_date', 'Trips can be at most 30 days long');
      const travelers = Number(r.travelers_count);
      if (!Number.isInteger(travelers) || travelers < 1 || travelers > 30) throw validationError('travelers_count', 'Travelers must be between 1 and 30');
      const budget = Number(r.budget_total);
      if (!(budget > 0) || budget > 10000000) throw validationError('budget_total', 'Budget must be greater than 0');
      if (!CURRENCIES.includes(r.currency)) throw validationError('currency', 'Unsupported currency');
      const pace = r.pace || 'balanced';
      if (!PACES.includes(pace)) throw validationError('pace', 'Unsupported pace');
      const interests = Array.isArray(r.interests) ? [...new Set(r.interests)] : [];
      if (interests.some((i) => !INTERESTS.includes(i))) throw validationError('interests', 'Unsupported interest');
      const notes = typeof r.notes === 'string' ? r.notes.trim() : '';
      if (notes.length > 1000) throw validationError('notes', 'Notes must be at most 1000 characters');
      const prompt = typeof r.prompt === 'string' ? r.prompt.trim() : '';
      if (prompt.length > 1000) throw validationError('prompt', 'Prompt must be at most 1000 characters');
      return {
        destination, start_date: r.start_date, end_date: r.end_date, duration_days: duration,
        travelers_count: travelers, budget_total: budget, currency: r.currency, pace, interests, notes,
      };
    }

    /* ---------------- itinerary + budget ---------------- */

    function minorUnit(currency) {
      return currency === 'JPY' ? 1 : 100;
    }
    function toMinor(amount, currency) {
      return Math.round(amount * minorUnit(currency));
    }
    function fromMinor(minor, currency) {
      return minor / minorUnit(currency);
    }

    function buildDays(req, lowerCost) {
      const city = req.destination.split(',')[0].trim();
      const rate = RATES[req.currency];
      const interests = req.interests.length ? req.interests : ['history', 'culture', 'food', 'nature'];
      const used = {};
      const days = [];

      function pick(interest) {
        let pool = ACTIVITY_LIBRARY[interest];
        if (lowerCost) pool = pool.filter((a) => a.free).length ? pool.filter((a) => a.free) : pool;
        used[interest] = (used[interest] || 0) + 1;
        return pool[(used[interest] - 1) % pool.length];
      }
      function toActivity(item, period, sortOrder) {
        return {
          period,
          title: item.title,
          description: item.description.replace(/\{city\}/g, city),
          category: item.category,
          cost: fromMinor(toMinor(item.cost * rate * req.travelers_count, req.currency), req.currency),
          location: item.location,
          sort_order: sortOrder,
        };
      }

      for (let n = 1; n <= req.duration_days; n++) {
        const theme = interests[(n - 1) % interests.length];
        const activities = PACE_PERIODS[req.pace].map((period, idx) => {
          if (period === 'Evening') {
            const dinner = lowerCost ? DINNERS[1] : DINNERS[(n + 1) % 2 === 0 ? 0 : 1];
            return toActivity(dinner, period, idx);
          }
          const interest = idx === 0 ? theme : interests[(n + idx) % interests.length];
          return toActivity(pick(interest), period, idx);
        });
        days.push({
          day_number: n,
          date: addDays(req.start_date, n - 1),
          title: n === 1 ? 'Arrival & ' + THEME_LABELS[theme] : THEME_LABELS[theme],
          activities,
        });
      }
      return days;
    }

    // Mirrors the backend budget calculator (Stage 5) closely enough for demo purposes.
    function calculateBudget(trip) {
      const c = trip.currency;
      const rate = RATES[c];
      const lower = !!trip.is_lower_cost_variant;
      const travelers = trip.travelers_count;
      const days = trip.duration_days;
      const rooms = Math.ceil(travelers / 2);
      const nights = Math.max(days - 1, 1);

      const activityMinor = {};
      CATEGORIES.forEach((cat) => (activityMinor[cat] = 0));
      trip.days.forEach((d) => d.activities.forEach((a) => (activityMinor[a.category] += toMinor(a.cost, c))));

      const minor = {
        Accommodation: toMinor(70 * rate * rooms * nights * (lower ? 0.6 : 1), c) + activityMinor.Accommodation,
        Food: toMinor(25 * rate * travelers * days * (lower ? 0.8 : 1), c) + activityMinor.Food,
        Transportation: toMinor(8 * rate * travelers * days * (lower ? 0.5 : 1), c) + activityMinor.Transportation,
        'Attractions & Activities': activityMinor['Attractions & Activities'],
      };
      const subtotal = minor.Accommodation + minor.Food + minor.Transportation + minor['Attractions & Activities'];
      minor.Miscellaneous = Math.round(subtotal * 0.07) + activityMinor.Miscellaneous;

      const totalMinor = CATEGORIES.reduce((sum, cat) => sum + minor[cat], 0);
      const budgetMinor = toMinor(trip.budget_total, c);
      trip.budget_breakdown = CATEGORIES.map((cat) => ({ category: cat, estimated_amount: fromMinor(minor[cat], c) }));
      trip.estimated_total = fromMinor(totalMinor, c);
      trip.remaining_budget = fromMinor(budgetMinor - totalMinor, c);
      trip.over_budget = totalMinor > budgetMinor;
      trip.consumption_percentage = Math.round((totalMinor / budgetMinor) * 1000) / 10;
      trip.budget_metadata = {
        currency: c,
        is_estimate: true,
        includes_flights: false,
        includes_accommodation: true,
        cost_basis: 'regional_fallback',
        cost_profile: 'Standard baseline',
        exchange_rate: null,
        exchange_rate_timestamp: null,
        notes: 'Estimated budget. Excludes international flights and travel insurance.',
      };
      return trip;
    }

    function generateTrip(req, lowerCost, parentId) {
      const trip = {
        id: null,
        ...req,
        status: 'planned',
        is_lower_cost_variant: !!lowerCost,
        parent_trip_id: parentId || null,
        days: buildDays(req, lowerCost),
        created_at: null,
        updated_at: null,
      };
      return calculateBudget(trip);
    }

    function summary(trip) {
      const { days, ...rest } = trip;
      return rest;
    }

    function sortTrips(trips) {
      const today = todayIso();
      const upcoming = trips.filter((t) => t.end_date >= today).sort((a, b) => a.start_date.localeCompare(b.start_date));
      const past = trips.filter((t) => t.end_date < today).sort((a, b) => b.start_date.localeCompare(a.start_date));
      return upcoming.concat(past);
    }

    function findOwnedTrip(user, id) {
      const trip = read(TRIPS_KEY, []).find((t) => t.id === id && t.user_id === user.id);
      if (!trip) throw new ApiError(404, 'Trip not found');
      return trip;
    }

    function stripOwner(trip) {
      const { user_id, ...rest } = trip;
      return rest;
    }

    function sanitizeDays(days, duration, startDate) {
      if (!Array.isArray(days) || days.length !== duration) throw validationError('days', 'Number of days must match trip duration');
      return days.map((d, i) => {
        if (!Array.isArray(d.activities) || !d.activities.length) throw validationError('days', 'Each day needs at least one activity');
        return {
          day_number: i + 1,
          date: addDays(startDate, i),
          title: String(d.title || 'Day ' + (i + 1)).slice(0, 150),
          activities: d.activities.map((a, j) => {
            if (!PERIODS.includes(a.period)) throw validationError('period', 'Invalid period');
            if (!CATEGORIES.includes(a.category)) throw validationError('category', 'Invalid category');
            const cost = Number(a.cost);
            if (!(cost >= 0)) throw validationError('cost', 'Cost must be zero or positive');
            return {
              period: a.period,
              title: String(a.title || '').slice(0, 150),
              description: String(a.description || '').slice(0, 1000),
              category: a.category,
              cost,
              location: String(a.location || '').slice(0, 200),
              sort_order: j,
            };
          }),
        };
      });
    }

    /* ---------------- router ---------------- */

    async function handle(method, path, body, token) {
      ensureSeed();
      const isAi = path.startsWith('/itineraries');
      await delay(isAi ? 1200 : 250);

      const shareResult = handleShare(method, path, token);
      if (shareResult !== undefined) return shareResult;

      const weatherMatch = path.match(/^\/trips\/(\d+)\/weather$/);
      if (weatherMatch && method === 'GET') {
        const user = currentUser(token);
        findOwnedTrip(user, Number(weatherMatch[1]));
        return {
          available: false,
          reason: 'Live weather is available when connected to the backend.',
          is_estimate: true,
        };
      }

      const tripMatch = path.match(/^\/trips\/(\d+)$/);
      const route = method + ' ' + (tripMatch ? '/trips/:id' : path);

      switch (route) {
        case 'GET /health':
          return { status: 'ok' };

        case 'POST /auth/register': {
          const name = String((body && body.name) || '').trim();
          const email = String((body && body.email) || '').trim().toLowerCase();
          const password = String((body && body.password) || '');
          if (!name || name.length > 100) throw validationError('name', 'Name is required');
          if (!isEmail(email)) throw validationError('email', 'Enter a valid email address');
          if (password.length < 6 || password.length > 128) throw validationError('password', 'Password must be at least 6 characters');
          const users = read(USERS_KEY, []);
          if (users.some((u) => u.email === email)) throw new ApiError(409, 'An account with this email already exists');
          const ts = nowIso();
          const user = {
            id: nextId('user'), name, email, password_hash: mockHash(password),
            default_currency: 'USD', default_interests: [], created_at: ts, updated_at: ts,
          };
          users.push(user);
          write(USERS_KEY, users);
          return createSession(user);
        }

        case 'POST /auth/login': {
          const email = String((body && body.email) || '').trim().toLowerCase();
          const password = String((body && body.password) || '');
          const user = read(USERS_KEY, []).find((u) => u.email === email);
          if (!user || user.password_hash !== mockHash(password)) throw new ApiError(401, 'Invalid email or password');
          return createSession(user);
        }

        case 'GET /auth/me':
        case 'GET /users/me':
          return publicUser(currentUser(token));

        case 'PUT /users/me': {
          const user = currentUser(token);
          const users = read(USERS_KEY, []);
          const idx = users.findIndex((u) => u.id === user.id);
          const updated = { ...users[idx] };
          if (body.name !== undefined) {
            const name = String(body.name).trim();
            if (!name || name.length > 100) throw validationError('name', 'Name is required');
            updated.name = name;
          }
          if (body.email !== undefined) {
            const email = String(body.email).trim().toLowerCase();
            if (!isEmail(email)) throw validationError('email', 'Enter a valid email address');
            if (users.some((u) => u.email === email && u.id !== user.id)) throw new ApiError(409, 'This email is already in use');
            updated.email = email;
          }
          if (body.default_currency !== undefined) {
            if (!CURRENCIES.includes(body.default_currency)) throw validationError('default_currency', 'Unsupported currency');
            updated.default_currency = body.default_currency;
          }
          if (body.default_interests !== undefined) {
            if (!Array.isArray(body.default_interests) || body.default_interests.some((i) => !INTERESTS.includes(i))) {
              throw validationError('default_interests', 'Unsupported interest');
            }
            updated.default_interests = [...new Set(body.default_interests)];
          }
          updated.updated_at = nowIso();
          users[idx] = updated;
          write(USERS_KEY, users);
          return publicUser(updated);
        }

        case 'GET /trips': {
          const user = currentUser(token);
          const trips = read(TRIPS_KEY, []).filter((t) => t.user_id === user.id).map(stripOwner);
          return sortTrips(trips).map(summary);
        }

        case 'POST /trips': {
          const user = currentUser(token);
          const req = validateTripRequest(body);
          const ts = nowIso();
          const trip = calculateBudget({
            id: nextId('trip'),
            ...req,
            status: STATUSES.includes(body.status) ? body.status : 'planned',
            is_lower_cost_variant: !!body.is_lower_cost_variant,
            parent_trip_id: body.parent_trip_id || null,
            days: sanitizeDays(body.days, req.duration_days, req.start_date),
            created_at: ts,
            updated_at: ts,
          });
          const trips = read(TRIPS_KEY, []);
          trips.push({ ...trip, user_id: user.id });
          write(TRIPS_KEY, trips);
          return trip;
        }

        case 'GET /trips/:id': {
          const user = currentUser(token);
          return stripOwner(findOwnedTrip(user, Number(tripMatch[1])));
        }

        case 'PUT /trips/:id': {
          const user = currentUser(token);
          const existing = findOwnedTrip(user, Number(tripMatch[1]));
          const merged = { ...existing };
          ['destination', 'start_date', 'end_date', 'travelers_count', 'budget_total', 'currency', 'pace', 'interests', 'notes'].forEach((f) => {
            if (body[f] !== undefined) merged[f] = body[f];
          });
          const req = validateTripRequestForUpdate(merged, existing);
          if (body.status !== undefined) {
            if (!STATUSES.includes(body.status)) throw validationError('status', 'Invalid status');
            merged.status = body.status;
          }
          let days = body.days !== undefined ? body.days : existing.days;
          if (body.days === undefined && req.duration_days !== existing.duration_days) {
            throw validationError('days', 'Trip length changed; please regenerate the itinerary');
          }
          if (req.currency !== existing.currency) {
            const factor = RATES[req.currency] / RATES[existing.currency];
            if (body.days === undefined) {
              days = days.map((d) => ({
                ...d,
                activities: d.activities.map((a) => ({
                  ...a,
                  cost: fromMinor(toMinor(Number(a.cost || 0) * factor, req.currency), req.currency),
                })),
              }));
            }
            if (body.budget_total === undefined) {
              const minBudget = fromMinor(1, req.currency);
              req.budget_total = Math.max(
                fromMinor(toMinor(existing.budget_total * factor, req.currency), req.currency),
                minBudget
              );
            }
          }
          const updated = calculateBudget({
            ...merged,
            ...req,
            days: sanitizeDays(days, req.duration_days, req.start_date),
            updated_at: nowIso(),
          });
          const trips = read(TRIPS_KEY, []);
          const idx = trips.findIndex((t) => t.id === existing.id);
          trips[idx] = updated;
          write(TRIPS_KEY, trips);
          return stripOwner(updated);
        }

        case 'DELETE /trips/:id': {
          const user = currentUser(token);
          const existing = findOwnedTrip(user, Number(tripMatch[1]));
          write(TRIPS_KEY, read(TRIPS_KEY, []).filter((t) => t.id !== existing.id));
          return null;
        }

        case 'POST /itineraries/generate': {
          currentUser(token);
          return generateTrip(validateTripRequest(body), false);
        }

        case 'POST /itineraries/alternatives': {
          const user = currentUser(token);
          let source;
          if (body && body.trip_id) source = stripOwner(findOwnedTrip(user, Number(body.trip_id)));
          else if (body && body.trip) source = body.trip;
          else throw validationError('trip_id', 'trip_id or trip is required');
          const req = validateTripRequestForUpdate(source, source);
          const alt = generateTrip(req, true, source.id || null);
          if (alt.estimated_total >= source.estimated_total) {
            throw new ApiError(502, 'Could not find a cheaper alternative for this trip');
          }
          return alt;
        }

        default:
          throw new ApiError(404, 'Not found');
      }
    }

    // Read-only share links (Issue #37). Returns undefined when the path is not a share route.
    function handleShare(method, path, token) {
      const SHARES_KEY = 'atp_mock_shares';
      const manage = path.match(/^\/trips\/(\d+)\/share$/);
      const shared = path.match(/^\/shared\/([A-Za-z0-9_-]+)$/);
      if (!manage && !shared) return undefined;

      const shares = read(SHARES_KEY, {});
      if (shared) {
        if (method !== 'GET') throw new ApiError(405, 'Method not allowed');
        const tripId = shares[shared[1]];
        const trip = read(TRIPS_KEY, []).find((t) => t.id === tripId);
        if (!trip) throw new ApiError(404, 'Shared trip not found');
        return { ...stripOwner(trip), id: null, parent_trip_id: null, read_only: true };
      }

      const user = currentUser(token);
      const trip = findOwnedTrip(user, Number(manage[1]));
      const existing = Object.keys(shares).find((k) => shares[k] === trip.id);
      if (method === 'POST') {
        if (existing) delete shares[existing];
        const bytes = crypto.getRandomValues(new Uint8Array(32));
        const newToken = btoa(String.fromCharCode(...bytes)).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
        shares[newToken] = trip.id;
        write(SHARES_KEY, shares);
        return { token: newToken, permission: 'view', created_at: nowIso() };
      }
      if (method === 'GET') {
        return existing ? { shared: true, permission: 'view', created_at: null } : { shared: false };
      }
      if (method === 'DELETE') {
        if (existing) delete shares[existing];
        write(SHARES_KEY, shares);
        return null;
      }
      throw new ApiError(405, 'Method not allowed');
    }

    // Saved trips may have start dates in the past; skip that check when updating.
    function validateTripRequestForUpdate(trip, existing) {
      const copy = { ...trip };
      const today = todayIso();
      if (copy.start_date < today && copy.start_date === existing.start_date) {
        const shifted = { ...copy, start_date: today, end_date: addDays(today, daysBetween(copy.start_date, copy.end_date)) };
        const res = validateTripRequest(shifted);
        return { ...res, start_date: copy.start_date, end_date: copy.end_date };
      }
      return validateTripRequest(copy);
    }

    return { handle };
  })();

  /* ------------------------------------------------------------------ */
  /* Public API                                                          */
  /* ------------------------------------------------------------------ */

  const API = {
    ApiError,
    isMockMode,
    constants: { CURRENCIES, PACES, PERIODS, CATEGORIES, INTERESTS, STATUSES },
    health: () => apiRequest('/health', { auth: false }),
    auth: {
      register: (data) => apiRequest('/auth/register', { method: 'POST', body: data, auth: false }),
      login: (data) => apiRequest('/auth/login', { method: 'POST', body: data, auth: false }),
      me: () => apiRequest('/auth/me'),
    },
    users: {
      getProfile: () => apiRequest('/users/me'),
      updateProfile: (data) => apiRequest('/users/me', { method: 'PUT', body: data }),
    },
    trips: {
      list: () => apiRequest('/trips'),
      get: (id) => apiRequest('/trips/' + encodeURIComponent(id)),
      create: (trip) => apiRequest('/trips', { method: 'POST', body: trip }),
      update: (id, data) => apiRequest('/trips/' + encodeURIComponent(id), { method: 'PUT', body: data }),
      remove: (id) => apiRequest('/trips/' + encodeURIComponent(id), { method: 'DELETE' }),
      weather: (id) => apiRequest('/trips/' + encodeURIComponent(id) + '/weather', { timeout: 30000 }),
      share: (id) => apiRequest('/trips/' + encodeURIComponent(id) + '/share', { method: 'POST' }),
      shareStatus: (id) => apiRequest('/trips/' + encodeURIComponent(id) + '/share'),
      unshare: (id) => apiRequest('/trips/' + encodeURIComponent(id) + '/share', { method: 'DELETE' }),
    },
    shared: {
      get: (token) => apiRequest('/shared/' + encodeURIComponent(token), { auth: false }),
    },
    itineraries: {
      generate: (request) => apiRequest('/itineraries/generate', { method: 'POST', body: request, timeout: LLM_TIMEOUT_MS }),
      alternatives: (payload) => apiRequest('/itineraries/alternatives', { method: 'POST', body: payload, timeout: LLM_TIMEOUT_MS }),
    },
    admin: {
      stats: () => apiRequest('/admin/stats'),
      users: () => apiRequest('/admin/users'),
      setRole: (id, isAdmin) => apiRequest('/admin/users/' + encodeURIComponent(id) + '/role', { method: 'PATCH', body: { is_admin: isAdmin } }),
      trips: () => apiRequest('/admin/trips'),
      deleteTrip: (id) => apiRequest('/admin/trips/' + encodeURIComponent(id), { method: 'DELETE' }),
    },
    storageKeys: { TOKEN_KEY, USER_KEY },
  };

  global.API = API;
})(window);
