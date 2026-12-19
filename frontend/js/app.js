// Hash-based router. Each page is an ES module exporting render(root, ctx).
import { api } from "./api.js";
import { clear, el, errorCard, field, loadingBlock, selectEl, toast } from "./ui.js";

const ROUTES = {
  dashboard: { title: "Dashboard", load: () => import("./pages/dashboard.js") },
  transfer: { title: "New Transfer", load: () => import("./pages/transfer.js") },
  demo: { title: "Concurrency Demo", load: () => import("./pages/demo.js") },
  statements: { title: "Statements", load: () => import("./pages/statements.js") },
  addcustomer: { title: "Add customer", load: () => import("./pages/add-customer.js") },
};
const DEFAULT_ROUTE = "dashboard";
const ADMIN_ROUTES = new Set(["demo", "addcustomer"]);

const root = document.getElementById("app");
const nav = document.querySelector(".nav");
const identityStatus = document.getElementById("identity-status");
const logoutButton = document.getElementById("auth-logout");
let navigationToken = 0;
let identity = null;

function currentRoute() {
  const match = /^#\/([a-z]+)/.exec(window.location.hash);
  return match && ROUTES[match[1]] ? match[1] : null;
}

function markActiveNav(name) {
  document.querySelectorAll(".nav a").forEach((a) => {
    if (a.dataset.route === name) a.setAttribute("aria-current", "page");
    else a.removeAttribute("aria-current");
  });
}

async function navigate() {
  if (!identity) {
    renderLogin(ADMIN_ROUTES.has(currentRoute()) ? "admin" : "customer");
    return;
  }
  const name = currentRoute();
  if (!name) {
    // Unknown or empty hash: replace it so Back does not trap the user.
    window.location.replace("#/" + DEFAULT_ROUTE);
    return;
  }
  const token = ++navigationToken;
  const route = ROUTES[name];
  if (ADMIN_ROUTES.has(name) && identity.role !== "admin") {
    markActiveNav(name);
    clear(root).append(
      errorCard(`Administrator login required for ${name === "demo" ? "the concurrency demo" : "customer creation"}.`, () => {
        api.post("/auth/logout").then(() => {
          identity = null;
          updateAuthUi();
          renderLogin("admin");
        }).catch((err) => toast(err.message, "error"));
      }),
    );
    return;
  }
  markActiveNav(name);
  document.title = `${route.title} · Bank Transfer System`;
  clear(root).append(loadingBlock("Loading…"));

  const ctx = { isCurrent: () => token === navigationToken };
  try {
    const page = await route.load();
    if (!ctx.isCurrent()) return;
    clear(root);
    await page.render(root, { ...ctx, identity });
  } catch (err) {
    if (!ctx.isCurrent()) return;
    console.error(err);
    clear(root).append(errorCard(err && err.message ? err.message : "Unexpected error", navigate));
  }
}

function updateAuthUi() {
  nav.hidden = !identity;
  identityStatus.textContent = identity
    ? `${identity.role === "admin" ? "Administrator" : identity.full_name} · ${identity.role}`
    : "";
  logoutButton.hidden = !identity;
  const demoLink = nav.querySelector('[data-route="demo"]');
  demoLink.hidden = Boolean(identity && identity.role !== "admin");
  nav.querySelector('[data-route="addcustomer"]').hidden = Boolean(identity && identity.role !== "admin");
}

function renderLogin(defaultRole = "customer") {
  const role = selectEl([
    { value: "customer", label: "Customer" },
    { value: "admin", label: "Administrator" },
  ], defaultRole);
  const email = el("input", { type: "email", autocomplete: "username", required: true, maxlength: 254 });
  const password = el("input", { type: "password", autocomplete: "current-password", required: true, maxlength: 128 });
  const submit = el("button", { class: "btn primary", type: "submit" }, "Log in");
  const message = el("p", { class: "hint", role: "alert" });
  const form = el("form", { class: "card login-card" },
    el("h1", {}, "Log in"),
    field("Sign in as", role).wrap,
    field("Email", email).wrap,
    field("Password", password).wrap,
    message,
    submit);
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    submit.disabled = true;
    message.textContent = "";
    try {
      await api.post("/auth/login", { role: role.value, email: email.value, password: password.value });
      identity = await api.get("/auth/me");
      password.value = "";
      updateAuthUi();
      await navigate();
    } catch (err) {
      message.textContent = err.message;
    } finally {
      submit.disabled = false;
    }
  });
  clear(root).append(form);
}

async function checkApi() {
  const box = document.getElementById("api-status");
  const text = document.getElementById("api-status-text");
  try {
    const health = await api.get("/health");
    box.classList.add("ok");
    text.textContent = health.database === "up" ? "API online" : "API up, database down";
  } catch (err) {
    box.classList.add("down");
    text.textContent = "API offline";
  }
}

window.addEventListener("hashchange", navigate);
logoutButton.addEventListener("click", async () => {
  try {
    await api.post("/auth/logout");
    identity = null;
    updateAuthUi();
    renderLogin(ADMIN_ROUTES.has(currentRoute()) ? "admin" : "customer");
  } catch (err) {
    toast(err.message, "error");
  }
});
window.addEventListener("auth-expired", () => {
  navigationToken += 1;
  identity = null;
  updateAuthUi();
  renderLogin(ADMIN_ROUTES.has(currentRoute()) ? "admin" : "customer");
});
window.addEventListener("unhandledrejection", (event) => {
  console.error(event.reason);
  toast("Unexpected error: " + (event.reason && event.reason.message ? event.reason.message : "see console"), "error");
});

checkApi();
api.get("/auth/me").then((current) => {
  identity = current;
  updateAuthUi();
  return navigate();
}).catch((err) => {
  if (err.status !== 401) {
    clear(root).append(errorCard(err.message));
    return;
  }
  identity = null;
  updateAuthUi();
  renderLogin(ADMIN_ROUTES.has(currentRoute()) ? "admin" : "customer");
});
