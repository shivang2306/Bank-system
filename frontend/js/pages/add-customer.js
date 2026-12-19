import { api } from "../api.js";
import { clear, el, errorCard, field, formatMoney, pageHeader, toast, withLoading } from "../ui.js";

export async function render(root, ctx) {
  if (ctx.identity.role !== "admin") {
    root.append(errorCard("Administrator login required."));
    return;
  }

  const fullName = el("input", { type: "text", required: true, maxlength: 200 });
  const email = el("input", { type: "email", required: true, maxlength: 254 });
  const phone = el("input", { type: "tel", maxlength: 40 });
  const accountNumber = el("input", { type: "text", required: true, maxlength: 40 });
  const openingBalance = el("input", { type: "number", min: "0", step: "0.01", required: true, value: "0.00" });
  const submit = el("button", { class: "btn primary", type: "submit" }, "Create customer and account");
  const result = el("div", { "aria-live": "polite" });
  const form = el("form", { class: "card", novalidate: true },
    el("h2", {}, "Customer details"),
    el("div", { class: "form-grid" },
      field("Full name", fullName).wrap,
      field("Email", email).wrap,
      field("Phone", phone, "Optional").wrap),
    el("h2", { style: { marginTop: "1.25rem" } }, "Opening account"),
    el("div", { class: "form-grid" },
      field("Account number", accountNumber).wrap,
      field("Opening balance", openingBalance).wrap),
    el("p", { class: "hint" }, "The new customer will use the configured shared customer password."),
    submit);

  root.append(pageHeader("Add customer", "Create a customer and their first account atomically."), form, result);
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    withLoading(submit, async () => {
      try {
        const created = await api.post("/admin/customers", {
          customer: {
            full_name: fullName.value,
            email: email.value,
            phone: phone.value || null,
          },
          account: {
            account_number: accountNumber.value,
            initial_balance: openingBalance.value,
          },
        });
        if (!ctx.isCurrent()) return;
        form.reset();
        openingBalance.value = "0.00";
        clear(result).append(el("div", { class: "card notice good" },
          el("strong", {}, "Customer and account created."),
          el("p", {}, `${created.customer.full_name} (${created.customer.email})`),
          el("p", {}, `Account ${created.account.account_number} · opening balance ${formatMoney(created.account.balance)}`)));
        toast("Customer created", "success");
      } catch (err) {
        if (ctx.isCurrent()) clear(result).append(errorCard(err.message));
      }
    });
  });
}
