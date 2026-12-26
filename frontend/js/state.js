const FOCUS_KEY = "faFocusPerson";
const listeners = [];

export function escapeHtml(value) {
  const div = document.createElement("div");
  div.textContent = value == null ? "" : String(value);
  return div.innerHTML;
}

// The person last opened on the Budget page, remembered per browser.
export function getFocusPerson() {
  try {
    const raw = localStorage.getItem(FOCUS_KEY);
    return raw ? parseInt(raw, 10) : null;
  } catch {
    return null;
  }
}

export function setFocusPerson(id) {
  try {
    localStorage.setItem(FOCUS_KEY, String(id));
  } catch {
    /* storage unavailable: nothing to remember */
  }
}

export function onChange(callback) {
  listeners.push(callback);
}

// The household state from the server, shared by every page. Any change
// clears it, so the next page drawn reads fresh figures. It also expires
// after a minute in case something changed elsewhere (a sync, another phone).
const STATE_TTL_MS = 60 * 1000;
let cached = null;

export function sharedState(key, load) {
  const fresh = cached && cached.key === key && Date.now() - cached.at < STATE_TTL_MS;
  if (!fresh) {
    const promise = load().catch((err) => {
      cached = null;
      throw err;
    });
    cached = { key, at: Date.now(), promise };
  }
  return cached.promise;
}

export function notifyChange() {
  cached = null;
  listeners.forEach((callback) => callback());
}
