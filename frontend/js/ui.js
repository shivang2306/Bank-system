// Small DOM + formatting helpers shared by every page.
// Rule: API text is only ever inserted with textContent / text nodes (see el()).

// ---------- DOM helpers ----------
export function escapeHtml(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
}

function appendChildren(node, children) {
  for (const child of children.flat(Infinity)) {
    if (child === null || child === undefined || child === false) continue;
    node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
}

/** el("div", { class: "x", onclick: fn }, "text", childNode). Strings become text nodes. */
export function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs || {})) {
    if (value === null || value === undefined || value === false) continue;
    if (key === "class") node.className = value;
    else if (key === "text") node.textContent = value;
    else if (key === "dataset") Object.assign(node.dataset, value);
    else if (key === "style" && typeof value === "object") Object.assign(node.style, value);
    else if (key.startsWith("on") && typeof value === "function") node.addEventListener(key.slice(2), value);
    else node.setAttribute(key, value === true ? "" : String(value));
  }
  appendChildren(node, children);
  return node;
}

export function clear(node) {
  while (node.firstChild) node.removeChild(node.firstChild);
  return node;
}

let idCounter = 0;
export const uid = (prefix = "f") => `${prefix}-${++idCounter}`;

/** A labelled form control: returns { wrap, control }. */
export function field(label, control, hint) {
  if (!control.id) control.id = uid();
  const wrap = el("div", { class: "field" },
    el("label", { for: control.id }, label), control,
    hint ? el("small", { class: "hint" }, hint) : null);
  return { wrap, control };
}

export function selectEl(options, selected, attrs = {}) {
  const select = el("select", attrs);
  for (const opt of options) {
    const o = el("option", { value: opt.value }, opt.label);
    if (String(opt.value) === String(selected)) o.selected = true;
    select.append(o);
  }
  return select;
}

export function pageHeader(title, subtitle, ...actions) {
  return el("div", { class: "page-header" },
    el("div", {}, el("h1", {}, title), subtitle ? el("p", { class: "lead" }, subtitle) : null),
    actions.length ? el("div", { class: "page-actions" }, ...actions) : null);
}

export function badge(text, tone = "neutral") {
  return el("span", { class: `badge badge-${tone}` }, text);
}

export function spinner(size = "") {
  return el("span", { class: `spinner ${size}`, role: "presentation", "aria-hidden": "true" });
}

export function loadingBlock(message = "Loading…") {
  return el("div", { class: "loading-block", role: "status" }, spinner("lg"), el("span", {}, message));
}

export function emptyState(message) {
  return el("div", { class: "empty" }, message);
}

export function errorCard(message, onRetry) {
  return el("div", { class: "card error-card", role: "alert" },
    el("h2", {}, "Something went wrong"),
    el("p", {}, message),
    onRetry ? el("button", { class: "btn", type: "button", onclick: onRetry }, "Try again") : null);
}

/** Table from column definitions. render(row) may return a string or a Node. */
export function dataTable(columns, rows, { empty = "Nothing to show.", caption } = {}) {
  if (!rows.length) return emptyState(empty);
  const thead = el("thead", {}, el("tr", {},
    columns.map((c) => el("th", { scope: "col", class: c.align === "right" ? "num" : "" }, c.header))));
  const tbody = el("tbody", {}, rows.map((row) => el("tr", {},
    columns.map((c) => {
      const content = c.render ? c.render(row) : row[c.key];
      return el("td", { class: [c.align === "right" ? "num" : "", c.class || ""].join(" ").trim() }, content);
    }))));
  const table = el("table", { class: "data" }, caption ? el("caption", { class: "sr-only" }, caption) : null, thead, tbody);
  return el("div", { class: "table-wrap" }, table);
}

// ---------- toasts ----------
export function toast(message, type = "info", ms = 5500) {
  const stack = document.getElementById("toasts");
  if (!stack) return;
  const node = el("div", { class: `toast toast-${type}`, role: type === "error" ? "alert" : "status" },
    el("span", { class: "toast-text" }, message),
    el("button", { class: "toast-close", type: "button", "aria-label": "Dismiss", onclick: () => node.remove() }, "×"));
  stack.append(node);
  if (ms > 0) setTimeout(() => node.remove(), ms);
}

// ---------- loading state ----------
/** Disable `buttons` while fn runs; shows a spinner on the first one. Errors become toasts. */
export async function withLoading(buttons, fn, { onError } = {}) {
  const list = (Array.isArray(buttons) ? buttons : [buttons]).filter(Boolean);
  list.forEach((b) => { b.disabled = true; b.setAttribute("aria-busy", "true"); });
  if (list[0]) list[0].classList.add("is-loading");
  try {
    return await fn();
  } catch (err) {
    if (onError) onError(err);
    else toast(err && err.message ? err.message : "Unexpected error", "error");
    return undefined;
  } finally {
    list.forEach((b) => { b.disabled = false; b.removeAttribute("aria-busy"); });
    if (list[0]) list[0].classList.remove("is-loading");
  }
}

/** Enable/disable every button and input inside a container (used while a long run is active). */
export function setBusy(container, busy) {
  container.querySelectorAll("button, input, select").forEach((n) => { n.disabled = busy; });
  container.classList.toggle("is-busy", busy);
}

