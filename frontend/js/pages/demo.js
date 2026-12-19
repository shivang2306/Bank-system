// Concurrency demo: "Broken vs Fixed". Runs the server-side simulation and explains the outcome.
import { api } from "../api.js";
import {
  badge, barChart, clear, dataTable, el, field, formatMoney, formatMs, isValidAmount, isZeroMoney, pageHeader,
  sameMoney, selectEl, setBusy, signedMoney, spinner, subMoney, toast,
} from "../ui.js";

const MODES = {
  broken: { label: "Broken", desc: "No locks. Reads the balance, waits, writes it back: updates get lost." },
  fixed: { label: "Fixed", desc: "Per-account mutex (lowest id first) plus the stored procedure's row locks." },
  db_only: { label: "DB only", desc: "Mutex bypassed. Only the database's row locks protect the balances." },
};
const SCENARIOS = [
  { value: "same_account_contention", label: "Same-account contention (all hit the hot account)" },
  { value: "random_mix", label: "Random mix (random pairs across all accounts)" },
];
const MAX_TOTAL = 500;

export async function render(root, ctx) {
  // ---- controls ----
  const modeSeg = el("fieldset", {},
    el("legend", {}, "Mode"),
    el("div", { class: "seg" }, Object.entries(MODES).map(([value, m]) =>
      el("label", {}, el("input", { type: "radio", name: "sim-mode", value, checked: value === "broken" }), el("span", { class: `mode-${value}` }, m.label)))));
  const modeDesc = el("p", { class: "mode-desc", "aria-live": "polite" }, MODES.broken.desc);
  const selectedMode = () => modeSeg.querySelector("input[name=sim-mode]:checked").value;
  modeSeg.addEventListener("change", () => { modeDesc.textContent = MODES[selectedMode()].desc; });

  const threads = el("input", { type: "number", min: 1, max: 50, step: 1, value: 10 });
  const perThread = el("input", { type: "number", min: 1, max: 20, step: 1, value: 5 });
  const amount = el("input", { type: "text", inputmode: "decimal", value: "10.00", autocomplete: "off" });
  const scenario = selectEl(SCENARIOS, "same_account_contention");
  const totalHint = el("small", { class: "hint", "aria-live": "polite" });
  const updateTotal = () => {
    const t = Number(threads.value) * Number(perThread.value);
    totalHint.textContent = Number.isFinite(t) ? `${t} transfers in total (limit ${MAX_TOTAL})` : "";
  };
  threads.addEventListener("input", updateTotal); perThread.addEventListener("input", updateTotal); updateTotal();

  const runBtn = el("button", { class: "btn primary big", type: "button" }, "Run");
  const bothBtn = el("button", { class: "btn big", type: "button", style: { borderColor: "var(--primary)" } }, "Run Both (Broken vs Fixed)");
  const resetBtn = el("button", { class: "btn danger big", type: "button" }, "Reset");

  const controls = el("section", { class: "card", "aria-label": "Simulation controls" },
    el("div", { class: "grid cols-2" },
      el("div", {}, modeSeg, modeDesc),
      el("div", { class: "form-grid" },
        field("Threads (1–50)", threads, "Run at the same instant").wrap,
        field("Transfers per thread (1–20)", perThread).wrap,
        field("Amount per transfer", amount, "Max 10000.00").wrap,
        field("Scenario", scenario).wrap)),
    totalHint,
    el("div", { class: "control-actions" }, runBtn, bothBtn, el("span", { class: "spacer" }), resetBtn));

  const results = el("div", { "aria-live": "polite" });

  const hero = el("section", { class: "hero" },
    el("h1", {}, "Broken vs Fixed"),
    el("p", {}, "Many threads move money from the same account at once. ",
      el("span", { class: "vs" }, el("span", { class: "pill-bad" }, "Broken"), " loses updates, ", el("span", { class: "pill-good" }, "Fixed"), " does not."),
      " Run it and compare what each balance should be with what it actually is."));

  root.append(hero, controls, results);
  showIntro();

  // ---- helpers ----
  function showIntro() {
    clear(results).append(el("section", { class: "card" },
      el("h2", {}, "How the demo works"),
      el("div", { class: "steps" },
        el("div", { class: "step" }, el("strong", {}, "Pick a mode"), "Broken has no locking. Fixed and DB only are correct."),
        el("div", { class: "step" }, el("strong", {}, "Run it"), "All threads start together on account 1 (balance 10,000.00)."),
        el("div", { class: "step" }, el("strong", {}, "Compare"), "Expected balance vs actual balance, and total money before and after."))));
  }

  function readParams() {
    const t = Number(threads.value), p = Number(perThread.value), a = amount.value.trim();
    if (!Number.isInteger(t) || t < 1 || t > 50) throw new Error("Threads must be a whole number from 1 to 50.");
    if (!Number.isInteger(p) || p < 1 || p > 20) throw new Error("Transfers per thread must be a whole number from 1 to 20.");
    if (t * p > MAX_TOTAL) throw new Error(`Threads × transfers per thread must be at most ${MAX_TOTAL}.`);
    if (!isValidAmount(a) || Number(a) > 10000) throw new Error("Amount must be greater than 0 and at most 10000.00 (2 decimals).");
    return { num_threads: t, transfers_per_thread: p, amount: a, scenario: scenario.value };
  }

  function statusBox(text) {
    return el("div", { class: "run-status", role: "status" }, spinner("lg"), el("span", {}, text));
  }

  async function guarded(task) {
    let params;
    try { params = readParams(); } catch (err) { toast(err.message, "error"); return; }
    setBusy(controls, true);
    [runBtn, bothBtn, resetBtn].forEach((b) => (b.disabled = true));
    try {
      await task(params);
    } catch (err) {
      clear(results).append(el("div", { class: "card error-card", role: "alert" }, el("strong", {}, "The run could not finish: "), err.message));
      toast(err.message, "error");
    } finally {
      setBusy(controls, false);
      [runBtn, bothBtn, resetBtn].forEach((b) => (b.disabled = false));
    }
  }

  async function reset(announce = true) {
    const r = await api.post("/simulation/reset");
    if (announce) toast(`Reset: ${r.transactions_deleted} simulation transactions removed, ${r.balances_restored} balances restored.`, "success");
    return r;
  }

  const simulate = (mode, p) => api.post("/simulation/run", { mode, ...p });

  runBtn.addEventListener("click", () => guarded(async (p) => {
    const mode = selectedMode();
    clear(results).append(statusBox(`Running ${MODES[mode].label} with ${p.num_threads} threads × ${p.transfers_per_thread} transfers…`));
    const r = await simulate(mode, p);
    if (!ctx.isCurrent()) return;
    clear(results).append(el("div", { class: "compare" }, resultCard(r)));
  }));

  bothBtn.addEventListener("click", () => guarded(async (p) => {
    const steps = [];
    const show = (text) => clear(results).append(statusBox(text));
    show("Resetting balances…"); await reset(false);
    show("Running Broken…"); steps.push(await simulate("broken", p));
    show("Resetting balances…"); await reset(false);
    show("Running Fixed…"); steps.push(await simulate("fixed", p));
    if (!ctx.isCurrent()) return;
    const [broken, fixed] = steps;
    clear(results).append(
      el("div", { class: "card compare-banner" },
        el("span", {}, "Broken:"), integrityBadge(broken), el("span", {}, `discrepancy ${formatMoney(broken.discrepancy)}`),
        el("span", { class: "muted" }, "·"),
        el("span", {}, "Fixed:"), integrityBadge(fixed), el("span", {}, `discrepancy ${formatMoney(fixed.discrepancy)}`)),
      el("div", { class: "compare two" }, resultCard(broken), resultCard(fixed)));
  }));

  resetBtn.addEventListener("click", () => guarded(async () => {
    await reset(true);
    showIntro();
  }));
}

