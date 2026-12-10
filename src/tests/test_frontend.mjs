import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import vm from 'node:vm';
import { webcrypto } from 'node:crypto';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const FRONTEND_JS = path.resolve(__dirname, '..', 'frontend', 'js');

function makeStorage() {
  const store = new Map();
  return {
    getItem: (k) => (store.has(k) ? store.get(k) : null),
    setItem: (k, v) => store.set(k, String(v)),
    removeItem: (k) => store.delete(k),
    clear: () => store.clear(),
  };
}

function loadFrontendRuntime(search = '?mock=1') {
  const localStorage = makeStorage();
  const sessionStorage = makeStorage();
  const documentListeners = {};
  const fakeWindow = {
    location: {
      pathname: '/pages/itinerary.html',
      search,
      href: 'http://127.0.0.1:5500/pages/itinerary.html' + search,
      replace: () => {},
    },
  };
  const fakeDocument = {
    addEventListener: (event, fn) => {
      documentListeners[event] = fn;
    },
    querySelectorAll: () => [],
    getElementById: () => null,
    createElement: (tag) => {
      const el = {
        tagName: tag.toUpperCase(),
        children: [],
        attributes: {},
        className: '',
        textContent: '',
        classList: {
          _set: new Set(),
          toggle(cls, force) {
            if (force) this._set.add(cls);
            else this._set.delete(cls);
          },
          contains(cls) {
            return this._set.has(cls);
          },
        },
        setAttribute(k, v) {
          this.attributes[k] = String(v);
        },
        removeAttribute(k) {
          delete this.attributes[k];
        },
        getAttribute(k) {
          return this.attributes[k] ?? null;
        },
        append(...nodes) {
          this.children.push(...nodes);
        },
        appendChild(node) {
          this.children.push(node);
          return node;
        },
      };
      return el;
    },
  };

  const context = vm.createContext({
    window: fakeWindow,
    document: fakeDocument,
    localStorage,
    sessionStorage,
    URLSearchParams,
    URL,
    Intl,
    Date,
    Math,
    JSON,
    Number,
    String,
    Array,
    Object,
    Set,
    Error,
    Promise,
    setTimeout,
    clearTimeout,
    AbortController,
    crypto: webcrypto,
    btoa: (str) => Buffer.from(str, 'binary').toString('base64'),
    fetch: async () => {
      throw new Error('network disabled in unit test');
    },
  });

  for (const file of ['api.js', 'auth.js']) {
    const code = fs.readFileSync(path.join(FRONTEND_JS, file), 'utf8');
    vm.runInContext(code, context, { filename: file });
  }

  return {
    API: fakeWindow.API,
    Auth: fakeWindow.Auth,
    localStorage,
    sessionStorage,
    createElement: fakeDocument.createElement,
  };
}

test('Auth.escapeHtml neutralizes HTML special characters', () => {
  const { Auth } = loadFrontendRuntime();
  assert.equal(
    Auth.escapeHtml('<script>alert("xss\'&")</script>'),
    '&lt;script&gt;alert(&quot;xss&#39;&amp;&quot;)&lt;/script&gt;'
  );
  assert.equal(Auth.escapeHtml(null), '');
});

test('Auth.formatMoney formats JPY with 0 decimals and USD/EUR/TRY with 2', () => {
  const { Auth } = loadFrontendRuntime();
  const jpy = Auth.formatMoney(150000, 'JPY');
  assert.match(jpy, /150,000/);
  assert.doesNotMatch(jpy, /\.\d+/);
  assert.match(Auth.formatMoney(1234.5, 'EUR'), /1,234\.50/);
  assert.match(Auth.formatMoney(50, 'TRY'), /50\.00/);
});

test('Auth.setFieldError toggles is-invalid and aria-invalid', () => {
  const { Auth, createElement } = loadFrontendRuntime();
  const input = createElement('input');
  const errorEl = createElement('div');

  Auth.setFieldError(input, errorEl, 'Required field');
  assert.equal(errorEl.textContent, 'Required field');
  assert.equal(input.classList.contains('is-invalid'), true);
  assert.equal(input.getAttribute('aria-invalid'), 'true');

  Auth.setFieldError(input, errorEl, '');
  assert.equal(errorEl.textContent, '');
  assert.equal(input.classList.contains('is-invalid'), false);
  assert.equal(input.getAttribute('aria-invalid'), null);
});

test('Auth.renderInterestChips renders all contract interests', () => {
  const { API, Auth, createElement } = loadFrontendRuntime();
  const box = createElement('fieldset');
  Auth.renderInterestChips(box, 'edit-interests');
  assert.equal(box.children.length, API.constants.INTERESTS.length);
});

test('API MockStorage covers generate, save, currency switch, alternatives, weather, and share', async () => {
  const { API, Auth } = loadFrontendRuntime('?mock=1');
  assert.equal(API.isMockMode(), true);

  const auth = await API.auth.register({
    name: 'Test Traveler',
    email: 'test@example.com',
    password: 'password123',
  });
  Auth.setSession(auth.token, auth.user);

  const future = new Date(Date.now() + 20 * 86400000).toISOString().slice(0, 10);
  const nextDay = new Date(Date.now() + 21 * 86400000).toISOString().slice(0, 10);
  const generated = await API.itineraries.generate({
    destination: 'Rome, Italy',
    start_date: future,
    end_date: nextDay,
    travelers_count: 2,
    budget_total: 1500,
    currency: 'EUR',
    pace: 'balanced',
    interests: ['history', 'food'],
    notes: 'Walking tours',
    prompt: 'Sunset view',
  });
  assert.equal(generated.id, null);
  assert.equal(generated.budget_breakdown.length, 5);

  const saved = await API.trips.create(generated);
  assert.ok(saved.id);

  // Currency switch without explicit budget_total scales budget and activities to JPY
  const converted = await API.trips.update(saved.id, { currency: 'JPY', pace: 'fast' });
  assert.equal(converted.currency, 'JPY');
  assert.equal(converted.pace, 'fast');
  assert.notEqual(converted.budget_total, saved.budget_total);

  const alt = await API.itineraries.alternatives({ trip_id: saved.id });
  assert.equal(alt.is_lower_cost_variant, true);
  assert.ok(alt.estimated_total < converted.estimated_total);

  const weather = await API.trips.weather(saved.id);
  assert.equal(weather.available, false);

  const share = await API.trips.share(saved.id);
  assert.ok(share.token);
  const sharedView = await API.shared.get(share.token);
  assert.equal(sharedView.read_only, true);
  assert.equal(sharedView.id, null);

  await API.trips.unshare(saved.id);
  await assert.rejects(() => API.shared.get(share.token), (err) => err.status === 404);
});