// ---------- money (always strings; arithmetic in integer cents) ----------
const MONEY_RE = /^(-?)(\d+)(?:\.(\d{1,2}))?$/;

export function toCents(value) {
  const m = MONEY_RE.exec(String(value ?? "").trim());
  if (!m) throw new Error(`Not a money value: ${value}`);
  const cents = BigInt(m[2]) * 100n + BigInt((m[3] || "").padEnd(2, "0") || "0");
  return m[1] === "-" ? -cents : cents;
}

export function fromCents(cents) {
  const negative = cents < 0n;
  const abs = negative ? -cents : cents;
  const whole = abs / 100n;
  const frac = (abs % 100n).toString().padStart(2, "0");
  return `${negative ? "-" : ""}${whole}.${frac}`;
}

export const addMoney = (a, b) => fromCents(toCents(a) + toCents(b));
export const subMoney = (a, b) => fromCents(toCents(a) - toCents(b));
export const sumMoney = (list) => fromCents(list.reduce((acc, v) => acc + toCents(v), 0n));
export const isZeroMoney = (value) => toCents(value) === 0n;
export const sameMoney = (a, b) => toCents(a) === toCents(b);

/** "12345.5" -> "12,345.50" (display only; the value stays a string). */
export function formatMoney(value) {
  if (value === null || value === undefined || value === "") return "–";
  let text;
  try { text = fromCents(toCents(value)); } catch (err) { return String(value); }
  const negative = text.startsWith("-");
  const [whole, frac] = (negative ? text.slice(1) : text).split(".");
  return `${negative ? "-" : ""}${whole.replace(/\B(?=(\d{3})+(?!\d))/g, ",")}.${frac}`;
}

export function signedMoney(value) {
  const cents = toCents(value);
  return (cents > 0n ? "+" : "") + formatMoney(value);
}

export function isValidAmount(text) {
  return /^\d{1,12}(\.\d{1,2})?$/.test(String(text).trim()) && toCents(String(text).trim()) > 0n;
}

// ---------- dates (the API stores timestamptz; show and filter in UTC to stay unambiguous) ----------
export function formatDateTime(iso) {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return String(iso ?? "");
  return d.toISOString().replace("T", " ").slice(0, 19) + " UTC";
}

/** "2025-06-15" -> "2025-06-15T00:00:00Z". Empty stays empty. */
export function dayStartUtc(dateText) {
  return dateText ? `${dateText}T00:00:00Z` : "";
}

/** Inclusive end date in the UI -> exclusive upper bound for the API (next midnight, UTC). */
export function dayAfterUtc(dateText) {
  if (!dateText) return "";
  const [y, m, d] = dateText.split("-").map(Number);
  const next = new Date(Date.UTC(y, m - 1, d + 1));
  return next.toISOString().slice(0, 10) + "T00:00:00Z";
}

export function formatMs(ms) {
  if (ms === null || ms === undefined) return "–";
  return ms < 1 ? `${ms.toFixed(3)} ms` : ms < 100 ? `${ms.toFixed(2)} ms` : `${ms.toFixed(0)} ms`;
}

// ---------- hand-made bar chart (divs, no libraries) ----------
/**
 * barChart({ series: [{ name, tone }], groups: [{ label, values: [n, n], labels: [s, s], tones: [t, t] }], zoom })
 * - one row of bars per series inside each group; a shared scale unless zoom is true
 * - zoom: each group gets its own axis (smallest bar = 20% wide) so small gaps stay visible;
 *   exact numbers are always printed next to the bars.
 */
export function barChart({ series, groups, zoom = false, max = null, ariaLabel = "Bar chart" }) {
  const legend = el("div", { class: "chart-legend" },
    series.map((s, i) => el("span", { class: "legend-item" }, el("span", { class: `swatch bar-s${i}` }), s.name)));

  const sharedMax = max ?? Math.max(0, ...groups.flatMap((g) => g.values));
  const rows = groups.map((group) => {
    const lo = Math.min(...group.values);
    const hi = Math.max(...group.values);
    const bars = group.values.map((value, i) => {
      let pct;
      if (zoom) pct = hi === lo ? 100 : 20 + (80 * (value - lo)) / (hi - lo);
      else pct = sharedMax > 0 ? (100 * value) / sharedMax : 0;
      pct = Math.max(pct, value > 0 ? 1.5 : 0);
      const tone = (group.tones && group.tones[i]) || "";
      const fill = el("div", { class: `bar bar-s${i} ${tone ? "bar-" + tone : ""}`.trim() });
      fill.style.width = `${pct.toFixed(2)}%`;
      return el("div", { class: "bar-row" },
        el("span", { class: "bar-name" }, series[i].name),
        el("div", { class: "bar-track" }, fill),
        el("span", { class: `bar-value ${tone ? "tone-" + tone : ""}`.trim() }, group.labels[i]));
    });
    return el("div", { class: "chart-group" }, el("div", { class: "chart-label" }, group.label), bars);
  });

  return el("figure", { class: "chart", role: "img", "aria-label": ariaLabel },
    legend, el("div", { class: "chart-body" }, rows),
    zoom ? el("figcaption", { class: "hint" }, "Bars are zoomed per account so small gaps are visible. The exact numbers are on the right.") : null);
}
