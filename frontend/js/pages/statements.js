import { api } from "../api.js";
import {
  badge, clear, dataTable, dayAfterUtc, dayStartUtc, el, errorCard, field, formatDateTime, formatMoney, loadingBlock, pageHeader,
  selectEl, sumMoney, toast, withLoading,
} from "../ui.js";

const MAX_ROWS = 500;

export async function render(root, ctx) {
  const accounts = await api.get("/accounts");
  if (!ctx.isCurrent()) return;
  if (!accounts.length) {
    root.append(pageHeader("Statements", "Every debit and credit of one account, from that account's point of view."),
      el("div", { class: "card" }, "No accounts are available for this login."));
    return;
  }

  const account = selectEl(accounts.map((a) => ({ value: a.account_id, label: `${a.account_number} · ${a.customer_name}` })), accounts[0] && accounts[0].account_id);
  const from = el("input", { type: "date" });
  const to = el("input", { type: "date" });
  const show = el("button", { class: "btn primary", type: "submit" }, "Show statement");
  const output = el("div", { "aria-live": "polite" });

  const form = el("form", { class: "card", novalidate: true },
    el("div", { class: "form-grid" },
      field("Account", account).wrap,
      field("From date", from, "Optional, inclusive (UTC)").wrap,
      field("To date", to, "Optional, inclusive (UTC)").wrap,
      el("div", { class: "field" }, el("span", { class: "hint", style: { visibility: "hidden" } }, "."), show)));

  root.append(pageHeader("Statements", "Every debit and credit of one account, from that account's point of view."), form, output);

  async function load() {
    if (from.value && to.value && from.value > to.value) return toast("The 'from' date is after the 'to' date.", "error");
    clear(output).append(loadingBlock("Loading statement…"));
    try {
      const data = await api.get(`/accounts/${account.value}/statement`, { from: dayStartUtc(from.value), to: dayAfterUtc(to.value) });
      if (ctx.isCurrent()) draw(data);
    } catch (err) {
      if (ctx.isCurrent()) clear(output).append(errorCard(err.message, load));
    }
  }

  function draw(data) {
    const entries = data.entries;
    const done = entries.filter((e) => e.status === "SUCCESS");
    const debits = sumMoney(done.filter((e) => e.direction === "DEBIT").map((e) => e.amount));
    const credits = sumMoney(done.filter((e) => e.direction === "CREDIT").map((e) => e.amount));
    const shown = entries.slice(-MAX_ROWS); // newest rows if the list is huge (bulk data)

    clear(output).append(
      el("div", { class: "grid cols-4" },
        stat("Account", `${data.account.account_number}`, data.account.customer_name),
        stat("Current balance", formatMoney(data.account.balance)),
        stat("Money out (successful)", formatMoney(debits)),
        stat("Money in (successful)", formatMoney(credits))),
      el("div", { class: "card", style: { marginTop: "1.25rem" } },
        el("h2", {}, `Transactions (${entries.length})`),
        entries.length > MAX_ROWS ? el("p", { class: "notice" }, `Showing the newest ${MAX_ROWS} of ${entries.length} rows. Narrow the date range to see others.`) : null,
        dataTable([
          { header: "Time", render: (e) => formatDateTime(e.created_at) },
          { header: "Type", render: (e) => badge(e.direction, e.direction === "DEBIT" ? "warn" : "primary") },
          { header: "Counterparty", render: (e) => el("span", {}, e.counterparty_name, el("span", { class: "sub" }, e.counterparty_account_number)) },
          { header: "Status", render: (e) => el("span", {}, badge(e.status, e.status === "SUCCESS" ? "good" : "bad"), e.failure_reason ? el("span", { class: "sub" }, e.failure_reason) : null) },
          { header: "Amount", align: "right", render: (e) => el("span", { class: e.status === "FAILED" ? "muted" : e.direction === "DEBIT" ? "money-neg" : "money-pos" }, (e.direction === "DEBIT" ? "-" : "+") + formatMoney(e.amount)) },
        ], shown, { empty: "No transactions for this account in this range.", caption: "Account statement" })));
  }

  const stat = (label, value, sub) => el("div", { class: "stat" }, el("div", { class: "label" }, label), el("div", { class: "value", style: { fontSize: "1.3rem" } }, value), sub ? el("div", { class: "hint" }, sub) : null);

  form.addEventListener("submit", (event) => { event.preventDefault(); withLoading(show, load); });
  await load();
}