// ---------- rendering ----------
const integrityBadge = (r) => badge(r.integrity_ok ? "PASS" : "FAIL", r.integrity_ok ? "good" : "bad");

function kpi(label, value, { tone = "", sub = "" } = {}) {
  return el("div", { class: `kpi ${tone}`.trim() }, el("div", { class: "k" }, label), el("div", { class: "v" }, value), sub ? el("div", { class: "s" }, sub) : null);
}

function explain(r) {
  const hot = r.accounts.find((a) => a.account_id === r.hot_account_id) || r.accounts[0];
  const delta = r.money_delta;
  const rejected = r.failures > 0 && r.failures === r.expected_failures
    ? ` ${r.failures} transfer${r.failures === 1 ? " was" : "s were"} correctly rejected for insufficient funds.` : "";

  if (r.mode === "broken") {
    if (!r.integrity_ok) {
      const gap = hot ? formatMoney(subMoney(hot.actual_balance, hot.expected_balance).replace("-", "")) : formatMoney(r.discrepancy);
      const moneyNote = isZeroMoney(delta) ? "" : ` The total money in the bank also changed by ${signedMoney(delta)}: money was ${delta.startsWith("-") ? "destroyed" : "created"}.`;
      return { tone: "bad", title: "Race condition: updates were lost",
        text: `${r.successes} transfers reported success, but they all read the same balance before any of them wrote it back, so each write overwrote the others. Account ${hot ? hot.account_number : ""} ended ${gap} away from where it should be.${moneyNote}` };
    }
    return { tone: "good", title: "No collision this time",
      text: "The threads happened not to overlap, so the balances are right. A race condition is a matter of timing: run it again or add more threads." };
  }
  if (r.integrity_ok) {
    if (r.mode === "fixed") return { tone: "good", title: "Synchronized: every balance is exact",
      text: `Each transfer takes locks on both accounts (lowest id first, so no deadlock) and the stored procedure locks the rows, so transfers on the same account run one after another. ${r.successes} transfers succeeded and the balances match.${rejected}` };
    return { tone: "good", title: "The database alone is enough",
      text: `The application mutex was bypassed, but the stored procedure's SELECT … FOR UPDATE row locks still serialize conflicting transfers. ${r.successes} transfers succeeded and the balances match.${rejected}` };
  }
  return { tone: "bad", title: "Unexpected: the integrity check failed",
    text: "This mode should never lose updates. Check the server log and the per-account numbers above." };
}

