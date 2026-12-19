import { api } from "../api.js";
import { badge, clear, dataTable, el, errorCard, formatMoney, loadingBlock, pageHeader, sumMoney, withLoading } from "../ui.js";

export async function render(root, ctx) {
  const isCustomer = ctx.identity.role === "customer";
  const body = el("div", { class: "stack" });
  const refresh = el("button", { class: "btn", type: "button" }, "Refresh");
  root.append(pageHeader(
    "Dashboard",
    isCustomer ? "Your accounts and current balances." : "Customers, their accounts and the money held in the system.",
    refresh,
  ), body);

  async function load() {
    clear(body).append(loadingBlock("Loading accounts…"));
    try {
      const [customers, accounts] = await Promise.all([api.get("/customers"), api.get("/accounts")]);
      if (!ctx.isCurrent()) return;
      draw(customers, accounts);
    } catch (err) {
      if (ctx.isCurrent()) clear(body).append(errorCard(err.message, load));
    }
  }

  function draw(customers, accounts) {
    const total = sumMoney(accounts.map((a) => a.balance));
    const byCustomer = new Map(customers.map((c) => [c.customer_id, []]));
    accounts.forEach((a) => (byCustomer.get(a.customer_id) || []).push(a));

    clear(body).append(
      el("div", { class: "grid cols-3" },
        el("div", { class: "stat accent" }, el("div", { class: "label" }, isCustomer ? "Money in your accounts" : "Total money in system"), el("div", { class: "value" }, formatMoney(total))),
        el("div", { class: "stat" }, el("div", { class: "label" }, isCustomer ? "Your customer record" : "Customers"), el("div", { class: "value" }, String(customers.length))),
        el("div", { class: "stat" }, el("div", { class: "label" }, isCustomer ? "Your accounts" : "Accounts"), el("div", { class: "value" }, String(accounts.length)))),
      customers.length
        ? el("div", { class: "grid cols-2" }, customers.map((c) => customerCard(c, byCustomer.get(c.customer_id))))
        : el("div", { class: "card" }, "No customers yet."),
    );
  }

  function customerCard(customer, accts) {
    const rows = dataTable(
      [
        { header: "Account", render: (a) => el("span", {}, a.account_number, a.account_id === 1 ? el("span", {}, " ", badge("hot account", "warn")) : null) },
        { header: "Balance", align: "right", render: (a) => formatMoney(a.balance) },
      ],
      accts, { empty: "No accounts." });
    return el("section", { class: "card customer-card" },
      el("h3", {}, customer.full_name),
      el("div", { class: "meta" }, [customer.email, customer.phone].filter(Boolean).join(" · ")),
      rows,
      el("div", { class: "customer-total" }, el("span", {}, "Customer total"), el("span", {}, formatMoney(sumMoney(accts.map((a) => a.balance))))));
  }

  refresh.addEventListener("click", () => withLoading(refresh, load));
  await load();
}