function resultCard(r) {
  const ok = r.integrity_ok;
  const tone = ok ? "good" : "bad";
  const text = explain(r);
  const discrepancyZero = isZeroMoney(r.discrepancy);
  const deltaZero = isZeroMoney(r.money_delta);

  const accountsTable = dataTable([
    { header: "Account", render: (a) => a.account_number },
    { header: "Start", align: "right", render: (a) => formatMoney(a.initial_balance) },
    { header: "Expected", align: "right", render: (a) => formatMoney(a.expected_balance) },
    { header: "Actual", align: "right", render: (a) => formatMoney(a.actual_balance) },
    { header: "Difference", align: "right", render: (a) => el("span", { class: isZeroMoney(a.difference) ? "money-pos" : "money-neg" }, isZeroMoney(a.difference) ? "0.00" : signedMoney(a.difference)) },
  ], r.accounts, { empty: "No accounts were affected.", caption: "Expected versus actual balances" });

  const chart = barChart({
    ariaLabel: "Expected versus actual balance per account",
    series: [{ name: "Expected" }, { name: "Actual" }],
    zoom: true,
    groups: r.accounts.map((a) => ({
      label: `${a.account_number}`,
      values: [Number(a.expected_balance), Number(a.actual_balance)],
      labels: [formatMoney(a.expected_balance), formatMoney(a.actual_balance)],
      tones: ["", sameMoney(a.expected_balance, a.actual_balance) ? "good" : "bad"],
    })),
  });

  const threadRows = dataTable([
    { header: "Thread", render: (t) => `#${t.thread_id}` },
    { header: "Attempted", align: "right", render: (t) => String(t.attempted) },
    { header: "Succeeded", align: "right", render: (t) => String(t.succeeded) },
    { header: "Failed", align: "right", render: (t) => String(t.failed) },
    { header: "Time", align: "right", render: (t) => formatMs(t.duration_ms) },
    { header: "Failure reasons", render: (t) => Object.entries(t.failure_reasons).map(([k, v]) => `${k} ×${v}`).join(", ") || "–" },
  ], r.threads, { empty: "No thread data." });

  return el("article", { class: `result ${tone}` },
    el("header", { class: "result-head" },
      el("div", { class: "result-title" },
        el("span", { class: "mode" }, `${(MODES[r.mode] || { label: r.mode }).label} mode`),
        el("span", { class: "scenario" }, `${r.num_threads} threads × ${r.transfers_per_thread} · ${formatMoney(r.amount)} each · ${r.scenario === "random_mix" ? "random mix" : "same-account contention"}`)),
      el("span", { class: `integrity ${ok ? "pass" : "fail"}`, "aria-label": ok ? "Integrity check passed" : "Integrity check failed" }, ok ? "PASS" : "FAIL")),
    el("div", { class: "result-body" },
      el("div", { class: "kpis" },
        kpi("Discrepancy", formatMoney(r.discrepancy), { tone: discrepancyZero ? "good" : "bad", sub: discrepancyZero ? "balances match" : "sum of |actual − expected|" }),
        kpi("Money before → after", `${formatMoney(r.total_money_before)} → ${formatMoney(r.total_money_after)}`, { tone: deltaZero ? "good" : "bad", sub: deltaZero ? "total conserved" : `change ${signedMoney(r.money_delta)}` }),
        kpi("Succeeded", `${r.successes} / ${r.expected_successes}`, { tone: r.successes === r.expected_successes ? "" : "bad", sub: `expected ${r.expected_successes}` }),
        kpi("Rejected", String(r.failures), { sub: `expected ${r.expected_failures}` }),
        kpi("Duration", formatMs(r.duration_ms))),
      el("div", { class: `caption ${text.tone}` }, el("strong", {}, text.title), text.text),
      el("div", {}, el("h3", {}, "Expected vs actual balance"), chart),
      accountsTable,
      el("details", { class: "threads" }, el("summary", {}, `Per-thread results (${r.threads.length})`), threadRows)));
}
