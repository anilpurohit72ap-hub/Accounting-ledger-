"use strict";
// Ledger web client: a small dependency-free single-page app.

const S = {
  token: localStorage.getItem("token"),
  orgId: Number(localStorage.getItem("orgId")) || null,
  org: null, meta: null, accounts: [], taxRates: [], items: null,
};
const $app = document.getElementById("app");

// ---------- utilities ----------
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const today = () => new Date().toISOString().slice(0, 10);
const num = (v) => Number(v || 0);
function money(v, cur) {
  cur = cur || S.org?.base_currency || "USD";
  const locale = cur === "INR" ? "en-IN" : "en-US";
  try { return new Intl.NumberFormat(locale, { style: "currency", currency: cur }).format(num(v)); }
  catch { return `${cur} ${num(v).toFixed(2)}`; }
}
const amt = (v, cur) => `<span class="${num(v) < 0 ? "neg" : ""}">${money(v, cur)}</span>`;
function toast(msg, err = false) {
  const t = document.getElementById("toast");
  t.textContent = msg; t.className = err ? "err" : ""; t.style.display = "block";
  clearTimeout(t._h); t._h = setTimeout(() => (t.style.display = "none"), err ? 6000 : 2500);
}
function formData(form) {
  const o = {};
  for (const [k, v] of new FormData(form)) o[k] = v === "" ? null : v;
  form.querySelectorAll("input[type=checkbox][name]").forEach((c) => (o[c.name] = c.checked));
  return o;
}
const opt = (value, label, sel) => `<option value="${esc(value)}" ${String(value) === String(sel) ? "selected" : ""}>${esc(label)}</option>`;
const statesFor = (country) => (S.meta?.states?.[country]) || {};
const stateName = (country, code) => statesFor(country)[code] || code || "";
const qs = (o) => new URLSearchParams(Object.entries(o).filter(([, v]) => v !== null && v !== undefined && v !== "")).toString();
function download(name, data) {
  const blob = new Blob([typeof data === "string" ? data : JSON.stringify(data, null, 2)], { type: "application/json" });
  const a = Object.assign(document.createElement("a"), { href: URL.createObjectURL(blob), download: name });
  document.body.appendChild(a); a.click(); a.remove();
}

// Amount in words: Indian system (lakh, crore) for INR, international (million, billion) otherwise.
const ONES = ["", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten", "Eleven", "Twelve", "Thirteen", "Fourteen", "Fifteen", "Sixteen", "Seventeen", "Eighteen", "Nineteen"];
const TENS = ["", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety"];
function under1000(n) {
  const h = Math.floor(n / 100), r = n % 100;
  const rest = r < 20 ? ONES[r] : `${TENS[Math.floor(r / 10)]}${r % 10 ? "-" + ONES[r % 10] : ""}`;
  return [h ? `${ONES[h]} Hundred` : "", rest].filter(Boolean).join(" ");
}
function intWords(n, indian) {
  if (n === 0) return "Zero";
  const parts = [];
  const scales = indian ? [[1e7, "Crore"], [1e5, "Lakh"], [1e3, "Thousand"]] : [[1e12, "Trillion"], [1e9, "Billion"], [1e6, "Million"], [1e3, "Thousand"]];
  for (const [v, name] of scales) {
    if (n >= v) { const q = Math.floor(n / v); parts.push(`${indian && q >= 1000 ? intWords(q, true) : under1000(q)} ${name}`); n %= v; }
  }
  if (n) parts.push(under1000(n));
  return parts.join(" ");
}
function amountInWords(v, cur) {
  const total = Math.round(Math.abs(num(v)) * 100), whole = Math.floor(total / 100), frac = total % 100;
  const names = { INR: ["Rupees", "Paise"], USD: ["Dollars", "Cents"], EUR: ["Euros", "Cents"], GBP: ["Pounds", "Pence"] };
  const [major, minor] = names[cur] || [cur, "Cents"];
  const indian = cur === "INR";
  return `${indian ? major + " " : ""}${intWords(whole, indian)}${indian ? "" : " " + major}${frac ? ` and ${intWords(frac, false)} ${minor}` : ""} Only`;
}

async function api(path, { method = "GET", body, org = true } = {}) {
  const url = org ? `/api/orgs/${S.orgId}${path}` : `/api${path}`;
  const startedOn = location.hash;
  const res = await fetch(url, {
    method,
    headers: { "Content-Type": "application/json", ...(S.token ? { Authorization: `Bearer ${S.token}` } : {}) },
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = res.status === 204 ? null : await res.json().catch(() => ({}));
  // The user moved to another page while this page was loading: stop, so it cannot draw over the new page.
  if (method === "GET" && location.hash !== startedOn) throw Object.assign(new Error("stale"), { stale: true });
  if (res.status === 401 && S.token && !path.startsWith("/auth/")) { logout(); throw new Error("Please sign in again"); }
  if (!res.ok) {
    const d = data?.detail;
    const err = new Error(Array.isArray(d) ? d.map((e) => `${e.loc?.slice(-1)[0]}: ${e.msg}`).join("; ") : d || res.statusText);
    err.status = res.status;
    throw err;
  }
  return data;
}
const run = (fn) => async (...a) => { try { await fn(...a); } catch (e) { if (!e.stale) toast(e.message, true); } };

function logout() {
  localStorage.removeItem("token"); localStorage.removeItem("orgId");
  S.token = null; S.orgId = null; S.org = null; go("#/login");
}
function go(hash) { if (location.hash === hash) render(); else location.hash = hash; }
function dialog(html, onSubmit) {
  const dlg = document.createElement("dialog");
  dlg.innerHTML = html;
  document.body.appendChild(dlg); dlg.showModal();
  dlg.addEventListener("close", () => dlg.remove());
  dlg.querySelectorAll("[data-close]").forEach((b) => (b.onclick = () => dlg.close()));
  const f = dlg.querySelector("form");
  if (f && onSubmit) f.onsubmit = run(async (e) => { e.preventDefault(); if ((await onSubmit(formData(f), dlg)) !== false) dlg.close(); });
  return dlg;
}

// ---------- document types ----------
const DOCS = {
  invoices: { type: "invoice", one: "invoice", many: "Invoices", party: "customer", sale: true },
  quotes: { type: "quote", one: "quote", many: "Quotes", party: "customer", sale: true },
  "credit-notes": { type: "credit_note", one: "credit note", many: "Credit notes", party: "customer", sale: true, orig: "invoices" },
  bills: { type: "bill", one: "bill", many: "Bills", party: "vendor", sale: false },
  "debit-notes": { type: "debit_note", one: "debit note", many: "Debit notes", party: "vendor", sale: false, orig: "bills" },
};
const pathOf = (docType) => Object.keys(DOCS).find((k) => DOCS[k].type === docType);
const cap = (s) => s[0].toUpperCase() + s.slice(1);

// ---------- layout ----------
const NAV = [
  ["dashboard", "Dashboard"],
  ["#Sales"], ["invoices", "Invoices"], ["quotes", "Quotes"], ["credit-notes", "Credit notes"], ["recurring", "Recurring"],
  ["#Purchases"], ["bills", "Bills"], ["debit-notes", "Debit notes"],
  ["#Business"], ["items", "Products & services"], ["stock", "Stock"], ["vouchers", "Vouchers"], ["banking", "Banking"], ["contacts", "Customers & vendors"],
  ["#Accounting"], ["accounts", "Chart of accounts"], ["journals", "Journal entries"], ["reports", "Reports"], ["settings", "Settings"],
];
function shell(active, html) {
  const o = S.org;
  draws++; $app.innerHTML = `<div class="layout">
    <nav class="side" id="side">
      <div class="org">${esc(o.name)}<small>${esc(S.meta.countries[o.country].name)} · ${esc(o.base_currency)} · ${esc(o.role)}</small></div>
      ${NAV.map(([k, l]) => (k.startsWith("#") ? `<div class="navhead">${k.slice(1)}</div>` : `<a href="#/${k}" class="${active === k ? "active" : ""}">${l}</a>`)).join("")}
      <div class="spacer"></div>
      <div style="padding:.25rem 1rem">${langToggle()}</div>
      <a href="#/orgs">Switch business</a>
      <a id="logout">Sign out</a>
    </nav>
    <button class="menu-btn no-print" id="menuBtn" aria-label="Menu">☰</button>
    <main>${html}</main></div>`;
  document.getElementById("logout").onclick = logout;
  document.getElementById("menuBtn").onclick = () => document.getElementById("side").classList.toggle("open");
}
const canWrite = () => ["owner", "admin", "accountant"].includes(S.org?.role);
const isAdmin = () => ["owner", "admin"].includes(S.org?.role);

// ---------- auth & org selection ----------
function viewLogin(mode = "login", params = new URLSearchParams()) {
  const reg = mode === "register", forgot = mode === "forgot", reset = mode === "reset";
  const title = reg ? "Create your account" : forgot ? "Reset your password" : reset ? "Choose a new password" : "Sign in";
  draws++; $app.innerHTML = `<div class="auth panel" role="main">
    <div style="text-align:right">${langToggle()}</div>
    <h1>${title}</h1>
    <form id="f">
      ${reg ? `<div class="field"><label>Name</label><input name="name" required></div>` : ""}
      ${reset ? "" : `<div class="field"><label>Email</label><input name="email" type="email" required autocomplete="email"></div>`}
      ${forgot ? "" : `<div class="field"><label>${reset ? "New password" : "Password"}${reg || reset ? " (min 8 characters)" : ""}</label><input name="password" type="password" minlength="${reg || reset ? 8 : 1}" required autocomplete="${reg || reset ? "new-password" : "current-password"}"></div>`}
      <div class="field" id="otpBox" style="display:none"><label>Authentication code (or a recovery code)</label><input name="otp" inputmode="numeric" autocomplete="one-time-code"></div>
      <button class="primary" style="width:100%">${reg ? "Create account" : forgot ? "Email me a reset link" : reset ? "Save password" : "Sign in"}</button>
    </form>
    <p class="muted" style="text-align:center">${reg ? `Already have an account? <a href="#/login">Sign in</a>`
      : mode === "login" ? `New here? <a href="#/register">Create an account</a> · <a href="#/forgot">Forgot password?</a>` : `<a href="#/login">Back to sign in</a>`}</p>
  </div>`;
  document.getElementById("f").onsubmit = run(async (e) => {
    e.preventDefault();
    const f = formData(e.target);
    if (forgot) { const r = await api("/auth/forgot", { method: "POST", body: f, org: false }); toast(r.detail); return; }
    if (reset) {
      const r = await api("/auth/reset", { method: "POST", body: { token: params.get("token"), password: f.password }, org: false });
      toast(r.detail); go("#/login"); return;
    }
    try {
      const r = await api(reg ? "/auth/register" : "/auth/login", { method: "POST", body: f, org: false });
      S.token = r.access_token; localStorage.setItem("token", S.token);
      go("#/orgs");
    } catch (err) {
      if (err.message === "otp_required") {
        document.getElementById("otpBox").style.display = "";
        document.querySelector("[name=otp]").focus();
        toast("Enter the code from your authenticator app");
      } else throw err;
    }
  });
}

async function viewOrgs() {
  const orgs = await api("/orgs", { org: false });
  const countryOpts = Object.entries(S.meta.countries).map(([k, v]) => opt(k, v.name)).join("");
  draws++; $app.innerHTML = `<div class="auth" role="main" style="max-width:640px">
    <div class="panel"><h1>Your businesses</h1>
      ${orgs.length ? `<table>${orgs.map((o) => `<tr class="click" data-id="${o.id}"><td><b>${esc(o.name)}</b><br><span class="muted">${esc(S.meta.countries[o.country].name)} · ${esc(o.base_currency)}</span></td><td class="right"><span class="badge">${esc(o.role)}</span></td></tr>`).join("")}</table>`
        : `<p class="muted">No businesses yet. Create your first one below.</p>`}
    </div>
    <div class="panel"><h2 style="margin-top:0">Add a business</h2>
      <form id="f" class="grid">
        <div><label>Business name</label><input name="name" required></div>
        <div><label>Country</label><select name="country" id="country">${countryOpts}</select></div>
        <div><label id="stateLbl">State</label><select name="state_code" id="state"></select></div>
        <div><label id="taxLbl">Tax ID</label><input name="tax_id" id="taxid"></div>
        <div style="grid-column:1/-1"><label>Address</label><textarea name="address"></textarea></div>
        <div><button class="primary">Create business</button></div>
      </form>
      <p class="muted">We set up a chart of accounts and tax rates for your country automatically. US businesses use a January fiscal year; Indian businesses use April to March.</p>
    </div>
    <p style="text-align:center"><a id="logout">Sign out</a></p></div>`;
  document.getElementById("logout").onclick = logout;
  $app.querySelectorAll("tr[data-id]").forEach((tr) => (tr.onclick = () => selectOrg(Number(tr.dataset.id))));
  const country = document.getElementById("country");
  const fill = () => {
    const c = country.value;
    document.getElementById("state").innerHTML = Object.entries(statesFor(c)).filter(([k]) => k !== "96").map(([k, v]) => opt(k, c === "IN" ? `${k} - ${v}` : v)).join("");
    document.getElementById("stateLbl").textContent = c === "IN" ? "State (GST state code)" : "State";
    document.getElementById("taxLbl").textContent = c === "IN" ? "GSTIN (optional)" : "EIN (optional)";
    document.getElementById("taxid").placeholder = c === "IN" ? "27AAPFU0939F1ZV" : "12-3456789";
  };
  country.onchange = fill; fill();
  document.getElementById("f").onsubmit = run(async (e) => {
    e.preventDefault();
    const o = await api("/orgs", { method: "POST", body: formData(e.target), org: false });
    selectOrg(o.id);
  });
}
function selectOrg(id) { S.orgId = id; localStorage.setItem("orgId", id); S.org = null; go("#/dashboard"); }

async function loadOrg() {
  if (S.org && S.org.id === S.orgId) return;
  S.org = await api("");
  [S.accounts, S.taxRates] = await Promise.all([api("/accounts"), api("/tax-rates")]);
  S.items = null;
}
async function refreshAccounts() { S.accounts = await api("/accounts"); }
async function loadItems(force = false) { if (!S.items || force) S.items = await api("/items"); return S.items; }
const banks = () => S.accounts.filter((a) => a.subtype === "bank" && a.is_active);

// ---------- dashboard ----------
async function viewDashboard() {
  const [d, inv, items] = await Promise.all([api("/reports/dashboard"), api("/invoices?status=overdue"), loadItems(true)]);
  const low = items.filter((i) => i.kind === "inventory" && i.is_active && i.reorder_level !== null && num(i.qty_on_hand) <= num(i.reorder_level));
  shell("dashboard", `<h1>Dashboard</h1>
    <div class="cards">
      ${[["Cash & bank", d.cash], ["Receivables", d.receivables], ["Payables", d.payables],
         ["Income (this FY)", d.income_ytd], ["Expenses (this FY)", d.expenses_ytd], ["Net profit (this FY)", d.net_profit_ytd]]
        .map(([l, v]) => `<div class="card"><div class="label">${l}</div><div class="value">${amt(v)}</div></div>`).join("")}
    </div>
    <p class="muted">Fiscal year started ${esc(d.fiscal_year_start)}.</p>
    ${canWrite() ? `<div class="toolbar"><button class="primary" data-go="#/invoices/new">New invoice</button><button data-go="#/quotes/new">New quote</button><button data-go="#/bills/new">New bill</button><button data-go="#/banking">Import bank statement</button></div>` : ""}
    <h2>Overdue invoices (${d.overdue_invoices})</h2>
    ${docTable(inv, "invoices")}
    ${low.length ? `<h2>Low stock</h2><div class="table-wrap"><table><thead><tr><th>Item</th><th class="num">On hand</th><th class="num">Reorder at</th></tr></thead><tbody>
      ${low.map((i) => `<tr class="click" data-go="#/items/${i.id}"><td>${esc(i.name)}</td><td class="num neg">${esc(num(i.qty_on_hand))} ${esc(i.unit || "")}</td><td class="num">${esc(num(i.reorder_level))}</td></tr>`).join("")}</tbody></table></div>` : ""}`);
}

// ---------- documents ----------

// ---------- WhatsApp sharing ----------
const shareable = (cfg, d) => ["invoice", "quote", "credit_note"].includes(cfg.type) && d.status !== "void" && (d.status !== "draft" || cfg.type === "quote");
// Phone number in the international form wa.me needs (digits only, with country code).
function waPhone(phone, country) {
  let p = String(phone || "").replace(/[^\d+]/g, "");
  if (!p) return "";
  if (p.startsWith("+")) return p.slice(1);
  if (p.startsWith("00")) return p.slice(2);
  if (country === "IN") {
    if (p.length === 11 && p.startsWith("0")) p = p.slice(1);
    if (p.length === 10) return "91" + p;
  }
  if (country === "US" && p.length === 10) return "1" + p;
  return p;
}
function waMessage(cfg, d, url) {
  const hi = (localStorage.getItem("lang") || "en") === "hi";
  const name = d.contact.name, biz = S.org.name, total = money(d.total, d.currency), due = money(d.amount_due, d.currency);
  if (hi) {
    const what = { invoice: "इनवॉइस", quote: "कोटेशन", credit_note: "क्रेडिट नोट" }[cfg.type];
    return `नमस्ते ${name},\n${biz} की ओर से ${what} ${d.number}\nराशि: ${total}` +
      (cfg.type === "invoice" && num(d.amount_due) ? `\nबाकी: ${due}, ${d.due_date} तक` : "") +
      `\n\nदेखें या PDF डाउनलोड करें:\n${url}\n\nधन्यवाद 🙏`;
  }
  return `Hello ${name},\nHere is ${cfg.one} ${d.number} from ${biz}.\nAmount: ${total}` +
    (cfg.type === "invoice" && num(d.amount_due) ? `\nDue: ${due} by ${d.due_date}` : "") +
    `\n\nView or download it here:\n${url}\n\nThank you!`;
}
async function shareOnWhatsApp(path, d, reload) {
  const cfg = DOCS[path];
  // Open the window inside the click, or phone browsers block it as a pop-up.
  const win = window.open("", "_blank");
  try {
    const r = await api(`/${path}/${d.id}/share`, { method: "POST" });
    const url = `${location.origin}${r.path}`;
    const phone = waPhone(d.contact.phone, d.contact.country || S.org.country);
    const wa = `https://wa.me/${phone}?text=${encodeURIComponent(waMessage(cfg, d, url))}`;
    if (win) { win.opener = null; win.location.href = wa; } else location.href = wa;
    if (!phone) toast("No phone number saved for this customer: choose the chat in WhatsApp");
    reload();
  } catch (e) {
    win?.close();
    toast(e.message, true);
  }
}

// ---------- the customer's view-only copy (/i/<token>) ----------
async function viewPublicDoc(token) {
  draws++;
  const show = (html) => ($app.innerHTML = `<main class="public" role="main">${html}</main>`);
  show(`<p class="muted">Loading…</p>`);
  try {
    const [meta, res] = await Promise.all([fetch("/api/meta").then((r) => r.json()), fetch(`/api/public/documents/${encodeURIComponent(token)}`)]);
    S.meta = meta;
    const body = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(body.detail || "This link is not valid");
    const d = { ...body.document, contact: body.contact, payments: [] };
    const cfg = DOCS[pathOf(d.doc_type)];
    document.title = `${d.number} · ${body.org.name}`;
    show(`<div class="toolbar no-print"><span class="grow"><b>${esc(body.org.name)}</b></span>
        ${body.pay_url ? `<a class="button primary" href="${esc(body.pay_url)}" target="_blank" rel="noopener">Pay online</a>` : ""}
        <button class="primary" data-act="print">Download PDF / Print</button>${langToggle()}</div>
      ${docPanel(d, cfg, body.org, true)}
      <p class="muted no-print" style="text-align:center">Shared by ${esc(body.org.name)}. Made with Ledger.</p>`);
  } catch (e) {
    show(`<div class="panel empty"><h1>Link not available</h1><p>${esc(e.message)}</p><p class="muted">Ask the business to send it again.</p></div>`);
  }
}

function statusBadge(d) {
  return `<span class="badge ${esc(d.status)}">${esc(d.status)}</span>${d.overdue ? ` <span class="badge overdue">overdue</span>` : ""}`;
}
function docTable(rows, path) {
  if (!rows.length) return `<div class="panel empty">Nothing here yet.</div>`;
  const cfg = DOCS[path];
  return `<div class="table-wrap"><table><thead><tr><th>Number</th><th>${cap(cfg.party)}</th><th>Date</th><th>${cfg.type === "quote" ? "Valid until" : "Due"}</th><th>Status</th><th class="num">Total</th><th class="num">${cfg.type === "quote" ? "" : "Due"}</th></tr></thead><tbody>
    ${rows.map((d) => `<tr class="click" data-go="#/${path}/${d.id}"><td>${esc(d.number)}</td><td>${esc(d.contact.name)}</td><td>${esc(d.issue_date)}</td><td>${esc(d.due_date)}</td><td>${statusBadge(d)}</td><td class="num">${money(d.total, d.currency)}</td><td class="num">${cfg.type === "quote" ? "" : money(d.amount_due, d.currency)}</td></tr>`).join("")}
  </tbody></table></div>`;
}

async function viewDocList(path, status) {
  const cfg = DOCS[path];
  const rows = await api(`/${path}${status ? `?status=${status}` : ""}`);
  const tabs = cfg.type === "quote" ? ["", "draft", "sent", "accepted", "declined", "converted"]
    : ["invoice", "bill"].includes(cfg.type) ? ["", "draft", "open", "partial", "overdue", "paid", "void"] : ["", "draft", "open", "paid", "void"];
  shell(path, `<div class="toolbar"><h1 class="grow" style="margin:0">${cfg.many}</h1>
      ${canWrite() ? `<button class="primary" data-go="#/${path}/new">New ${cfg.one}</button>` : ""}</div>
    <div class="tabs">${tabs.map((t) => `<a href="#/${path}${t ? `?status=${t}` : ""}" class="${(status || "") === t ? "active" : ""}">${t || "all"}</a>`).join("")}</div>
    ${cfg.orig ? `<p class="muted">${cfg.type === "credit_note" ? "Credit notes reduce what a customer owes (returns, discounts, corrections). Link one to an invoice to apply it automatically." : "Debit notes reduce what you owe a vendor (returns, overcharges). Link one to a bill to apply it automatically."}</p>` : ""}
    ${docTable(rows, path)}`);
}

// Line editor shared by documents and recurring templates.
function lineEditor({ IN, sale, lines, items }) {
  const lineAccounts = S.accounts.filter((a) => a.is_active && !["receivable", "payable", "bank", "tax"].includes(a.subtype) &&
    (sale ? a.type === "income" : ["expense", "asset"].includes(a.type)));
  const defaultAcct = S.accounts.find((a) => a.system_key === (sale ? "sales" : "expenses"));
  const taxes = S.taxRates.filter((t) => t.is_active);
  const usable = items.filter((i) => i.is_active);
  const row = (l = {}) => `<tr>
      ${usable.length ? `<td style="width:150px"><select name="item_id"><option value="">-</option>${usable.map((i) => opt(i.id, i.name, l.item_id)).join("")}</select></td>` : ""}
      <td><input name="description" value="${esc(l.description)}" placeholder="Description"></td>
      ${IN ? `<td style="width:90px"><input name="hsn_sac" value="${esc(l.hsn_sac)}" placeholder="HSN/SAC"></td>` : ""}
      <td style="width:75px"><input name="quantity" type="number" step="any" min="0" value="${esc(num(l.quantity ?? 1))}"></td>
      <td style="width:110px"><input name="unit_price" type="number" step="any" min="0" value="${esc(l.unit_price)}"></td>
      <td style="width:170px"><select name="account_id">${lineAccounts.map((a) => opt(a.id, `${a.code} ${a.name}`, l.account_id || defaultAcct?.id)).join("")}</select></td>
      <td style="width:140px"><select name="tax_rate_id"><option value="">No tax</option>${taxes.map((t) => opt(t.id, t.name, l.tax_rate_id)).join("")}</select></td>
      <td class="num" style="width:105px" data-amt></td>
      <td style="width:30px"><button type="button" class="link" data-del title="Remove line">✕</button></td></tr>`;
  const html = `<div class="table-wrap"><table class="lines"><thead><tr>${usable.length ? "<th>Item</th>" : ""}<th>Description</th>${IN ? "<th>HSN/SAC</th>" : ""}<th>Qty</th><th>Price</th><th>Account</th><th>${IN ? "GST" : "Tax"}</th><th class="num">Amount</th><th></th></tr></thead>
      <tbody id="lines">${lines.map(row).join("")}</tbody></table></div>
      <button type="button" id="addLine" style="margin-top:.5rem">+ Add line</button>`;
  const bind = (curOf, onChange = () => {}) => {
    const tbody = document.getElementById("lines");
    const recalc = () => {
      let sub = 0, tax = 0;
      tbody.querySelectorAll("tr").forEach((tr) => {
        const q = num(tr.querySelector("[name=quantity]").value), p = num(tr.querySelector("[name=unit_price]").value);
        const line = Math.round(q * p * 100) / 100;
        const rate = num(taxes.find((t) => String(t.id) === tr.querySelector("[name=tax_rate_id]").value)?.rate);
        sub += line; tax += Math.round(line * rate) / 100;
        tr.querySelector("[data-amt]").textContent = money(line, curOf());
      });
      onChange(sub, tax);
    };
    tbody.addEventListener("input", recalc);
    tbody.addEventListener("change", (e) => {
      if (e.target.name !== "item_id") return;
      const it = usable.find((i) => String(i.id) === e.target.value);
      if (!it) return;
      const tr = e.target.closest("tr"), set = (n, v) => { const el = tr.querySelector(`[name=${n}]`); if (el && v !== null && v !== undefined) el.value = v; };
      set("description", it.name); set("hsn_sac", it.hsn_sac);
      set("unit_price", sale ? it.sale_price : it.purchase_price);
      set("account_id", sale ? it.income_account_id : it.expense_account_id);
      set("tax_rate_id", it.tax_rate_id ?? "");
      recalc();
    });
    tbody.addEventListener("click", (e) => { if (e.target.dataset.del !== undefined && tbody.rows.length > 1) { e.target.closest("tr").remove(); recalc(); } });
    document.getElementById("addLine").onclick = () => { tbody.insertAdjacentHTML("beforeend", row()); recalc(); };
    recalc();
    return { recalc, read: () => [...tbody.rows].map((tr) => {
      const g = (n) => tr.querySelector(`[name=${n}]`)?.value || null;
      return { item_id: Number(g("item_id")) || null, description: g("description"), hsn_sac: g("hsn_sac"), quantity: g("quantity") || "1",
               unit_price: g("unit_price"), account_id: Number(g("account_id")) || null, tax_rate_id: Number(g("tax_rate_id")) || null };
    }).filter((l) => l.description || l.item_id || l.unit_price) };
  };
  return { html, bind };
}

async function viewDocForm(path, id, params = new URLSearchParams()) {
  const cfg = DOCS[path];
  const [contacts, items] = await Promise.all([api(`/contacts?kind=${cfg.party}`), loadItems()]);
  const existing = id ? await api(`/${path}/${id}`) : null;
  const o = S.org, IN = o.country === "IN";
  if (!contacts.length) {
    shell(path, `<h1>New ${cfg.one}</h1><div class="panel empty">Add a ${cfg.party} first. <a href="#/contacts/new">Add contact</a></div>`);
    return;
  }
  let d = existing;
  let originals = [];
  if (!d) {
    d = { issue_date: today(), lines: [{ quantity: 1 }], contact: {} };
    const from = params.get("original");
    if (cfg.orig && from) {
      const src = await api(`/${cfg.orig}/${from}`);
      d = { ...d, original_id: src.id, contact: src.contact, lines: src.lines.map((l) => ({ ...l, quantity: l.quantity })) };
    }
  }
  if (cfg.orig) originals = (await api(`/${cfg.orig}`)).filter((x) => !["draft", "void"].includes(x.status));
  const editor = lineEditor({ IN, sale: cfg.sale, lines: d.lines, items });
  const tds = S.meta.tds_sections || {};
  shell(path, `<h1>${existing ? `Edit ${esc(existing.number)}` : `New ${cfg.one}`}</h1>
    <form id="f"><div class="panel"><div class="grid">
      <div><label>${cap(cfg.party)}</label><select name="contact_id" id="contact">${contacts.map((c) => opt(c.id, c.name, d.contact?.id)).join("")}</select></div>
      <div><label>${cap(cfg.one)} date</label><input type="date" name="issue_date" value="${esc(d.issue_date)}" required></div>
      <div><label>${cfg.type === "quote" ? "Valid until" : "Due date"} (default +30 days)</label><input type="date" name="due_date" value="${esc(d.due_date || "")}"></div>
      <div><label>${cfg.type === "bill" ? "Vendor bill #" : "Reference"}</label><input name="reference" value="${esc(d.reference || "")}"></div>
      ${cfg.orig && !existing ? `<div><label>Against ${cfg.orig === "invoices" ? "invoice" : "bill"}</label><select name="original_id" id="orig"><option value="">None (general credit)</option>${originals.map((x) => opt(x.id, `${x.number} · ${x.contact.name} · ${money(x.total, x.currency)}`, d.original_id)).join("")}</select></div>` : ""}
      <div id="fxBox"><label id="fxLbl">Exchange rate</label><input name="exchange_rate" type="number" step="any" min="0" value="${esc(existing ? d.exchange_rate : "")}"></div>
      ${IN ? `<div><label>Place of supply</label><select name="place_of_supply"><option value="">Auto (from contact)</option>${Object.entries(statesFor("IN")).map(([k, v]) => opt(k, `${k} - ${v}`, d.place_of_supply)).join("")}</select></div>` : ""}
      ${IN && cfg.type === "bill" ? `<div><label>TDS section</label><select name="tds_section" id="tdsSec"><option value="">No TDS</option>${Object.entries(tds).map(([k, v]) => opt(k, `${k} · ${v.name} (${v.rate}%)`, d.tds_section)).join("")}</select></div>
        <div><label>TDS rate %</label><input name="tds_rate" id="tdsRate" type="number" step="any" min="0" max="100" value="${esc(d.tds_rate || "")}"></div>` : ""}
      ${IN && ["invoice", "bill", "quote"].includes(cfg.type) ? `<div><label>TCS (income tax, s.206C)</label><select name="tcs_section" id="tcsSec"><option value="">No TCS</option>${Object.entries(S.meta.tcs_sections || {}).map(([k, v]) => opt(k, `${k} · ${v.name} (${v.rate}%)`, d.tcs_section)).join("")}</select></div>
        <div id="tcsRateBox"><label>TCS rate %</label><input name="tcs_rate" id="tcsRate" type="number" step="any" min="0" max="100" value="${esc(d.tcs_rate || "")}"></div>` : ""}
      ${IN && ["invoice", "bill", "quote"].includes(cfg.type) ? `<div style="align-self:end"><label class="check" title="${cfg.sale ? "Your customer pays the GST (e.g. goods transport, legal services to a business)" : "You pay the GST instead of the supplier (e.g. legal fees, freight, unregistered suppliers in notified cases)"}"><input type="checkbox" name="reverse_charge" id="rcm" ${d.reverse_charge ? "checked" : ""}> Reverse charge: ${cfg.sale ? "customer pays the GST" : "we pay the GST"}</label></div>` : ""}
      <div style="align-self:end"><label class="check"><input type="checkbox" name="round_off" ${num(d.round_off) || (!existing && IN) ? "checked" : ""}> Round total to nearest whole ${o.base_currency === "INR" ? "rupee" : "unit"}</label></div>
    </div></div>
    <div class="panel">${editor.html}
      <div class="totals"><div><span>Subtotal</span><span id="sub"></span></div><div><span id="taxLbl">Tax (estimate)</span><span id="tax"></span></div><div id="tcsRow" style="display:none"><span>TCS</span><span id="tcs"></span></div><div class="grand"><span>Total</span><span id="tot"></span></div></div>
    </div>
    <div class="panel"><label>Notes / terms</label><textarea name="notes">${esc(d.notes || "")}</textarea></div>
    <div class="toolbar"><button type="submit" name="act" value="draft">Save draft</button><button class="primary" type="submit" name="act" value="post">${cfg.type === "quote" ? "Save quote" : "Save & approve"}</button><a href="#/${path}">Cancel</a></div></form>`);

  const contactSel = document.getElementById("contact");
  const curOf = () => contacts.find((c) => String(c.id) === contactSel.value)?.currency || o.base_currency;
  const ed = editor.bind(curOf, (sub, tax) => {
    const rcm = document.getElementById("rcm")?.checked;
    const charged = rcm ? 0 : tax;
    const tcs = Math.round((sub + charged) * num(document.getElementById("tcsRate")?.value)) / 100;
    document.getElementById("sub").textContent = money(sub, curOf());
    document.getElementById("tax").textContent = money(tax, curOf());
    document.getElementById("taxLbl").textContent = rcm ? "GST under reverse charge (not in total)" : "Tax (estimate)";
    document.getElementById("tcsRow").style.display = tcs ? "" : "none";
    document.getElementById("tcs").textContent = money(tcs, curOf());
    document.getElementById("tot").textContent = money(sub + charged + tcs, curOf());
    const foreign = curOf() !== o.base_currency && !document.getElementById("orig")?.value;
    document.getElementById("fxBox").style.display = foreign ? "" : "none";
    document.getElementById("fxLbl").textContent = `Exchange rate: 1 ${curOf()} = ? ${o.base_currency}`;
  });
  contactSel.onchange = ed.recalc;
  const origSel = document.getElementById("orig");
  if (origSel) origSel.onchange = () => { const x = originals.find((r) => String(r.id) === origSel.value); if (x) contactSel.value = x.contact.id; ed.recalc(); };
  const sec = document.getElementById("tdsSec");
  if (sec) sec.onchange = () => { document.getElementById("tdsRate").value = tds[sec.value]?.rate || ""; };
  const tsec = document.getElementById("tcsSec");
  if (tsec) {
    const show = () => (document.getElementById("tcsRateBox").style.display = tsec.value ? "" : "none");
    tsec.onchange = () => { document.getElementById("tcsRate").value = S.meta.tcs_sections[tsec.value]?.rate || ""; show(); ed.recalc(); };
    document.getElementById("tcsRate").oninput = ed.recalc;
    show();
  }
  const rcmBox = document.getElementById("rcm");
  if (rcmBox) rcmBox.onchange = ed.recalc;

  document.getElementById("f").onsubmit = run(async (e) => {
    e.preventDefault();
    const act = e.submitter?.value || "draft";
    const f = formData(e.target);
    const body = { contact_id: Number(f.contact_id), issue_date: f.issue_date, due_date: f.due_date, reference: f.reference,
                   notes: f.notes, place_of_supply: f.place_of_supply, round_off: f.round_off, lines: ed.read(),
                   exchange_rate: curOf() !== o.base_currency && !f.original_id ? f.exchange_rate : null };
    if (!body.lines.length) throw new Error("Add at least one line");
    if (cfg.type === "bill" && IN) Object.assign(body, { tds_section: f.tds_section, tds_rate: f.tds_section ? f.tds_rate : null });
    if (IN && ["invoice", "bill", "quote"].includes(cfg.type)) Object.assign(body, {
      reverse_charge: !!f.reverse_charge, tcs_section: f.tcs_section, tcs_rate: f.tcs_section ? f.tcs_rate : null });
    if (f.original_id) body.original_id = Number(f.original_id);
    let doc;
    if (existing) {
      doc = await api(`/${path}/${existing.id}`, { method: "PUT", body });
      if (act === "post" && cfg.type !== "quote") doc = await api(`/${path}/${doc.id}/post`, { method: "POST" });
    } else {
      doc = await api(`/${path}${act === "post" && cfg.type !== "quote" ? "?post=true" : ""}`, { method: "POST", body });
    }
    toast(`${doc.number} ${act === "post" && cfg.type !== "quote" ? "approved" : "saved"}`);
    go(`#/${path}/${doc.id}`);
  });
}

const TAX_NAMES = { output_cgst: "CGST", output_sgst: "SGST", output_igst: "IGST", input_cgst: "CGST", input_sgst: "SGST", input_igst: "IGST", sales_tax_payable: "Sales tax", capitalize: "Sales tax" };
// The printable document itself. pub = the customer's view-only copy (no links into the app).
function docPanel(d, cfg, o, pub = false) {
  const c = d.contact, IN = o.country === "IN", cur = d.currency, incoming = !cfg.sale;
  const taxLines = {};
  d.lines.forEach((l) => Object.entries(l.tax_detail).forEach(([k, v]) => { const n = TAX_NAMES[k] || k; taxLines[n] = (taxLines[n] || 0) + num(v); }));
  const docName = { invoice: IN && o.tax_id ? "Tax Invoice" : "Invoice", bill: "Bill", quote: IN ? "Quotation" : "Quote", credit_note: "Credit Note", debit_note: "Debit Note" }[cfg.type];
  const title = d.status === "draft" && cfg.type !== "quote" ? `Draft ${cfg.one}` : `${docName} ${esc(d.number)}`;
  const addr = (x) => [x.address, [x.city, stateName(x.country, x.state_code), x.postal_code].filter(Boolean).join(", ")].filter(Boolean).join("\n");
  const from = incoming ? c : o, to = incoming ? o : c;
  const taxIdLabel = (x) => (x.country === "IN" ? "GSTIN: " : x.country === "US" ? "EIN: " : "Tax ID: ");
  return `<div class="panel doc">
      <div class="doc-head">
        <div><h1 style="margin-bottom:.25rem">${title}</h1>${statusBadge(d)}
          <div class="who" style="margin-top:.75rem"><b>${esc(from.name)}</b>
${esc(addr(from))}
${esc(from.tax_id ? taxIdLabel(from) + from.tax_id : "")}${!incoming && o.email ? "\n" + esc(o.email) : ""}${!incoming && o.phone ? " · " + esc(o.phone) : ""}</div></div>
        <div class="who"><span class="muted">${incoming ? "Billed to" : "Bill to"}</span>
<b>${esc(to.name)}</b>
${esc(addr(to))}
${esc(to.tax_id ? taxIdLabel(to) + to.tax_id : "")}</div>
        <div><table style="width:auto">
          <tr><td class="muted">Date</td><td>${esc(d.issue_date)}</td></tr>
          <tr><td class="muted">${cfg.type === "quote" ? "Valid until" : "Due"}</td><td>${esc(d.due_date)}</td></tr>
          ${d.reference ? `<tr><td class="muted">Reference</td><td>${esc(d.reference)}</td></tr>` : ""}
          ${d.original_number ? `<tr><td class="muted">Against</td><td>${pub ? esc(d.original_number) : `<a href="#/${cfg.orig}/${d.original_id}">${esc(d.original_number)}</a>`}</td></tr>` : ""}
          ${IN && ["invoice", "bill", "credit_note", "debit_note", "quote"].includes(cfg.type) ? `<tr><td class="muted">Reverse charge</td><td>${d.reverse_charge ? "<b>Yes</b>" : "No"}</td></tr>` : ""}
          ${d.transport?.vehicle_no ? `<tr><td class="muted">Vehicle</td><td>${esc(d.transport.vehicle_no)}</td></tr>` : ""}
          ${d.transport?.ewb_no ? `<tr><td class="muted">E-way bill</td><td>${esc(d.transport.ewb_no)}</td></tr>` : ""}
          ${IN && d.place_of_supply ? `<tr><td class="muted">Place of supply</td><td>${esc(d.place_of_supply)} - ${esc(stateName("IN", d.place_of_supply))}</td></tr>` : ""}
          ${cur !== o.base_currency ? `<tr><td class="muted">Exchange rate</td><td>1 ${esc(cur)} = ${esc(d.exchange_rate)} ${esc(o.base_currency)}</td></tr>` : ""}
        </table></div>
      </div>
      <div class="table-wrap"><table style="margin-top:1rem"><thead><tr><th>#</th><th>Description</th>${IN ? "<th>HSN/SAC</th>" : ""}<th class="num">Qty</th><th class="num">Rate</th><th class="num">Tax</th><th class="num">Amount</th></tr></thead><tbody>
        ${d.lines.map((l) => `<tr><td>${l.position}</td><td>${esc(l.description)}</td>${IN ? `<td>${esc(l.hsn_sac || "")}</td>` : ""}<td class="num">${esc(num(l.quantity))} ${esc(l.unit || "")}</td><td class="num">${money(l.unit_price, cur)}</td><td class="num">${money(l.tax_amount, cur)}</td><td class="num">${money(l.amount, cur)}</td></tr>`).join("")}
      </tbody></table></div>
      <div class="totals">
        <div><span>Subtotal</span><span>${money(d.subtotal, cur)}</span></div>
        ${Object.entries(taxLines).map(([k, v]) => `<div><span>${esc(k)}${d.reverse_charge ? " (reverse charge)" : ""}</span><span>${d.reverse_charge ? `<span class="muted">${money(v, cur)}</span>` : money(v, cur)}</span></div>`).join("")}
        ${num(d.tcs_amount) ? `<div><span>TCS ${esc(d.tcs_section || "")} @ ${esc(num(d.tcs_rate))}%</span><span>${money(d.tcs_amount, cur)}</span></div>` : ""}
        ${num(d.round_off) ? `<div><span>Round off</span><span>${money(d.round_off, cur)}</span></div>` : ""}
        <div class="grand"><span>Total</span><span>${money(d.total, cur)}</span></div>
        ${num(d.tds_amount) ? `<div><span>TDS ${esc(d.tds_section || "")} ${d.tds_rate ? `@ ${esc(num(d.tds_rate))}%` : ""}</span><span>−${money(d.tds_amount, cur)}</span></div>` : ""}
        ${num(d.amount_credited) ? `<div><span>Credits applied</span><span>−${money(d.amount_credited, cur)}</span></div>` : ""}
        ${num(d.amount_paid) ? `<div><span>${cfg.orig ? "Refunded" : "Paid"}</span><span>−${money(d.amount_paid, cur)}</span></div>` : ""}
        ${cfg.type !== "quote" ? `<div><b>${cfg.orig ? "Credit remaining" : "Amount due"}</b><b>${money(d.amount_due, cur)}</b></div>` : ""}
      </div>
      <p class="muted" style="text-align:right;margin:.25rem 0 0"><i>${esc(amountInWords(d.total, cur))}</i></p>
      ${d.reverse_charge ? `<p style="margin-top:.75rem"><b>Tax is payable on reverse charge basis.</b> ${cfg.sale ? "The recipient pays the GST shown to the government; it is not included in the total." : "We pay the GST shown to the government and claim it as input tax credit."}</p>` : ""}
      ${d.notes ? `<p class="who" style="margin-top:1rem">${esc(d.notes)}</p>` : ""}
      ${pub ? "" : `${d.converted_to_id ? `<p class="no-print">Converted to <a href="#/invoices/${d.converted_to_id}">invoice</a>.</p>` : ""}
      ${d.recurring_id ? `<p class="muted no-print">Created from a <a href="#/recurring">recurring schedule</a>.</p>` : ""}
      ${d.emailed_at ? `<p class="muted no-print">Emailed ${esc(new Date(d.emailed_at).toLocaleString())}</p>` : ""}`}
    </div>`;
}
async function viewDoc(path, id) {
  const cfg = DOCS[path];
  const d = await api(`/${path}/${id}`);
  const o = S.org, c = d.contact, IN = o.country === "IN";
  const cur = d.currency;
  const open = ["open", "partial"].includes(d.status);
  const A = [];
  if (canWrite()) {
    if (d.status === "draft") A.push(`<button data-go="#/${path}/${d.id}/edit">Edit</button>`, cfg.type !== "quote" ? `<button class="primary" id="post">Approve</button>` : "", `<button class="danger" id="del">Delete draft</button>`);
    if (cfg.type === "quote") {
      if (d.status === "sent") A.push(`<button data-go="#/${path}/${d.id}/edit">Edit</button>`);
      if (["draft", "sent", "accepted"].includes(d.status)) A.push(`<button class="primary" id="convert">Convert to invoice</button>`);
      if (["draft", "sent"].includes(d.status)) A.push(`<button id="accept">Mark accepted</button>`, `<button id="decline">Mark declined</button>`);
    }
    if (open && ["invoice", "bill"].includes(cfg.type)) A.push(`<button class="primary" id="pay">Record ${cfg.type === "bill" ? "payment" : "receipt"}</button>`);
    if (open && cfg.orig) A.push(`<button class="primary" id="apply">Apply to ${cfg.orig === "invoices" ? "invoice" : "bill"}</button>`, `<button id="pay">Record ${cfg.type === "credit_note" ? "refund" : "refund received"}</button>`);
    if (cfg.type === "invoice" && open) A.push(`<button id="paylink">Online payment link</button>`, `<button id="newcn">Credit note</button>`);
    if (cfg.type === "bill" && open) A.push(`<button id="newdn">Debit note</button>`);
    if (IN && cfg.type === "invoice" && d.status !== "void") A.push(`<button id="transport">Transport / e-way bill</button>`);
    if (shareable(cfg, d)) A.push(`<button class="wa" id="wa">WhatsApp</button>`);
    if (cfg.sale && d.status !== "draft" && d.status !== "void") A.push(`<button id="email">Email${d.emailed_at ? " again" : ""}</button>`);
    if (["open", "partial", "paid"].includes(d.status)) A.push(`<button class="danger" id="void">Void</button>`);
  }
  if (IN && cfg.type === "invoice" && d.status !== "draft" && d.status !== "void") A.push(`<button id="einv">e-Invoice JSON</button>`);
  if (IN && cfg.type === "invoice" && d.status !== "draft" && d.status !== "void" && isGoods(d)) A.push(`<button id="ewb">E-way bill JSON</button>`);
  A.push(`<button data-act="print">Print / PDF</button>`);
  shell(path, `<div class="toolbar no-print"><a href="#/${path}">← ${cfg.many}</a><span class="grow"></span>${A.join("")}</div>
    ${docPanel(d, cfg, o)}
    ${d.payments.length ? `<div class="panel no-print"><h2 style="margin-top:0">Payments</h2><div class="table-wrap"><table><thead><tr><th>Number</th><th>Date</th><th>Method</th><th>Status</th><th class="num">Amount</th><th></th></tr></thead><tbody>
      ${d.payments.map((p) => `<tr><td>${esc(p.number)}</td><td>${esc(p.date)}</td><td>${esc(p.method || "")} ${esc(p.reference || "")}</td><td><span class="badge ${p.status === "void" ? "void" : "paid"}">${esc(p.status)}</span></td><td class="num">${money(p.amount, cur)}</td>
        <td class="right">${canWrite() && p.status !== "void" ? `<button class="link" data-voidpay="${p.id}">Void</button>` : ""}</td></tr>`).join("")}
      </tbody></table></div></div>` : ""}
    ${IN && cfg.type === "invoice" && ewbNeeded(d) && !d.transport?.ewb_no ? `<div class="panel no-print warn">This invoice moves goods worth more than ₹50,000, so an e-way bill is needed before dispatch. ${d.transport?.distance_km != null && (d.transport.vehicle_no || d.transport.transporter_id) ? `Download the <b>E-way bill JSON</b>, upload it on the e-way bill portal, then add the number under <b>Transport / e-way bill</b>.` : `Add the transport details under <b>Transport / e-way bill</b>.`}</div>` : ""}
    ${canWrite() && d.share_token ? `<div class="panel no-print"><h2 style="margin-top:0">Customer link</h2>
      <p class="muted">Anyone with this link can view and print this ${esc(cfg.one)}. They cannot see anything else in your books.</p>
      <p><a href="/i/${esc(d.share_token)}" target="_blank" rel="noopener" id="shareUrl">${esc(location.origin)}/i/${esc(d.share_token)}</a></p>
      <div class="toolbar"><button id="copyShare">Copy link</button><button class="danger" id="unshare">Stop sharing</button></div></div>` : ""}
    <div id="links"></div>
    ${d.journal_entry_id ? `<p class="muted no-print">Journal entry: <a href="#/journals/${d.journal_entry_id}">view posting</a></p>` : ""}`);

  const reload = () => viewDoc(path, id);
  const on = (eid, fn) => { const el = document.getElementById(eid); if (el) el.onclick = run(fn); };
  on("post", async () => { await api(`/${path}/${d.id}/post`, { method: "POST" }); toast("Approved and posted to the ledger"); reload(); });
  on("del", async () => { if (!confirm("Delete this draft?")) return; await api(`/${path}/${d.id}`, { method: "DELETE" }); go(`#/${path}`); });
  on("void", async () => { if (!confirm(`Void ${d.number}? A reversing journal entry will be posted.`)) return; await api(`/${path}/${d.id}/void`, { method: "POST" }); toast("Voided"); reload(); });
  on("pay", async () => paymentDialog(path, d));
  on("accept", async () => { await api(`/${path}/${d.id}/status`, { method: "POST", body: { status: "accepted" } }); reload(); });
  on("decline", async () => { await api(`/${path}/${d.id}/status`, { method: "POST", body: { status: "declined" } }); reload(); });
  on("convert", async () => { const inv = await api(`/${path}/${d.id}/convert`, { method: "POST" }); toast(`Draft invoice created`); go(`#/invoices/${inv.id}`); });
  on("newcn", async () => go(`#/credit-notes/new?original=${d.id}`));
  on("newdn", async () => go(`#/debit-notes/new?original=${d.id}`));
  on("einv", async () => download(`einvoice-${d.number}.json`, await api(`/invoices/${d.id}/einvoice`)));
  on("ewb", async () => download(`ewaybill-${d.number}.json`, await api(`/invoices/${d.id}/ewaybill`)));
  on("transport", async () => transportDialog(d, reload));
  const waBtn = document.getElementById("wa");
  if (waBtn) waBtn.onclick = () => shareOnWhatsApp(path, d, reload);
  on("copyShare", async () => { await navigator.clipboard.writeText(document.getElementById("shareUrl").textContent); toast("Link copied"); });
  on("unshare", async () => {
    if (!confirm("Stop sharing? The old link will stop working.")) return;
    await api(`/${path}/${d.id}/share`, { method: "DELETE" }); toast("Link turned off"); reload();
  });
  on("email", async () => dialog(`<form><h2 style="margin-top:0">Email ${esc(d.number)}</h2>
      <div class="field"><label>To</label><input name="to" type="email" value="${esc(c.email || "")}" required></div>
      <div class="field"><label>Subject (optional)</label><input name="subject"></div>
      <div class="field"><label>Message (optional)</label><textarea name="message"></textarea></div>
      ${cfg.type === "invoice" ? `<p class="muted">If you have an online payment link for this invoice, it is included automatically.</p>` : ""}
      <div class="toolbar"><button class="primary">Send</button><button type="button" data-close>Cancel</button></div></form>`,
    async (f) => { const r = await api(`/${path}/${d.id}/email`, { method: "POST", body: f }); toast(r.delivered ? `Sent to ${r.sent_to}` : `Saved for ${r.sent_to} (email server not configured; see README)`); reload(); }));
  on("paylink", async () => {
    const gws = (await api("/payment-gateways")).filter((g) => g.active);
    if (!gws.length) { toast("Connect Stripe or Razorpay in Settings first", true); return; }
    const r = await api(`/invoices/${d.id}/payment-link${gws.length > 1 ? `?provider=${gws[0].provider}` : ""}`, { method: "POST" });
    await navigator.clipboard?.writeText(r.url).catch(() => {});
    toast("Payment link copied"); reload();
  });
  on("apply", async () => {
    const targets = (await api(`/${cfg.orig}?contact_id=${c.id}`)).filter((x) => ["open", "partial"].includes(x.status) && x.currency === cur);
    if (!targets.length) { toast(`No open ${cfg.orig} for ${c.name} in ${cur}`, true); return; }
    dialog(`<form><h2 style="margin-top:0">Apply ${esc(d.number)}</h2><p class="muted">Available: ${money(d.amount_due, cur)}</p>
      <div class="field"><label>Apply to</label><select name="target_id">${targets.map((x) => opt(x.id, `${x.number} · due ${money(x.amount_due, cur)}`)).join("")}</select></div>
      <div class="field"><label>Amount</label><input name="amount" type="number" step="any" min="0.01" value="${esc(Math.min(num(d.amount_due), num(targets[0].amount_due)))}" required></div>
      <div class="toolbar"><button class="primary">Apply</button><button type="button" data-close>Cancel</button></div></form>`,
    async (f) => { await api(`/${path}/${d.id}/apply`, { method: "POST", body: { target_id: Number(f.target_id), amount: f.amount } }); toast("Credit applied"); reload(); });
  });
  $app.querySelectorAll("[data-voidpay]").forEach((b) => (b.onclick = run(async () => {
    if (!confirm("Void this payment?")) return;
    await api(`/payments/${b.dataset.voidpay}/void`, { method: "POST" }); toast("Payment voided"); reload();
  })));
  if (cfg.type === "invoice") {
    const links = await api(`/invoices/${d.id}/payment-links`).catch(() => []);
    if (links.length) document.getElementById("links").innerHTML = `<div class="panel no-print"><h2 style="margin-top:0">Online payment links</h2><table>
      ${links.map((l) => `<tr><td>${esc(l.provider)}</td><td><a href="${esc(l.url)}" target="_blank" rel="noopener">${esc(l.url)}</a></td><td><span class="badge ${l.status === "paid" ? "paid" : l.status === "active" ? "open" : "void"}">${esc(l.status)}</span></td></tr>`).join("")}</table></div>`;
  }
}

const isGoods = (d) => d.lines.some((l) => !(l.hsn_sac || "").startsWith("99"));
function ewbNeeded(d) {
  if (["draft", "void"].includes(d.status)) return false;
  const goods = d.lines.filter((l) => !(l.hsn_sac || "").startsWith("99")).reduce((t, l) => t + num(l.amount) + num(l.tax_amount), 0);
  return goods * num(d.exchange_rate) > 50000;
}
function transportDialog(d, done) {
  const t = d.transport || {};
  dialog(`<form><h2 style="margin-top:0">Transport / e-way bill: ${esc(d.number)}</h2>
    <div class="grid">
      <div><label>Mode</label><select name="mode">${[["road", "Road"], ["rail", "Rail"], ["air", "Air"], ["ship", "Ship"]].map(([k, l]) => opt(k, l, t.mode || "road")).join("")}</select></div>
      <div><label>Distance (km)</label><input name="distance_km" type="number" min="0" max="4000" value="${esc(t.distance_km ?? "")}"></div>
      <div><label>Vehicle number</label><input name="vehicle_no" placeholder="MH12AB1234" value="${esc(t.vehicle_no || "")}"></div>
      <div><label>Vehicle type</label><select name="vehicle_type">${opt("regular", "Regular", t.vehicle_type)}${opt("odc", "Over-dimensional cargo", t.vehicle_type)}</select></div>
      <div><label>Transporter ID (GSTIN/TRANSIN)</label><input name="transporter_id" maxlength="15" value="${esc(t.transporter_id || "")}"></div>
      <div><label>Transporter name</label><input name="transporter_name" value="${esc(t.transporter_name || "")}"></div>
      <div><label>LR / RR / AWB number</label><input name="doc_no" value="${esc(t.doc_no || "")}"></div>
      <div><label>Its date</label><input name="doc_date" type="date" value="${esc(t.doc_date || "")}"></div>
      <div><label>E-way bill number (after generating)</label><input name="ewb_no" inputmode="numeric" maxlength="12" value="${esc(t.ewb_no || "")}"></div>
      <div><label>E-way bill date</label><input name="ewb_date" type="date" value="${esc(t.ewb_date || "")}"></div>
    </div>
    <p class="muted">Give the vehicle number, or the transporter ID if the transporter will add the vehicle (Part B) later. These details do not change the accounts, so they can be added after approval.</p>
    <div class="toolbar"><button class="primary">Save</button><button type="button" data-close>Cancel</button></div></form>`,
  async (f) => {
    f.distance_km = f.distance_km === null ? null : Number(f.distance_km);
    await api(`/invoices/${d.id}/transport`, { method: "PUT", body: f });
    toast("Transport details saved"); done();
  });
}

function paymentDialog(path, d) {
  const cfg = DOCS[path];
  const foreign = d.currency !== S.org.base_currency;
  const IN = S.org.country === "IN";
  const verb = cfg.type === "bill" ? "payment" : cfg.type === "invoice" ? "receipt" : "refund";
  dialog(`<form><h2 style="margin-top:0">Record ${verb}: ${esc(d.number)}</h2>
    <div class="field"><label>Date</label><input type="date" name="date" value="${today()}" required></div>
    <div class="field"><label>Amount (${esc(d.currency)})</label><input type="number" step="0.01" min="0.01" name="amount" value="${esc(d.amount_due)}" required></div>
    ${IN && cfg.type === "invoice" ? `<div class="field"><label>TDS deducted by customer (optional)</label><input type="number" step="0.01" min="0" name="tds_amount"></div>
      <div class="field"><label>GST TCS deducted by e-commerce operator (optional)</label><input type="number" step="0.01" min="0" name="tcs_amount"></div>
      <p class="muted" style="margin-top:0">Amount is what reached the bank. Deductions count towards the invoice and become tax credits.</p>` : ""}
    ${foreign ? `<div class="field"><label>Exchange rate on payment date (1 ${esc(d.currency)} = ? ${esc(S.org.base_currency)})</label><input type="number" step="any" name="exchange_rate" value="${esc(d.exchange_rate)}" required></div>` : ""}
    <div class="field"><label>${["bill", "credit_note"].includes(cfg.type) ? "Paid from" : "Deposit to"}</label><select name="bank_account_id">${banks().map((b) => opt(b.id, `${b.code} ${b.name}`, S.accounts.find((a) => a.system_key === "bank")?.id)).join("")}</select></div>
    <div class="field"><label>Method</label><select name="method">${["Bank transfer", "UPI", "ACH", "Wire", "Check", "Cash", "Card"].map((m) => opt(m, m)).join("")}</select></div>
    <div class="field"><label>Reference</label><input name="reference"></div>
    <div class="toolbar"><button class="primary">Save</button><button type="button" data-close>Cancel</button></div></form>`,
  async (f) => {
    f.bank_account_id = Number(f.bank_account_id);
    for (const k of ["tds_amount", "tcs_amount"]) if (f[k] == null) delete f[k];
    await api(`/${path}/${d.id}/payments`, { method: "POST", body: f });
    toast("Payment recorded"); viewDoc(path, d.id);
  });
}

// ---------- products & services ----------
async function viewItems() {
  const items = await loadItems(true);
  shell("items", `<div class="toolbar"><h1 class="grow" style="margin:0">Products & services</h1>${canWrite() ? `<button class="primary" data-go="#/items/new">New item</button>` : ""}</div>
    <p class="muted">Save what you sell or buy once, then pick it on invoices and bills. Stock items track quantity and value (weighted-average cost).</p>
    ${items.length ? `<div class="table-wrap"><table><thead><tr><th>Name</th><th>SKU</th><th>Type</th><th class="num">Sale price</th><th class="num">Cost</th><th class="num">On hand</th><th class="num">Stock value</th></tr></thead><tbody>
    ${items.map((i) => `<tr class="click" data-go="#/items/${i.id}"><td>${esc(i.name)} ${i.is_active ? "" : `<span class="badge void">inactive</span>`}</td><td>${esc(i.sku || "")}</td><td><span class="badge">${esc(i.kind.replace("_", "-"))}</span></td>
      <td class="num">${i.sale_price !== null ? money(i.sale_price) : ""}</td><td class="num">${i.purchase_price !== null ? money(i.purchase_price) : ""}</td>
      <td class="num ${i.kind === "inventory" && i.reorder_level !== null && num(i.qty_on_hand) <= num(i.reorder_level) ? "neg" : ""}">${i.kind === "inventory" ? `${esc(num(i.qty_on_hand))} ${esc(i.unit || "")}` : ""}</td><td class="num">${i.kind === "inventory" ? money(i.stock_value) : ""}</td></tr>`).join("")}
    </tbody></table></div>` : `<div class="panel empty">No items yet.</div>`}`);
}

async function viewItemForm(id, params = new URLSearchParams()) {
  const it = id ? await api(`/items/${id}`) : { kind: params.get("kind") === "inventory" ? "inventory" : "service", is_active: true };
  const IN = S.org.country === "IN";
  const acc = (types, sel) => `<option value="">Default</option>` + S.accounts.filter((a) => a.is_active && types.includes(a.type) && !["bank", "receivable", "payable", "tax", "inventory"].includes(a.subtype)).map((a) => opt(a.id, `${a.code} ${a.name}`, sel)).join("");
  const moves = id && it.kind === "inventory" ? await api(`/items/${id}/movements`) : [];
  shell("items", `<div class="toolbar"><a href="#/items">← Products & services</a><span class="grow"></span>${id && it.kind === "inventory" && canWrite() ? `<button id="adj">Adjust stock</button>` : ""}</div>
    <h1>${id ? esc(it.name) : "New item"}</h1>
    <form id="f" class="panel"><div class="grid">
      <div><label>Name</label><input name="name" value="${esc(it.name || "")}" required></div>
      <div><label>Type</label><select name="kind" ${id && it.kind === "inventory" ? "disabled" : ""}>${opt("service", "Service", it.kind)}${opt("inventory", "Stock item (track quantity)", it.kind)}${opt("non_inventory", "Non-stock product", it.kind)}</select></div>
      <div><label>SKU / code</label><input name="sku" value="${esc(it.sku || "")}"></div>
      <div><label>Unit</label><input name="unit" value="${esc(it.unit || "")}" placeholder="pcs, kg, hrs"></div>
      ${IN ? `<div><label>HSN / SAC</label><input name="hsn_sac" value="${esc(it.hsn_sac || "")}"></div>` : ""}
      <div><label>Sale price</label><input name="sale_price" type="number" step="any" min="0" value="${esc(it.sale_price ?? "")}"></div>
      <div><label>Purchase price</label><input name="purchase_price" type="number" step="any" min="0" value="${esc(it.purchase_price ?? "")}"></div>
      <div><label>${IN ? "GST" : "Sales tax"}</label><select name="tax_rate_id"><option value="">None</option>${S.taxRates.filter((t) => t.is_active).map((t) => opt(t.id, t.name, it.tax_rate_id)).join("")}</select></div>
      <div><label>Income account</label><select name="income_account_id">${acc(["income"], it.income_account_id)}</select></div>
      <div><label>Expense account</label><select name="expense_account_id">${acc(["expense", "asset"], it.expense_account_id)}</select></div>
      <div id="reorderBox"><label>Reorder level</label><input name="reorder_level" type="number" step="any" min="0" value="${esc(it.reorder_level ?? "")}"></div>
      <div style="align-self:end"><label class="check"><input type="checkbox" name="is_active" ${it.is_active ? "checked" : ""}> Active</label></div>
      <div style="grid-column:1/-1"><label>Description</label><textarea name="description">${esc(it.description || "")}</textarea></div>
    </div>${canWrite() ? `<div class="toolbar" style="margin-top:1rem"><button class="primary">Save</button></div>` : ""}</form>
    ${it.kind === "inventory" && id ? `<div class="panel"><h2 style="margin-top:0">Stock: ${esc(num(it.qty_on_hand))} ${esc(it.unit || "")} · ${money(it.stock_value)}</h2>
      ${moves.length ? `<div class="table-wrap"><table><thead><tr><th>Date</th><th>Source</th><th class="num">Qty</th><th class="num">Value</th><th class="num">Balance</th></tr></thead><tbody>
      ${moves.map((m) => `<tr><td>${esc(m.date)}</td><td>${esc(m.source_type)} ${esc(m.note || "")}</td><td class="num">${esc(num(m.qty))}</td><td class="num">${money(m.value)}</td><td class="num">${esc(num(m.balance_qty))}</td></tr>`).join("")}</tbody></table></div>` : `<p class="muted">No movements yet. Record opening stock with "Adjust stock", or enter a bill.</p>`}</div>` : ""}`);
  const kind = $app.querySelector("[name=kind]");
  const toggle = () => (document.getElementById("reorderBox").style.display = (kind.value === "inventory" ? "" : "none"));
  kind.onchange = toggle; toggle();
  document.getElementById("f").onsubmit = run(async (e) => {
    e.preventDefault();
    const f = formData(e.target);
    if (id) f.kind = it.kind;
    ["income_account_id", "expense_account_id", "tax_rate_id"].forEach((k) => (f[k] = f[k] ? Number(f[k]) : null));
    const saved = await api(id ? `/items/${id}` : "/items", { method: id ? "PUT" : "POST", body: f });
    S.items = null; toast("Item saved"); go(`#/items/${saved.id}`);
  });
  const adj = document.getElementById("adj");
  const adjAcct = S.accounts.find((a) => a.system_key === "inventory_adjustment");
  const equity = S.accounts.filter((a) => a.type === "equity" && a.is_active && a.system_key !== "retained_earnings");
  if (adj) adj.onclick = () => dialog(`<form><h2 style="margin-top:0">Adjust stock: ${esc(it.name)}</h2>
      <div class="field"><label>Date</label><input type="date" name="date" value="${today()}" required></div>
      <div class="field"><label>Quantity change (+ to add, − to remove)</label><input type="number" step="any" name="qty_change" required></div>
      <div class="field"><label>Unit cost (for additions; default is average cost)</label><input type="number" step="any" min="0" name="unit_cost"></div>
      <div class="field"><label>Reason</label><select name="account_id">
        ${adjAcct ? opt(adjAcct.id, "Count difference, damage or theft (profit & loss)", moves.length ? adjAcct.id : "") : ""}
        ${equity.map((a) => opt(a.id, `Opening stock you already owned (${a.name})`, moves.length ? "" : equity[0].id)).join("")}</select></div>
      <div class="field"><label>Note</label><input name="reason" placeholder="e.g. stock count 31 March"></div>
      <div class="toolbar"><button class="primary">Save</button><button type="button" data-close>Cancel</button></div></form>`,
  async (f) => { f.account_id = Number(f.account_id) || null; await api(`/items/${id}/adjust`, { method: "POST", body: f }); S.items = null; toast("Stock adjusted"); viewItemForm(id); });
}

// ---------- recurring invoices ----------
async function viewRecurring() {
  const rows = await api("/recurring");
  shell("recurring", `<div class="toolbar"><h1 class="grow" style="margin:0">Recurring invoices</h1>
      ${canWrite() ? `<button id="runNow">Create due invoices now</button><button class="primary" data-go="#/recurring/new">New schedule</button>` : ""}</div>
    <p class="muted">Invoices are created automatically on schedule. They can be approved and emailed automatically too.</p>
    ${rows.length ? `<div class="table-wrap"><table><thead><tr><th>Name</th><th>Customer</th><th>Every</th><th>Next</th><th>Created</th><th>Status</th></tr></thead><tbody>
    ${rows.map((r) => `<tr class="click" data-go="#/recurring/${r.id}"><td>${esc(r.name)}</td><td>${esc(r.contact.name)}</td><td>${r.interval > 1 ? r.interval + " " : ""}${esc(r.frequency)}${r.interval > 1 ? "s" : ""}</td><td>${r.active ? esc(r.next_date) : "-"}</td><td>${r.occurrences}</td>
      <td>${r.active ? `<span class="badge open">active</span>` : `<span class="badge void">stopped</span>`} ${r.last_error ? `<span class="badge overdue" title="${esc(r.last_error)}">error</span>` : ""}</td></tr>`).join("")}
    </tbody></table></div>` : `<div class="panel empty">No schedules yet.</div>`}`);
  const b = document.getElementById("runNow");
  if (b) b.onclick = run(async () => { const r = await api("/recurring/run", { method: "POST" }); toast(`${r.created.length} invoice(s) created`); viewRecurring(); });
}

async function viewRecurringForm(id) {
  const [contacts, items] = await Promise.all([api("/contacts?kind=customer"), loadItems()]);
  if (!contacts.length) { shell("recurring", `<div class="panel empty">Add a customer first. <a href="#/contacts/new">Add contact</a></div>`); return; }
  const r = id ? (await api("/recurring")).find((x) => String(x.id) === String(id)) : null;
  const t = r?.template || {};
  const IN = S.org.country === "IN";
  const editor = lineEditor({ IN, sale: true, lines: t.lines || [{ quantity: 1 }], items });
  shell("recurring", `<div class="toolbar"><a href="#/recurring">← Recurring</a><span class="grow"></span>${r && canWrite() ? `<button class="danger" id="del">Delete schedule</button>` : ""}</div>
    <h1>${r ? esc(r.name) : "New recurring invoice"}</h1>
    ${r?.last_error ? `<div class="panel neg">Last run failed: ${esc(r.last_error)}</div>` : ""}
    <form id="f"><div class="panel"><div class="grid">
      <div><label>Schedule name</label><input name="name" value="${esc(r?.name || "")}" required placeholder="Monthly retainer"></div>
      <div><label>Customer</label><select name="contact_id">${contacts.map((c) => opt(c.id, c.name, r?.contact.id)).join("")}</select></div>
      <div><label>Repeat every</label><div style="display:flex;gap:.5rem"><input name="interval" aria-label="Repeat every (number)" type="number" min="1" max="36" value="${esc(r?.interval || 1)}" style="width:70px"><select name="frequency" aria-label="Repeat period">${["week", "month", "quarter", "year"].map((f) => opt(f, f + "(s)", r?.frequency || "month")).join("")}</select></div></div>
      <div><label>First invoice date</label><input type="date" name="start_date" value="${esc(r?.start_date || today())}" required></div>
      <div><label>End date (optional)</label><input type="date" name="end_date" value="${esc(r?.end_date || "")}"></div>
      <div><label>Payment terms (days)</label><input name="due_days" type="number" min="0" max="365" value="${esc(r?.due_days ?? 30)}"></div>
      <div style="align-self:end"><label class="check"><input type="checkbox" name="auto_approve" ${r?.auto_approve ? "checked" : ""}> Approve automatically</label></div>
      <div style="align-self:end"><label class="check"><input type="checkbox" name="auto_email" ${r?.auto_email ? "checked" : ""}> Email to customer automatically</label></div>
      <div style="align-self:end"><label class="check"><input type="checkbox" name="active" ${!r || r.active ? "checked" : ""}> Active</label></div>
    </div></div>
    <div class="panel">${editor.html}<div class="totals"><div class="grand"><span>Total before tax</span><span id="tot"></span></div></div></div>
    <div class="panel"><label>Notes / terms</label><textarea name="notes">${esc(t.notes || "")}</textarea></div>
    ${canWrite() ? `<div class="toolbar"><button class="primary">Save schedule</button></div>` : ""}</form>`);
  const ed = editor.bind(() => S.org.base_currency, (sub) => (document.getElementById("tot").textContent = money(sub)));
  document.getElementById("f").onsubmit = run(async (e) => {
    e.preventDefault();
    const f = formData(e.target);
    const body = { ...f, contact_id: Number(f.contact_id), interval: Number(f.interval), due_days: Number(f.due_days), lines: ed.read() };
    const saved = await api(r ? `/recurring/${r.id}` : "/recurring", { method: r ? "PUT" : "POST", body });
    toast("Schedule saved"); go(`#/recurring/${saved.id}`);
  });
  const del = document.getElementById("del");
  if (del) del.onclick = run(async () => { if (!confirm("Delete this schedule? Invoices already created stay.")) return; await api(`/recurring/${r.id}`, { method: "DELETE" }); go("#/recurring"); });
}

// ---------- banking ----------
const TYPE_LABEL = { income: "Income", expense: "Expenses", asset: "Assets & bank transfers", liability: "Liabilities (loans, taxes)", equity: "Owner's equity" };
function acctOptions(list, sel, moneyIn) {
  const order = moneyIn ? ["income", "liability", "equity", "asset", "expense"] : ["expense", "asset", "liability", "equity", "income"];
  return order.map((t) => { const g = list.filter((a) => a.type === t); return g.length ? `<optgroup label="${TYPE_LABEL[t]}">${g.map((a) => opt(a.id, `${a.code} ${a.name}`, sel)).join("")}</optgroup>` : ""; }).join("");
}
async function viewBanking(params) {
  await refreshAccounts();
  const bankList = banks();
  const acctId = Number(params.get("account")) || bankList[0]?.id;
  const status = params.get("status") ?? "unmatched";
  const [lines, rules, contacts] = await Promise.all([api(`/bank/lines?${qs({ account_id: acctId, status })}`), api("/bank/rules"), api("/contacts")]);
  const acctName = (aid) => { const a = S.accounts.find((x) => x.id === aid); return a ? `${a.code} ${a.name}` : ""; };
  // the same accounts the server accepts for statement lines and rules (not bank, stock, receivables or payables)
  const postable = S.accounts.filter((a) => a.is_active && !["receivable", "payable", "bank", "inventory"].includes(a.subtype) && !["ar", "ap", "inventory"].includes(a.system_key));
  const createable = [...postable, ...bankList.filter((a) => a.id !== acctId)]; // another bank account = a transfer
  shell("banking", `<div class="toolbar"><h1 class="grow" style="margin:0">Banking</h1>
      <select id="acct" aria-label="Bank account" style="max-width:260px">${bankList.map((a) => opt(a.id, `${a.code} ${a.name} · ${money(a.balance)}`, acctId)).join("")}</select>
      ${canWrite() ? `<button class="primary" id="imp">Import statement</button><button id="auto">Auto-match</button>` : ""}
      <a class="button" href="#/reports/bankrec?account=${acctId}">Reconcile</a></div>
    <div class="tabs">${[["unmatched", "To review"], ["matched", "Matched"], ["excluded", "Excluded"], ["", "All"]].map(([k, l]) => `<a href="#/banking?${qs({ account: acctId, status: k })}" class="${status === k ? "active" : ""}">${l}</a>`).join("")}</div>
    ${lines.length ? `<div class="table-wrap"><table><thead><tr><th>Date</th><th>Description</th><th>Reference</th><th class="num">Amount</th><th>Status</th><th></th></tr></thead><tbody>
      ${lines.map((l) => `<tr><td>${esc(l.date)}</td><td>${esc(l.description)}</td><td>${esc(l.reference || "")}</td><td class="num">${amt(l.amount)}</td><td><span class="badge ${l.status === "matched" ? "paid" : l.status === "excluded" ? "void" : "open"}">${esc(l.status)}</span></td>
        <td class="right">${canWrite() ? (l.status === "unmatched" ? `<button class="link" data-review="${l.id}">Review</button>` : `<button class="link" data-unmatch="${l.id}">Undo</button>`) : ""}</td></tr>`).join("")}
    </tbody></table></div>` : `<div class="panel empty">${status === "unmatched" ? "Nothing to review. Import a CSV or OFX statement from your bank to get started." : "Nothing here."}</div>`}
    <div class="panel"><h2 style="margin-top:0">Bank rules</h2><p class="muted">When a statement description contains the text, Auto-match records it to the account automatically.</p>
      ${rules.length ? `<table><thead><tr><th>Name</th><th>Contains</th><th>Direction</th><th>Account</th><th></th></tr></thead><tbody>
      ${rules.map((r) => `<tr><td>${esc(r.name)}</td><td>${esc(r.match_text)}</td><td>${esc(r.direction)}</td><td>${esc(acctName(r.account_id))}</td><td class="right">${canWrite() ? `<button class="link" data-delrule="${r.id}">Delete</button>` : ""}</td></tr>`).join("")}</tbody></table>` : ""}
      ${canWrite() ? `<form id="rf" class="toolbar" style="margin-top:.75rem;flex-wrap:wrap"><input name="name" placeholder="Rule name" required style="max-width:160px"><input name="match_text" placeholder="Description contains…" required style="max-width:200px">
        <select name="direction" style="max-width:120px">${opt("any", "In or out")}${opt("out", "Money out")}${opt("in", "Money in")}</select>
        <select name="account_id" style="max-width:220px" required><option value="">Account…</option>${acctOptions(postable, null, false)}</select><button>Add rule</button></form>` : ""}
    </div>`);
  const nav = (o) => go(`#/banking?${qs({ account: acctId, status, ...o })}`);
  document.getElementById("acct").onchange = (e) => nav({ account: e.target.value });
  const on = (eid, fn) => { const el = document.getElementById(eid); if (el) el.onclick = run(fn); };
  on("auto", async () => { const r = await api(`/bank/auto-reconcile?account_id=${acctId}`, { method: "POST" }); toast(`${r.matched} matched, ${r.created_from_rules} from rules, ${r.remaining} left`); viewBanking(params); });
  on("imp", async () => dialog(`<form><h2 style="margin-top:0">Import bank statement</h2>
      <p class="muted">Download a CSV or OFX/QFX file from your bank's website. Lines already imported are skipped.</p>
      <div class="field"><label>File</label><input type="file" name="file" accept=".csv,.ofx,.qfx,.txt" required></div>
      <div class="toolbar"><button class="primary">Import</button><button type="button" data-close>Cancel</button></div></form>`,
    async (_f, dlg) => {
      const file = dlg.querySelector("[name=file]").files[0];
      const content = await file.text();
      const format = /\.(ofx|qfx)$/i.test(file.name) || /<OFX>/i.test(content) ? "ofx" : "csv";
      const r = await api("/bank/import", { method: "POST", body: { account_id: acctId, format, content } });
      toast(`${r.imported} lines imported${r.duplicates_skipped ? `, ${r.duplicates_skipped} duplicates skipped` : ""}`); viewBanking(params);
    }));
  const rf = document.getElementById("rf");
  if (rf) rf.onsubmit = run(async (e) => { e.preventDefault(); const f = formData(e.target); f.account_id = Number(f.account_id); await api("/bank/rules", { method: "POST", body: f }); toast("Rule added"); viewBanking(params); });
  $app.querySelectorAll("[data-delrule]").forEach((b) => (b.onclick = run(async () => { await api(`/bank/rules/${b.dataset.delrule}`, { method: "DELETE" }); viewBanking(params); })));
  $app.querySelectorAll("[data-unmatch]").forEach((b) => (b.onclick = run(async () => {
    if (!confirm("Undo this match? Transactions created from the statement line are reversed.")) return;
    await api(`/bank/lines/${b.dataset.unmatch}/unmatch`, { method: "POST" }); viewBanking(params);
  })));
  $app.querySelectorAll("[data-review]").forEach((b) => (b.onclick = run(async () => {
    const lid = b.dataset.review, ln = lines.find((x) => String(x.id) === lid);
    const s = await api(`/bank/lines/${lid}/suggestions`);
    const dlg = dialog(`<div><h2 style="margin-top:0">${esc(ln.description)} · ${amt(ln.amount)}</h2><p class="muted">${esc(ln.date)}</p>
      ${s.entries.length ? `<h3>Match an existing transaction</h3><table>${s.entries.map((x) => `<tr><td>${esc(x.date)}</td><td>${esc(x.number)} ${esc(x.memo || "")}</td><td class="num">${money(x.amount)}</td><td><button class="primary" data-m="${x.journal_line_id}">Match</button></td></tr>`).join("")}</table>` : ""}
      ${s.documents.length ? `<h3>${num(ln.amount) > 0 ? "Payment received for an invoice" : "Payment of a bill"}</h3><div class="table-wrap" style="max-height:220px"><table>${s.documents.map((x) => `<tr><td>${esc(x.number)}</td><td>${esc(x.contact)}</td><td class="num">${money(x.amount_due)} due</td><td>${x.exact ? `<span class="badge paid">exact</span>` : `<span class="muted">part</span>`}</td><td><button class="${x.exact ? "primary" : ""}" data-p="${x.document_id}">Record</button></td></tr>`).join("")}</table></div>` : ""}
      <h3>Create a new transaction</h3>
      <form id="cf" class="grid"><div><label>Account</label><select name="account_id" required><option value="">Choose…</option>${acctOptions(createable, s.rule?.account_id, num(ln.amount) > 0)}</select></div>
        <div><label>Contact (optional)</label><select name="contact_id"><option value="">-</option>${contacts.map((c) => opt(c.id, c.name, s.rule?.contact_id)).join("")}</select></div>
        <div style="grid-column:1/-1"><label>Description</label><input name="description" value="${esc(ln.description)}"></div>
        <div class="toolbar"><button class="primary">Create</button><button type="button" id="ex">Exclude line</button><button type="button" data-close>Close</button></div></form></div>`);
    const done = (msg) => { dlg.close(); toast(msg); viewBanking(params); };
    dlg.querySelectorAll("[data-m]").forEach((x) => (x.onclick = run(async () => { await api(`/bank/lines/${lid}/match`, { method: "POST", body: { journal_line_id: Number(x.dataset.m) } }); done("Matched"); })));
    dlg.querySelectorAll("[data-p]").forEach((x) => (x.onclick = run(async () => { await api(`/bank/lines/${lid}/pay`, { method: "POST", body: { document_id: Number(x.dataset.p) } }); done("Payment recorded and matched"); })));
    dlg.querySelector("#ex").onclick = run(async () => { await api(`/bank/lines/${lid}/exclude`, { method: "POST" }); done("Excluded"); });
    dlg.querySelector("#cf").onsubmit = run(async (e) => {
      e.preventDefault(); const f = formData(e.target);
      await api(`/bank/lines/${lid}/create`, { method: "POST", body: { account_id: Number(f.account_id), contact_id: f.contact_id ? Number(f.contact_id) : null, description: f.description } });
      done("Transaction created");
    });
  })));
}

// ---------- contacts ----------
async function viewContacts() {
  const rows = await api("/contacts");
  shell("contacts", `<div class="toolbar"><h1 class="grow" style="margin:0">Customers & vendors</h1>${canWrite() ? `<button class="primary" data-go="#/contacts/new">New contact</button>` : ""}</div>
    ${rows.length ? `<div class="table-wrap"><table><thead><tr><th>Name</th><th>Type</th><th>Location</th><th>Tax ID</th><th>Currency</th><th>Email</th></tr></thead><tbody>
    ${rows.map((c) => `<tr class="click" data-go="#/contacts/${c.id}"><td>${esc(c.name)}</td><td><span class="badge">${esc(c.kind)}</span></td><td>${esc(stateName(c.country, c.state_code))}${c.state_code ? ", " : ""}${esc(c.country)}</td><td>${esc(c.tax_id || "")}</td><td>${esc(c.currency)}</td><td>${esc(c.email || "")}</td></tr>`).join("")}
    </tbody></table></div>` : `<div class="panel empty">No contacts yet.</div>`}`);
}

async function viewContactForm(id) {
  const c = id ? await api(`/contacts/${id}`) : { kind: "customer", country: S.org.country, state_code: S.org.state_code };
  const countries = { US: "United States", IN: "India", GB: "United Kingdom", AE: "United Arab Emirates", SG: "Singapore", CA: "Canada", AU: "Australia", DE: "Germany", FR: "France", JP: "Japan", CN: "China", OT: "Other" };
  const docs = id ? (await Promise.all([api(`/invoices?contact_id=${id}`), api(`/bills?contact_id=${id}`)])) : [[], []];
  shell("contacts", `<h1>${id ? esc(c.name) : "New contact"}</h1>
    <form id="f" class="panel"><div class="grid">
      <div><label>Type</label><select name="kind">${["customer", "vendor", "both"].map((k) => opt(k, k, c.kind)).join("")}</select></div>
      <div><label>Name</label><input name="name" value="${esc(c.name || "")}" required></div>
      <div><label>Email</label><input name="email" type="email" value="${esc(c.email || "")}"></div>
      <div><label>Phone</label><input name="phone" value="${esc(c.phone || "")}"></div>
      <div><label>Country</label><select name="country" id="country">${Object.entries(countries).map(([k, v]) => opt(k, v, c.country)).join("")}</select></div>
      <div id="stateBox"><label>State</label><select name="state_code" id="state"></select></div>
      <div><label>City</label><input name="city" value="${esc(c.city || "")}"></div>
      <div><label>Postal code</label><input name="postal_code" value="${esc(c.postal_code || "")}"></div>
      <div><label id="taxLbl">Tax ID</label><input name="tax_id" value="${esc(c.tax_id || "")}"></div>
      <div><label>Currency</label><select name="currency">${S.meta.currencies.map((k) => opt(k, k, c.currency || "")).join("")}<option value="" ${c.currency ? "" : "selected"}>Auto</option></select></div>
      ${S.org.country === "US" ? `<div style="align-self:end"><label class="check"><input type="checkbox" name="is_1099" ${c.is_1099 ? "checked" : ""}> 1099 contractor</label></div>` : ""}
      <div style="grid-column:1/-1"><label>Street address</label><textarea name="address">${esc(c.address || "")}</textarea></div>
    </div><div class="toolbar" style="margin-top:1rem">${canWrite() ? `<button class="primary">Save</button>` : ""}<a href="#/contacts">Back</a></div></form>
    ${docs[0].length ? `<h2>Invoices</h2>${docTable(docs[0], "invoices")}` : ""}${docs[1].length ? `<h2>Bills</h2>${docTable(docs[1], "bills")}` : ""}`);
  const country = document.getElementById("country");
  const fill = () => {
    const st = statesFor(country.value);
    document.getElementById("stateBox").style.display = Object.keys(st).length ? "" : "none";
    document.getElementById("state").innerHTML = `<option value="">-</option>` + Object.entries(st).filter(([k]) => k !== "96").map(([k, v]) => opt(k, country.value === "IN" ? `${k} - ${v}` : v, c.state_code)).join("");
    document.getElementById("taxLbl").textContent = country.value === "IN" ? "GSTIN" : country.value === "US" ? "EIN / SSN (TIN)" : "Tax ID";
  };
  country.onchange = fill; fill();
  document.getElementById("f").onsubmit = run(async (e) => {
    e.preventDefault();
    const f = formData(e.target);
    if (!Object.keys(statesFor(f.country)).length) f.state_code = null;
    const saved = await api(id ? `/contacts/${id}` : "/contacts", { method: id ? "PUT" : "POST", body: f });
    toast("Contact saved"); go(`#/contacts/${saved.id}`);
  });
}

// ---------- chart of accounts ----------
async function viewAccounts() {
  await refreshAccounts();
  const groups = ["asset", "liability", "equity", "income", "expense"];
  shell("accounts", `<div class="toolbar"><h1 class="grow" style="margin:0">Chart of accounts</h1></div>
    ${canWrite() ? `<form id="f" class="panel grid"><div><label>Code</label><input name="code" required></div><div><label>Name</label><input name="name" required></div>
      <div><label>Type</label><select name="type">${groups.map((g) => opt(g, g)).join("")}</select></div>
      <div><label>Subtype</label><select name="subtype"><option value="">-</option>${opt("bank", "Bank / cash / card")}${opt("cogs", "Cost of sales")}${opt("fixed", "Fixed asset")}${opt("loan", "Loan")}${opt("other", "Other")}</select></div>
      <div style="align-self:end"><button class="primary">Add account</button></div></form>` : ""}
    <div class="table-wrap"><table><thead><tr><th>Code</th><th>Name</th><th>Type</th><th class="num">Balance</th><th></th></tr></thead><tbody>
    ${groups.map((g) => `<tr class="sub"><td colspan="5" style="text-transform:capitalize">${g}</td></tr>` +
      S.accounts.filter((a) => a.type === g).map((a) => `<tr class="click" data-go="#/reports/ledger?account=${a.id}"><td>${esc(a.code)}</td><td>${esc(a.name)} ${a.system_key ? `<span class="muted" title="Used automatically by the system">●</span>` : ""} ${a.is_active ? "" : `<span class="badge void">inactive</span>`}</td><td>${esc(a.subtype || "")}</td><td class="num">${amt(a.balance)}</td>
        <td class="right">${canWrite() && !a.system_key ? `<button class="link" data-toggle="${a.id}" data-active="${a.is_active}">${a.is_active ? "Deactivate" : "Activate"}</button>` : ""}</td></tr>`).join("")).join("")}
    </tbody></table></div>`);
  const f = document.getElementById("f");
  if (f) f.onsubmit = run(async (e) => { e.preventDefault(); await api("/accounts", { method: "POST", body: formData(e.target) }); toast("Account added"); viewAccounts(); });
  $app.querySelectorAll("[data-toggle]").forEach((b) => (b.onclick = run(async (e) => {
    e.stopPropagation();
    await api(`/accounts/${b.dataset.toggle}`, { method: "PATCH", body: { is_active: b.dataset.active !== "true" } }); viewAccounts();
  })));
}

// ---------- journals ----------
// ---------- vouchers: payment, receipt, contra (money in or out without an invoice or bill) ----------
const VK = {
  payment: { one: "Payment voucher", cash: "Paid from", party: "Paid to", lines: "Paid for", prefix: "PV" },
  receipt: { one: "Receipt voucher", cash: "Received into", party: "Received from", lines: "Received for", prefix: "RV" },
  contra: { one: "Contra voucher", cash: "From", party: "", lines: "To", prefix: "CV" },
};
const METHODS = ["Cash", "UPI", "Bank transfer", "Cheque", "Card"];
async function viewVouchers(kind) {
  const rows = await api(`/vouchers${kind ? `?kind=${kind}` : ""}`);
  shell("vouchers", `<div class="toolbar"><h1 class="grow" style="margin:0">Vouchers</h1>
      ${canWrite() ? Object.entries(VK).map(([k, v]) => `<button class="${k === "payment" ? "primary" : ""}" data-go="#/vouchers/new?kind=${k}">+ ${v.one}</button>`).join("") : ""}</div>
    <div class="tabs">${["", "payment", "receipt", "contra"].map((t) => `<a href="#/vouchers${t ? `?kind=${t}` : ""}" class="${(kind || "") === t ? "active" : ""}">${t ? VK[t].one : "all"}</a>`).join("")}</div>
    <p class="muted">Money paid or received without a bill or invoice: rent, electricity, wages, advances, cash deposited in the bank. For a supplier's bill use <a href="#/bills">Bills</a>; for a sale use <a href="#/invoices">Invoices</a>.</p>
    ${rows.length ? `<div class="table-wrap"><table><thead><tr><th>Number</th><th>Date</th><th>Type</th><th>Party / particulars</th><th>Cash / bank</th><th>Status</th><th class="num">Amount</th></tr></thead><tbody>
      ${rows.map((v) => `<tr class="click" data-go="#/vouchers/${v.id}"><td>${esc(v.number)}</td><td>${esc(v.date)}</td><td>${esc(VK[v.kind].one)}</td>
        <td>${esc(v.contact_name || v.lines.map((l) => l.account_name).join(", "))}</td><td>${esc(v.cash_account_name)}</td>
        <td><span class="badge ${v.status === "void" ? "void" : "paid"}">${esc(v.status)}</span></td><td class="num">${money(v.amount)}</td></tr>`).join("")}
    </tbody></table></div>` : `<div class="panel empty">Nothing here yet.</div>`}`);
}
async function viewVoucherForm(kind) {
  kind = VK[kind] ? kind : "payment";
  const k = VK[kind];
  await refreshAccounts();
  const contacts = kind === "contra" ? [] : await api("/contacts");
  const cashAccts = banks();
  if (!cashAccts.length) { shell("vouchers", `<div class="panel empty">Add a cash or bank account in the <a href="#/accounts">chart of accounts</a> first.</div>`); return; }
  const order = kind === "receipt" ? ["income", "liability", "asset", "equity", "expense"] : ["expense", "asset", "liability", "equity", "income"];
  const lineAccts = kind === "contra" ? cashAccts
    : S.accounts.filter((a) => a.is_active && a.subtype !== "bank").sort((a, b) => order.indexOf(a.type) - order.indexOf(b.type) || a.code.localeCompare(b.code, undefined, { numeric: true }));
  const typeName = { expense: "Expenses", income: "Income", asset: "Assets", liability: "Liabilities", equity: "Capital" };
  const acctOptions = (sel) => kind === "contra"
    ? cashAccts.map((a) => opt(a.id, `${a.code} ${a.name}`, sel)).join("")
    : order.map((t) => { const g = lineAccts.filter((a) => a.type === t); return g.length ? `<optgroup label="${typeName[t]}">${g.map((a) => opt(a.id, `${a.code} ${a.name}`, sel)).join("")}</optgroup>` : ""; }).join("");
  const lineRow = () => `<tr><td><select name="account_id" required>${kind === "contra" ? "" : `<option value="">Choose…</option>`}${acctOptions()}</select></td><td><input name="description" placeholder="e.g. December rent"></td>
    <td><input name="amount" type="number" step="0.01" min="0.01" required></td>${kind === "contra" ? "" : `<td><button type="button" class="link" data-rm>Remove line</button></td>`}</tr>`;
  shell("vouchers", `<div class="toolbar no-print"><a href="#/vouchers">← Vouchers</a></div>
    <h1>New ${k.one.toLowerCase()}</h1>
    <div class="tabs">${Object.entries(VK).map(([t, v]) => `<a href="#/vouchers/new?kind=${t}" class="${t === kind ? "active" : ""}">${v.one}</a>`).join("")}</div>
    <form id="f"><div class="panel"><div class="grid">
      <div><label>Date</label><input type="date" name="date" value="${today()}" required></div>
      <div><label>${k.cash}</label><select name="cash_account_id" id="cashAcct">${cashAccts.map((a) => opt(a.id, a.name)).join("")}</select></div>
      ${kind === "contra" ? "" : `<div><label>${k.party} (optional)</label><select name="contact_id" id="party"><option value="">None</option>${contacts.map((c) => opt(c.id, c.name)).join("")}</select></div>`}
      <div><label>Mode</label><select name="method">${METHODS.map((m) => opt(m, m)).join("")}</select></div>
      <div><label>Cheque / UTR / reference</label><input name="reference" maxlength="100"></div>
    </div></div>
    <div class="panel"><h2 style="margin-top:0">${k.lines}</h2>
      <div class="table-wrap"><table class="lines"><thead><tr><th>Account</th><th>Description</th><th>Amount</th>${kind === "contra" ? "" : "<th></th>"}</tr></thead><tbody id="vl">${lineRow()}</tbody></table></div>
      ${kind === "contra" ? "" : `<button type="button" id="addLine">+ Add line</button>`}
      <div class="totals"><div class="grand"><span>Total</span><span id="tot">${money(0)}</span></div></div>
      ${kind === "payment" ? `<p class="muted">Advance to a supplier: choose <b>Trade Payables</b> (or Accounts Payable) and pick the supplier above. Paying a supplier's bill? Open the bill and use <b>Record payment</b> instead.</p>` : ""}
      ${kind === "receipt" ? `<p class="muted">Advance from a customer: choose <b>Trade Receivables</b> (or Accounts Receivable) and pick the customer above. Money for an invoice? Open the invoice and use <b>Record receipt</b> instead.</p>` : ""}
      ${kind === "contra" ? `<p class="muted">Cash deposited in the bank: From = Cash, To = Bank. Cash withdrawn: From = Bank, To = Cash.</p>` : ""}
    </div>
    <div class="panel"><label>Narration</label><textarea name="narration" maxlength="2000"></textarea></div>
    <div class="toolbar"><button class="primary">Save voucher</button><a href="#/vouchers">Cancel</a></div></form>`);
  const tbody = document.getElementById("vl");
  const recalc = () => { document.getElementById("tot").textContent = money([...tbody.querySelectorAll("[name=amount]")].reduce((s, i) => s + num(i.value), 0)); };
  tbody.oninput = recalc;
  tbody.onclick = (e) => { if (e.target.closest("[data-rm]") && tbody.rows.length > 1) { e.target.closest("tr").remove(); recalc(); } };
  const add = document.getElementById("addLine");
  if (add) add.onclick = () => tbody.insertAdjacentHTML("beforeend", lineRow());
  if (kind === "contra") {  // default: cash → bank
    const from = document.getElementById("cashAcct"), to = tbody.querySelector("[name=account_id]");
    const other = cashAccts.find((a) => String(a.id) !== from.value);
    if (other) to.value = other.id;
  }
  document.getElementById("f").onsubmit = run(async (e) => {
    e.preventDefault();
    const f = formData(e.target);
    const lines = [...tbody.rows].map((r) => ({ account_id: Number(r.querySelector("[name=account_id]").value), amount: r.querySelector("[name=amount]").value, description: r.querySelector("[name=description]").value || null }));
    const v = await api("/vouchers", { method: "POST", body: { kind, date: f.date, cash_account_id: Number(f.cash_account_id), contact_id: f.contact_id ? Number(f.contact_id) : null, method: f.method, reference: f.reference, narration: f.narration, lines } });
    toast(`${v.number} saved`);
    go(`#/vouchers/${v.id}`);
  });
}
async function viewVoucher(id) {
  const v = await api(`/vouchers/${id}`);
  const k = VK[v.kind], o = S.org;
  const addr = [o.address, [o.city, stateName(o.country, o.state_code), o.postal_code].filter(Boolean).join(", ")].filter(Boolean).join("\n");
  shell("vouchers", `<div class="toolbar no-print"><a href="#/vouchers">← Vouchers</a><span class="grow"></span>
      ${canWrite() && v.status !== "void" ? `<button class="danger" id="void">Void</button>` : ""}
      ${canWrite() ? `<button data-go="#/vouchers/new?kind=${v.kind}">+ ${k.one}</button>` : ""}
      <button data-act="print">Print / PDF</button></div>
    <div class="panel doc">
      <div class="doc-head">
        <div><h1 style="margin-bottom:.25rem">${k.one}</h1>${v.status === "void" ? `<span class="badge void">void</span>` : ""}
          <div class="who" style="margin-top:.75rem"><b>${esc(o.name)}</b>
${esc(addr)}${o.tax_id ? `\n${o.country === "IN" ? "GSTIN" : "Tax ID"}: ${esc(o.tax_id)}` : ""}</div></div>
        <div><table style="width:auto">
          <tr><td class="muted">Number</td><td><b>${esc(v.number)}</b></td></tr>
          <tr><td class="muted">Date</td><td>${esc(v.date)}</td></tr>
          ${v.contact_name ? `<tr><td class="muted">${k.party}</td><td><b>${esc(v.contact_name)}</b></td></tr>` : ""}
          <tr><td class="muted">${k.cash}</td><td>${esc(v.cash_account_name)}</td></tr>
          ${v.method ? `<tr><td class="muted">Mode</td><td>${esc(v.method)}</td></tr>` : ""}
          ${v.reference ? `<tr><td class="muted">Reference</td><td>${esc(v.reference)}</td></tr>` : ""}
        </table></div>
      </div>
      <div class="table-wrap"><table style="margin-top:1rem"><thead><tr><th>Particulars</th><th class="num">Amount</th></tr></thead><tbody>
        ${v.lines.map((l) => `<tr><td>${v.kind === "contra" ? "To " : ""}${esc(l.account_name)}${l.description ? `<br><span class="muted">${esc(l.description)}</span>` : ""}</td><td class="num">${money(l.amount)}</td></tr>`).join("")}
      </tbody></table></div>
      <div class="totals"><div class="grand"><span>Total</span><span>${money(v.amount)}</span></div></div>
      <p class="muted" style="text-align:right;margin:.25rem 0 0"><i>${esc(amountInWords(v.amount, o.base_currency))}</i></p>
      ${v.narration ? `<p class="who" style="margin-top:1rem"><b>Narration:</b> ${esc(v.narration)}</p>` : ""}
      <div class="signs"><div>Prepared by</div><div>${v.kind === "payment" ? "Receiver's signature" : v.kind === "receipt" ? "Paid by" : "Checked by"}</div><div>Authorised signatory</div></div>
    </div>
    ${v.journal_entry_id ? `<p class="muted no-print">Journal entry: <a href="#/journals/${v.journal_entry_id}">view posting</a></p>` : ""}`);
  const vb = document.getElementById("void");
  if (vb) vb.onclick = run(async () => {
    if (!confirm(`Void ${v.number}? A reversing journal entry will be posted.`)) return;
    await api(`/vouchers/${v.id}/void`, { method: "POST" }); toast("Voided"); viewVoucher(id);
  });
}

// ---------- stock ----------
async function viewStock() {
  const r = await api("/reports/stock");
  const low = r.rows.filter((x) => x.reorder);
  shell("stock", `<div class="toolbar"><h1 class="grow" style="margin:0">Stock</h1>
      ${canWrite() ? `<button class="primary" data-go="#/items/new?kind=inventory">New stock item</button>` : ""}<button data-act="print">Print / PDF</button></div>
    <div class="cards">
      <div class="card"><div class="label">Stock value</div><div class="value">${money(r.total_value)}</div></div>
      <div class="card"><div class="label">Stock items</div><div class="value">${r.rows.length}</div></div>
      <div class="card"><div class="label">Low stock</div><div class="value ${low.length ? "neg" : ""}">${low.length}</div></div>
    </div>
    ${r.rows.length ? `<div class="table-wrap"><table><thead><tr><th>Item</th><th>SKU</th><th class="num">On hand</th><th class="num">Avg cost</th><th class="num">Value</th><th></th></tr></thead><tbody>
      ${r.rows.map((x) => `<tr class="click" data-go="#/items/${x.item_id}"><td>${esc(x.name)}</td><td>${esc(x.sku || "")}</td><td class="num ${x.reorder ? "neg" : ""}">${esc(num(x.qty))} ${esc(x.unit || "")}</td><td class="num">${money(x.avg_cost)}</td><td class="num">${money(x.value)}</td><td>${x.reorder ? `<span class="badge overdue">reorder</span>` : ""}</td></tr>`).join("")}
      <tr class="total"><td colspan="4">Total stock value</td><td class="num">${money(r.total_value)}</td><td></td></tr>
    </tbody></table></div>
    <p class="muted no-print">Tap an item to see its movements or use <b>Adjust stock</b>. Stock goes up with bills and down with invoices when you pick the item on the line.</p>`
    : `<div class="panel empty"><p>No stock items yet.</p><p class="muted">Add an item with type <b>Stock item (track quantity)</b>, then enter its opening stock with <b>Adjust stock</b>. Pick the item on invoices and bills and the stock updates itself.</p></div>`}`);
}

async function viewJournals() {
  const rows = await api("/journals?limit=200");
  shell("journals", `<div class="toolbar"><h1 class="grow" style="margin:0">Journal entries</h1>${canWrite() ? `<button class="primary" data-go="#/journals/new">New journal entry</button>` : ""}</div>
    ${rows.length ? `<div class="table-wrap"><table><thead><tr><th>Number</th><th>Date</th><th>Memo</th><th>Source</th><th class="num">Amount</th></tr></thead><tbody>
    ${rows.map((j) => `<tr class="click" data-go="#/journals/${j.id}"><td>${esc(j.number)}</td><td>${esc(j.date)}</td><td>${esc(j.memo || "")} ${j.reversed_by_id ? `<span class="badge void">reversed</span>` : ""}</td><td><span class="badge">${esc(j.source_type)}</span></td><td class="num">${money(j.lines.reduce((s, l) => s + num(l.debit), 0))}</td></tr>`).join("")}
    </tbody></table></div>` : `<div class="panel empty">No entries yet. Approving invoices, bills and payments creates entries automatically.</div>`}`);
}

async function viewJournal(id) {
  const j = await api(`/journals/${id}`);
  const dr = j.lines.reduce((s, l) => s + num(l.debit), 0), cr = j.lines.reduce((s, l) => s + num(l.credit), 0);
  const reversible = ["manual", "year_end", "bank"].includes(j.source_type) && !j.reversed_by_id && !j.reverses_id;
  shell("journals", `<div class="toolbar"><a href="#/journals">← Journal</a><span class="grow"></span>
      ${canWrite() && reversible ? `<button class="danger" id="rev">Reverse</button>` : ""}</div>
    <div class="panel"><h1>${esc(j.number)}</h1><p>${esc(j.date)} · ${esc(j.memo || "")} · <span class="badge">${esc(j.source_type)}</span>
      ${j.currency !== S.org.base_currency ? ` · ${esc(j.currency)} @ ${esc(j.exchange_rate)}` : ""}
      ${j.source_type === "voucher" && j.source_id ? ` · <a href="#/vouchers/${j.source_id}">open voucher</a>` : ""}${j.reverses_id ? ` · reverses <a href="#/journals/${j.reverses_id}">entry</a>` : ""}${j.reversed_by_id ? ` · reversed by <a href="#/journals/${j.reversed_by_id}">entry</a>` : ""}</p>
    <div class="table-wrap"><table><thead><tr><th>Account</th><th>Description</th><th class="num">Debit</th><th class="num">Credit</th></tr></thead><tbody>
      ${j.lines.map((l) => `<tr><td>${esc(l.account_code)} ${esc(l.account_name)}</td><td>${esc(l.description || "")}</td><td class="num">${num(l.debit) ? money(l.debit) : ""}</td><td class="num">${num(l.credit) ? money(l.credit) : ""}</td></tr>`).join("")}
      <tr class="total"><td colspan="2">Total</td><td class="num">${money(dr)}</td><td class="num">${money(cr)}</td></tr></tbody></table></div></div>`);
  const rev = document.getElementById("rev");
  if (rev) rev.onclick = run(async () => { if (!confirm("Post a reversing entry?")) return; const r = await api(`/journals/${id}/reverse`, { method: "POST" }); toast(`Reversed by ${r.number}`); go(`#/journals/${r.id}`); });
}

async function viewJournalForm() {
  const accts = S.accounts.filter((a) => a.is_active);
  const row = () => `<tr><td><select name="account_id">${accts.map((a) => opt(a.id, `${a.code} ${a.name}`)).join("")}</select></td><td><input name="description"></td>
    <td style="width:140px"><input name="debit" type="number" step="0.01" min="0"></td><td style="width:140px"><input name="credit" type="number" step="0.01" min="0"></td></tr>`;
  shell("journals", `<h1>New journal entry</h1><form id="f">
    <div class="panel grid"><div><label>Date</label><input type="date" name="date" value="${today()}" required></div><div style="grid-column:span 2"><label>Memo</label><input name="memo"></div></div>
    <div class="panel"><div class="table-wrap"><table class="lines"><thead><tr><th>Account</th><th>Description</th><th>Debit</th><th>Credit</th></tr></thead><tbody id="lines">${row()}${row()}</tbody>
      <tfoot><tr class="total"><td colspan="2">Total <span id="diff" class="neg"></span></td><td class="num" id="tdr"></td><td class="num" id="tcr"></td></tr></tfoot></table></div>
      <button type="button" id="add" style="margin-top:.5rem">+ Add line</button></div>
    <div class="toolbar"><button class="primary">Post entry</button><a href="#/journals">Cancel</a></div></form>`);
  const tb = document.getElementById("lines");
  const sum = () => {
    let d = 0, c = 0;
    tb.querySelectorAll("tr").forEach((tr) => { d += num(tr.querySelector("[name=debit]").value); c += num(tr.querySelector("[name=credit]").value); });
    document.getElementById("tdr").textContent = money(d); document.getElementById("tcr").textContent = money(c);
    document.getElementById("diff").textContent = Math.abs(d - c) > 0.001 ? `(out of balance by ${money(Math.abs(d - c))})` : "";
  };
  tb.oninput = sum; sum();
  document.getElementById("add").onclick = () => tb.insertAdjacentHTML("beforeend", row());
  document.getElementById("f").onsubmit = run(async (e) => {
    e.preventDefault();
    const f = formData(e.target);
    const lines = [...tb.rows].map((tr) => ({
      account_id: Number(tr.querySelector("[name=account_id]").value), description: tr.querySelector("[name=description]").value || null,
      debit: tr.querySelector("[name=debit]").value || "0", credit: tr.querySelector("[name=credit]").value || "0",
    })).filter((l) => num(l.debit) || num(l.credit));
    const j = await api("/journals", { method: "POST", body: { date: f.date, memo: f.memo, lines } });
    toast(`${j.number} posted`); go(`#/journals/${j.id}`);
  });
}

// ---------- reports ----------
function reportTabs() {
  const IN = S.org.country === "IN";
  return [["pl", "Profit & Loss"], ["bs", "Balance Sheet"], ["cf", "Cash Flow"], ["tb", "Trial Balance"], ["ar", "Receivables"], ["ap", "Payables"],
    ["tax", IN ? "GST Summary" : "Sales Tax"], ...(IN ? [["gstr1", "GSTR-1"], ["gstr3b", "GSTR-3B"], ["ewb", "E-way bills"], ["tcs", "TCS"]] : [["1099", "1099"]]),
    ["stock", "Stock"], ["bankrec", "Bank Reconciliation"], ["ledger", "General Ledger"]];
}
function rowsTable(rows, total, totalLabel) {
  return `${rows.map((r) => `<tr${r.account_id ? ` class="click" data-go="#/reports/ledger?account=${r.account_id}"` : ""}><td>${esc(r.code)} ${esc(r.name)}</td><td class="num">${amt(r.amount)}</td></tr>`).join("")}
    <tr class="sub"><td>${totalLabel}</td><td class="num">${amt(total)}</td></tr>`;
}
function lastMonth() { const d = new Date(); d.setDate(1); d.setMonth(d.getMonth() - 1); return d.toISOString().slice(0, 7); }
async function viewReports(tab, params) {
  tab = tab || "pl";
  const end = params.get("end") || params.get("as_of") || today();
  const start = params.get("start") || "";
  let body = "", filters = "";
  const range = (from = start) => `<div><label>From</label><input type="date" name="start" value="${esc(from)}"></div><div><label>To</label><input type="date" name="end" value="${esc(end)}"></div>`;
  const asOf = `<div><label>As of</label><input type="date" name="as_of" value="${esc(end)}"></div>`;
  const period = params.get("period") || lastMonth();
  const periodF = `<div><label>Return period</label><input type="month" name="period" value="${esc(period)}"></div>`;
  if (tab === "pl") {
    const r = await api(`/reports/profit-loss?${qs({ start, end })}`);
    filters = range();
    body = `<p class="muted">${esc(r.start)} to ${esc(r.end)}</p><table>
      <tr class="sub"><td colspan="2">Income</td></tr>${rowsTable(r.income, r.total_income, "Total income")}
      ${r.cost_of_sales.length ? `<tr class="sub"><td colspan="2">Cost of sales</td></tr>${rowsTable(r.cost_of_sales, r.total_cost_of_sales, "Total cost of sales")}<tr class="sub"><td>Gross profit</td><td class="num">${amt(r.gross_profit)}</td></tr>` : ""}
      <tr class="sub"><td colspan="2">Expenses</td></tr>${rowsTable(r.expenses, r.total_expenses, "Total expenses")}
      <tr class="total"><td>Net profit</td><td class="num">${amt(r.net_profit)}</td></tr></table>`;
  } else if (tab === "bs") {
    const r = await api(`/reports/balance-sheet?${qs({ as_of: end })}`);
    filters = asOf;
    body = `<p class="muted">As of ${esc(r.as_of)} ${r.balanced ? "· ✓ balanced" : `<span class="neg">· NOT balanced</span>`}</p><table>
      <tr class="sub"><td colspan="2">Assets</td></tr>${rowsTable(r.assets, r.total_assets, "Total assets")}
      <tr class="sub"><td colspan="2">Liabilities</td></tr>${rowsTable(r.liabilities, r.total_liabilities, "Total liabilities")}
      <tr class="sub"><td colspan="2">Equity</td></tr>${rowsTable(r.equity, r.total_equity, "Total equity")}
      <tr class="total"><td>Total liabilities & equity</td><td class="num">${amt(r.total_liabilities_and_equity)}</td></tr></table>`;
  } else if (tab === "cf") {
    const r = await api(`/reports/cash-flow?${qs({ start, end })}`);
    filters = range();
    body = `<p class="muted">${esc(r.start)} to ${esc(r.end)} · indirect method ${r.balanced ? "· ✓ ties to cash" : `<span class="neg">· does not tie</span>`}</p><table>
      <tr class="sub"><td colspan="2">Operating activities</td></tr><tr><td>Net profit</td><td class="num">${amt(r.net_profit)}</td></tr>
      ${rowsTable(r.operating_adjustments, r.net_cash_from_operating, "Net cash from operating activities")}
      <tr class="sub"><td colspan="2">Investing activities</td></tr>${rowsTable(r.investing, r.net_cash_from_investing, "Net cash from investing activities")}
      <tr class="sub"><td colspan="2">Financing activities</td></tr>${rowsTable(r.financing, r.net_cash_from_financing, "Net cash from financing activities")}
      <tr class="total"><td>Net change in cash</td><td class="num">${amt(r.net_change_in_cash)}</td></tr></table>`;
  } else if (tab === "tb") {
    const r = await api(`/reports/trial-balance?${qs({ as_of: end })}`);
    filters = asOf;
    body = `<table><thead><tr><th>Account</th><th class="num">Debit</th><th class="num">Credit</th></tr></thead><tbody>
      ${r.rows.map((x) => `<tr class="click" data-go="#/reports/ledger?account=${x.account_id}"><td>${esc(x.code)} ${esc(x.name)}</td><td class="num">${num(x.debit) ? money(x.debit) : ""}</td><td class="num">${num(x.credit) ? money(x.credit) : ""}</td></tr>`).join("")}
      <tr class="total"><td>Total ${r.balanced ? "✓" : "✗"}</td><td class="num">${money(r.total_debit)}</td><td class="num">${money(r.total_credit)}</td></tr></tbody></table>`;
  } else if (tab === "ar" || tab === "ap") {
    const r = await api(`/reports/aging?${qs({ type: tab === "ar" ? "invoice" : "bill", as_of: end })}`);
    filters = asOf;
    body = `<table><thead><tr><th>${tab === "ar" ? "Customer" : "Vendor"}</th>${r.buckets.map((b) => `<th class="num">${b === "current" ? "Current" : b + " days"}</th>`).join("")}<th class="num">Total</th></tr></thead><tbody>
      ${r.rows.map((x) => `<tr><td>${esc(x.name)}</td>${r.buckets.map((b) => `<td class="num">${num(x[b]) ? money(x[b]) : ""}</td>`).join("")}<td class="num">${money(x.total)}</td></tr>`).join("") || `<tr><td colspan="7" class="empty">Nothing outstanding</td></tr>`}
      <tr class="total"><td>Total</td>${r.buckets.map((b) => `<td class="num">${money(r.totals[b])}</td>`).join("")}<td class="num">${money(r.grand_total)}</td></tr></tbody></table>`;
  } else if (tab === "tax") {
    const s = start || end.slice(0, 8) + "01";
    const r = await api(`/reports/tax-summary?${qs({ start: s, end })}`);
    filters = range(s);
    const IN = r.country === "IN";
    const reg = (rows, title) => `<h2>${title}</h2>${rows.length ? `<div class="table-wrap"><table><thead><tr><th>Number</th><th>Date</th><th>Party</th><th>GSTIN</th><th>Type</th><th>Place of supply</th><th class="num">Taxable</th><th class="num">CGST</th><th class="num">SGST</th><th class="num">IGST</th><th class="num">Total</th></tr></thead><tbody>
      ${rows.map((x) => `<tr><td>${esc(x.number)}</td><td>${esc(x.date)}</td><td>${esc(x.party)}</td><td>${esc(x.gstin || "")}</td><td>${esc(x.category)}</td><td>${esc(x.place_of_supply)}</td><td class="num">${money(x.taxable_value)}</td><td class="num">${money(x.cgst)}</td><td class="num">${money(x.sgst)}</td><td class="num">${money(x.igst)}</td><td class="num">${money(x.total)}</td></tr>`).join("")}</tbody></table></div>` : `<p class="muted">None in this period.</p>`}`;
    body = `<p class="muted">${esc(r.start)} to ${esc(r.end)}</p><table>
      <tr class="sub"><td colspan="2">${IN ? "Output GST (on sales)" : "Sales tax collected"}</td></tr>${rowsTable(r.output_tax, r.total_output_tax, "Total")}
      ${IN ? `<tr class="sub"><td colspan="2">Input tax credit (on purchases)</td></tr>${rowsTable(r.input_tax_credit, r.total_input_tax_credit, "Total ITC")}` : ""}
      <tr class="total"><td>Net tax payable</td><td class="num">${amt(r.net_payable)}</td></tr></table>
      ${IN ? reg(r.sales_register, "Sales register") + reg(r.purchase_register, "Purchase register (for ITC reconciliation)") : `<p class="muted">US sales tax rules vary by state and city. Check filing frequency and rates with your state's Department of Revenue.</p>`}`;
  } else if (tab === "gstr1") {
    const r = await api(`/reports/gstr1?${qs({ period })}`);
    filters = periodF;
    const count = (k) => (Array.isArray(r[k]) ? r[k].length : r[k]?.data?.length || 0);
    const sections = Object.keys(r).filter((k) => Array.isArray(r[k]) || r[k]?.data);
    body = `<p>GSTR-1 for <b>${esc(r.fp || period)}</b>, GSTIN ${esc(r.gstin || "")}</p>
      <table><thead><tr><th>Section</th><th class="num">Records</th></tr></thead><tbody>${sections.map((k) => `<tr><td>${esc(k.toUpperCase())}</td><td class="num">${count(k)}</td></tr>`).join("") || `<tr><td colspan="2" class="empty">No sales in this period</td></tr>`}</tbody></table>
      <p><button id="dl" class="primary">Download JSON for the GST portal</button></p>
      <p class="muted">Upload this file in the GST portal's offline tool or "Prepare offline" page, check it, then file with your DSC or EVC. Direct filing from this app needs a licensed GST Suvidha Provider.</p>`;
    setTimeout(() => (document.getElementById("dl").onclick = () => download(`GSTR1_${period}.json`, r)));
  } else if (tab === "gstr3b") {
    const r = await api(`/reports/gstr3b?${qs({ period })}`);
    filters = periodF;
    const tbl = (o) => `<table><thead><tr><th></th><th class="num">Taxable value</th><th class="num">IGST</th><th class="num">CGST</th><th class="num">SGST</th></tr></thead><tbody>
      ${Object.entries(o).filter(([, v]) => v && typeof v === "object").map(([k, v]) => `<tr><td>${esc(k.replace(/_/g, " "))}</td><td class="num">${v.txval !== undefined ? money(v.txval) : ""}</td><td class="num">${money(v.igst || 0)}</td><td class="num">${money(v.cgst || 0)}</td><td class="num">${money(v.sgst || 0)}</td></tr>`).join("")}</tbody></table>`;
    body = `<p>GSTR-3B for <b>${esc(period)}</b>, GSTIN ${esc(r.gstin || "")}</p>${tbl(r)}
      <p class="muted">"cash payable" is what remains after using input tax credit in the legal set-off order. ${esc(r.note || "")}</p><p><button id="dl">Download as JSON</button></p>`;
    setTimeout(() => (document.getElementById("dl").onclick = () => download(`GSTR3B_${period}.json`, r)));
  } else if (tab === "ewb") {
    const s = start || end.slice(0, 8) + "01";
    const r = await api(`/reports/ewaybill?${qs({ start: s, end })}`);
    filters = range(s);
    const ready = r.rows.filter((x) => x.status === "ready");
    body = `<p class="muted">Invoices that move goods. ${esc(r.note)}</p>
      <div class="table-wrap"><table><thead><tr><th><input type="checkbox" id="allEwb"></th><th>Invoice</th><th>Date</th><th>Customer</th><th class="num">Value</th><th>Vehicle</th><th>E-way bill</th><th>Status</th></tr></thead><tbody>
      ${r.rows.map((x) => `<tr><td>${x.status === "ready" ? `<input type="checkbox" data-ewb="${x.document_id}">` : ""}</td><td><a href="#/invoices/${x.document_id}">${esc(x.number)}</a></td><td>${esc(x.date)}</td><td>${esc(x.customer)}</td><td class="num">${money(x.value)}</td><td>${esc(x.vehicle_no || "")}</td><td>${esc(x.ewb_no || "")}</td>
        <td><span class="badge ${{ generated: "paid", ready: "open", "details missing": "overdue" }[x.status] || ""}">${esc(x.status)}</span>${x.status === "details missing" && x.problem ? `<div class="muted">${esc(x.problem)}</div>` : ""}</td></tr>`).join("") || `<tr><td colspan="8" class="empty">No goods invoices in this period</td></tr>`}</tbody></table></div>
      ${ready.length ? `<p><button class="primary" id="dlEwb">Download JSON for the selected invoices</button></p><p class="muted">On ewaybillgst.gov.in use e-Way Bill → Generate Bulk, upload the file, then add each number on its invoice.</p>` : ""}`;
    setTimeout(() => {
      const all = document.getElementById("allEwb");
      if (all) all.onchange = () => $app.querySelectorAll("[data-ewb]").forEach((c) => (c.checked = all.checked));
      const b = document.getElementById("dlEwb");
      if (b) b.onclick = run(async () => {
        const ids = [...$app.querySelectorAll("[data-ewb]:checked")].map((c) => c.dataset.ewb);
        if (!ids.length) throw new Error("Select at least one invoice");
        download(`ewaybills-${s}-to-${end}.json`, await api(`/reports/ewaybill-json?ids=${ids.join(",")}`));
      });
    });
  } else if (tab === "tcs") {
    const s = start || end.slice(0, 8) + "01";
    const r = await api(`/reports/tcs?${qs({ start: s, end })}`);
    filters = range(s);
    const tbl = (rows, who) => rows.length ? `<div class="table-wrap"><table><thead><tr><th>Document</th><th>Date</th><th>${who}</th><th>PAN</th><th>Section</th><th class="num">Amount</th><th class="num">TCS</th></tr></thead><tbody>
      ${rows.map((x) => `<tr class="click" data-go="#/${x.doc_type === "bill" ? "bills" : "invoices"}/${x.document_id}"><td>${esc(x.number)}</td><td>${esc(x.date)}</td><td>${esc(x.party)}</td><td>${x.pan ? esc(x.pan) : `<span class="neg">missing</span>`}</td><td>${esc(x.section || "")} ${x.rate ? `@ ${esc(num(x.rate))}%` : ""}</td><td class="num">${money(x.amount)}</td><td class="num">${money(x.tcs)}</td></tr>`).join("")}</tbody></table></div>` : `<p class="muted">None in this period.</p>`;
    body = `<h2 style="margin-top:0">TCS collected on sales: ${money(r.total_collected)}</h2>
      ${Object.keys(r.by_section).length ? `<p>${Object.entries(r.by_section).map(([k, v]) => `${esc(k)}: <b>${money(v)}</b>`).join(" · ")}</p>` : ""}
      ${tbl(r.collected, "Buyer")}
      ${r.missing_pan.length ? `<p class="neg">PAN not found for: ${[...new Set(r.missing_pan)].map(esc).join(", ")}. Add the GSTIN (it contains the PAN), or a higher TCS rate applies.</p>` : ""}
      <h2>TCS paid on purchases (claimable): ${money(r.total_paid)}</h2>${tbl(r.paid, "Seller")}
      <h2>GST TCS deducted by e-commerce operators: ${money(r.total_gst_tcs)}</h2>
      ${r.gst_tcs.length ? `<table><thead><tr><th>Receipt</th><th>Date</th><th>Operator</th><th>Invoice</th><th class="num">GST TCS</th></tr></thead><tbody>${r.gst_tcs.map((x) => `<tr><td>${esc(x.payment)}</td><td>${esc(x.date)}</td><td>${esc(x.operator)}</td><td>${esc(x.invoice)}</td><td class="num">${money(x.tcs)}</td></tr>`).join("")}</tbody></table>` : `<p class="muted">None in this period.</p>`}
      <p class="muted">${esc(r.note)}</p>`;
  } else if (tab === "1099") {
    const year = params.get("year") || String(new Date().getFullYear() - (new Date().getMonth() < 2 ? 1 : 0));
    const r = await api(`/reports/1099?${qs({ year })}`);
    filters = `<div><label>Tax year</label><input type="number" name="year" value="${esc(year)}" min="2000" max="2100"></div>`;
    body = `<p class="muted">Vendors marked "1099 contractor". Payments by card or PayPal are left out because the processor reports them on 1099-K. Threshold: ${money(r.threshold, "USD")}.</p>
      <table><thead><tr><th>Vendor</th><th>TIN</th><th class="num">Paid</th><th>File 1099-NEC?</th></tr></thead><tbody>
      ${r.rows.map((x) => `<tr><td>${esc(x.name)}</td><td>${x.missing_tin ? `<span class="neg">missing (request a W-9)</span>` : esc(x.tin)}</td><td class="num">${money(x.total_paid, "USD")}</td><td>${x.file_1099_nec ? "Yes" : "No"}</td></tr>`).join("") || `<tr><td colspan="4" class="empty">No payments to 1099 vendors this year</td></tr>`}</tbody></table>
      <p class="muted">${esc(r.note)}</p>`;
  } else if (tab === "stock") {
    const r = await api(`/reports/stock?${qs({ as_of: end })}`);
    filters = asOf;
    body = `<table><thead><tr><th>Item</th><th>SKU</th><th class="num">Qty</th><th class="num">Avg cost</th><th class="num">Value</th></tr></thead><tbody>
      ${r.rows.map((x) => `<tr class="click" data-go="#/items/${x.item_id}"><td>${esc(x.name)} ${x.reorder ? `<span class="badge overdue">reorder</span>` : ""}</td><td>${esc(x.sku || "")}</td><td class="num">${esc(num(x.qty))} ${esc(x.unit || "")}</td><td class="num">${money(x.avg_cost)}</td><td class="num">${money(x.value)}</td></tr>`).join("") || `<tr><td colspan="5" class="empty">No stock items</td></tr>`}
      <tr class="total"><td colspan="4">Total stock value</td><td class="num">${money(r.total_value)}</td></tr></tbody></table>`;
  } else if (tab === "bankrec") {
    const acctId = params.get("account") || banks()[0]?.id;
    const sb = params.get("statement_balance");
    const r = await api(`/reports/bank-reconciliation?${qs({ account_id: acctId, as_of: end, statement_balance: sb })}`);
    filters = `<div><label>Account</label><select name="account">${banks().map((a) => opt(a.id, `${a.code} ${a.name}`, acctId)).join("")}</select></div>${asOf}
      <div><label>Statement closing balance</label><input type="number" step="0.01" name="statement_balance" value="${esc(sb || "")}"></div>`;
    body = `<table>
      <tr><td>Balance in books</td><td class="num">${amt(r.book_balance)}</td></tr>
      <tr><td>Less: transactions not yet on the statement (${r.uncleared.length})</td><td class="num">${amt(-num(r.uncleared_total))}</td></tr>
      <tr class="sub"><td>Expected statement balance</td><td class="num">${amt(r.expected_statement_balance)}</td></tr>
      <tr><td>Plus: statement lines not yet reviewed (${r.unmatched_statement_lines})</td><td class="num">${amt(r.unmatched_statement_total)}</td></tr>
      ${sb !== null ? `<tr><td>Statement balance entered</td><td class="num">${amt(r.statement_balance)}</td></tr>
      <tr class="total"><td>Difference ${r.reconciled ? "✓ reconciled" : ""}</td><td class="num">${amt(r.difference)}</td></tr>` : ""}</table>
      ${r.uncleared.length ? `<h2>Not yet on the statement</h2><table>${r.uncleared.map((x) => `<tr class="click" data-go="#/journals/${x.entry_id}"><td>${esc(x.date)}</td><td>${esc(x.number)}</td><td>${esc(x.memo || "")}</td><td class="num">${amt(x.amount)}</td></tr>`).join("")}</table>` : ""}
      ${r.unmatched_statement_lines ? `<p><a href="#/banking?account=${acctId}">Review ${r.unmatched_statement_lines} statement line(s)</a></p>` : ""}`;
  } else if (tab === "ledger") {
    const acctId = params.get("account") || S.accounts.find((a) => a.system_key === "bank")?.id;
    const r = await api(`/reports/general-ledger/${acctId}?${qs({ start, end })}`);
    filters = `<div><label>Account</label><select name="account">${S.accounts.map((a) => opt(a.id, `${a.code} ${a.name}`, acctId)).join("")}</select></div>` + range();
    body = `<p class="muted">${esc(r.account.code)} ${esc(r.account.name)} · ${esc(r.start)} to ${esc(r.end)}</p><div class="table-wrap"><table><thead><tr><th>Date</th><th>Entry</th><th>Description</th><th class="num">Debit</th><th class="num">Credit</th><th class="num">Balance</th></tr></thead><tbody>
      <tr class="sub"><td colspan="5">Opening balance</td><td class="num">${amt(r.opening_balance)}</td></tr>
      ${r.rows.map((x) => `<tr class="click" data-go="#/journals/${x.entry_id}"><td>${esc(x.date)}</td><td>${esc(x.number)}</td><td>${esc(x.memo || "")}</td><td class="num">${num(x.debit) ? money(x.debit) : ""}</td><td class="num">${num(x.credit) ? money(x.credit) : ""}</td><td class="num">${amt(x.balance)}</td></tr>`).join("")}
      <tr class="total"><td colspan="5">Closing balance</td><td class="num">${amt(r.closing_balance)}</td></tr></tbody></table></div>`;
  }
  const tabs = reportTabs();
  shell("reports", `<h1>Reports</h1><div class="tabs no-print">${tabs.map(([k, l]) => `<a href="#/reports/${k}" class="${k === tab ? "active" : ""}">${l}</a>`).join("")}</div>
    <h2 class="print-only">${esc(S.org.name)}: ${esc(tabs.find(([k]) => k === tab)?.[1] || "")}</h2>
    <form id="rf" class="toolbar no-print" style="align-items:end;flex-wrap:wrap">${filters}<button>Run</button><button type="button" data-act="print">Print / PDF</button></form>
    <div class="panel">${body}</div>`);
  document.getElementById("rf").onsubmit = (e) => { e.preventDefault(); go(`#/reports/${tab}?${qs(formData(e.target))}`); };
}

// ---------- settings ----------
async function viewSettings() {
  const o = S.org, IN = o.country === "IN";
  const [members, me, gateways] = await Promise.all([api("/members"), api("/auth/me", { org: false }), api("/payment-gateways")]);
  S.taxRates = await api("/tax-rates");
  const gw = (p) => gateways.find((g) => g.provider === p && g.active);
  const fyMonth = o.fiscal_year_start_month;
  const lastFyEnd = (() => { const d = new Date(); let y = d.getFullYear(); if (d.getMonth() + 1 < fyMonth) y -= 1; const end = new Date(Date.UTC(y, fyMonth - 1, 1) - 86400000); return end.toISOString().slice(0, 10); })();
  shell("settings", `<h1>Settings</h1>
    <form id="of" class="panel"><h2 style="margin-top:0">Business details</h2><div class="grid">
      <div><label>Name</label><input name="name" value="${esc(o.name)}"></div>
      <div><label>${IN ? "GSTIN" : "EIN"}</label><input name="tax_id" value="${esc(o.tax_id || "")}"></div>
      <div><label>Email (shown on invoices, used for replies)</label><input name="email" type="email" value="${esc(o.email || "")}"></div>
      <div><label>Phone</label><input name="phone" value="${esc(o.phone || "")}"></div>
      <div style="grid-column:1/-1"><label>Street address</label><textarea name="address">${esc(o.address || "")}</textarea></div>
      <div><label>City</label><input name="city" value="${esc(o.city || "")}"></div>
      <div><label>${IN ? "PIN code" : "ZIP code"}</label><input name="postal_code" value="${esc(o.postal_code || "")}"></div>
      <div><label>State</label><input disabled value="${esc(stateName(o.country, o.state_code))}"></div>
      <div><label>Base currency</label><input disabled value="${esc(o.base_currency)}"></div>
      <div><label>Lock books up to (closing date)</label><input type="date" name="lock_date" value="${esc(o.lock_date || "")}"></div>
    </div><p class="muted">After you lock a date, nobody can post, edit or void transactions on or before it. Use this after filing returns or closing a month.</p>
    ${isAdmin() ? `<button class="primary">Save</button>` : ""}</form>

    <div class="panel"><h2 style="margin-top:0">Your sign-in security</h2>
      <p>Two-step sign-in is <b>${me.totp_enabled ? "on" : "off"}</b>.</p>
      <div class="toolbar">${me.totp_enabled ? `<button id="tfaOff">Turn off two-step sign-in</button>` : `<button class="primary" id="tfaOn">Turn on two-step sign-in</button>`}
        <button id="chpw">Change password</button><button id="outAll">Sign out on all devices</button></div>
      <div id="tfaBox"></div></div>

    <div class="panel"><h2 style="margin-top:0">${IN ? "GST rates" : "Sales tax rates"}</h2>
      <table><thead><tr><th>Name</th><th class="num">Rate %</th><th></th></tr></thead><tbody>
      ${S.taxRates.map((t) => `<tr><td><input data-tn="${t.id}" value="${esc(t.name)}" ${canWrite() ? "" : "disabled"}></td><td style="width:120px"><input data-tr="${t.id}" type="number" step="any" value="${esc(t.rate)}" ${canWrite() ? "" : "disabled"}></td><td style="width:80px">${canWrite() ? `<button class="link" data-save="${t.id}">Save</button>` : ""}</td></tr>`).join("")}
      </tbody></table>
      ${canWrite() ? `<form id="tf" class="toolbar" style="margin-top:.75rem"><input name="name" placeholder="${IN ? "e.g. GST 3%" : "e.g. Austin, TX 8.25%"}" required style="max-width:260px"><input name="rate" type="number" step="any" min="0" max="100" placeholder="Rate %" required style="max-width:120px"><button>Add rate</button></form>` : ""}
      ${IN ? `<p class="muted">Intra-state sales split into CGST + SGST automatically. Inter-state sales and exports use IGST.</p>` : `<p class="muted">US sales tax on invoices goes to Sales Tax Payable. Tax paid on bills is added to the expense. Rates are not looked up automatically; add the combined rate for each place you collect tax.</p>`}
    </div>

    <div class="panel"><h2 style="margin-top:0">Online payments</h2>
      <p class="muted">Connect your own ${IN ? "Razorpay or Stripe" : "Stripe or Razorpay"} account. Customers pay through a link on the invoice and the payment is recorded automatically. Fees are charged by the provider.</p>
      ${["stripe", "razorpay"].map((p) => `<div class="gw"><b>${cap(p)}</b> ${gw(p) ? `<span class="badge paid">connected</span><br><span class="muted">Webhook URL: <code>${esc(gw(p).webhook_url)}</code><br>${p === "stripe" ? "Add it in Stripe → Developers → Webhooks with the events checkout.session.completed and checkout.session.async_payment_succeeded." : "Add it in Razorpay → Settings → Webhooks with the event payment_link.paid."}</span>` : `<span class="badge">not connected</span>`}
        ${isAdmin() ? `<div class="toolbar" style="margin-top:.5rem"><button data-gw="${p}">${gw(p) ? "Update keys" : "Connect"}</button>${gw(p) ? `<button class="link" data-gwoff="${p}">Disconnect</button>` : ""}</div>` : ""}</div>`).join("")}
    </div>

    <div class="panel"><h2 style="margin-top:0">Team</h2><table><thead><tr><th>Name</th><th>Email</th><th>Role</th></tr></thead><tbody>
      ${members.map((m) => `<tr><td>${esc(m.name)}</td><td>${esc(m.email)}</td><td><span class="badge">${esc(m.role)}</span></td></tr>`).join("")}</tbody></table>
      ${isAdmin() ? `<form id="mf" class="toolbar" style="margin-top:.75rem"><input name="email" type="email" placeholder="colleague@company.com" required style="max-width:280px"><select name="role" style="max-width:160px">${opt("accountant", "Accountant")}${opt("viewer", "Viewer (read-only)")}${opt("admin", "Admin")}</select><button>Add member</button></form><p class="muted">The person must create an account first.</p>` : ""}
    </div>

    ${isAdmin() ? `<div class="panel"><h2 style="margin-top:0">Close the financial year</h2>
      <p class="muted">Moves the year's profit or loss into retained earnings and locks the books up to the year end. You can reverse the closing entry from Journal entries if needed.</p>
      <form id="yf" class="toolbar"><input type="date" name="fy_end" value="${esc(lastFyEnd)}" style="max-width:180px"><button class="danger">Close year</button></form></div>
    <div class="panel"><h2 style="margin-top:0">Audit log</h2><div id="audit" class="muted">Loading…</div></div>` : ""}`);

  const on = (eid, fn) => { const el = document.getElementById(eid); if (el) el.onclick = run(fn); };
  document.getElementById("of").onsubmit = run(async (e) => {
    e.preventDefault();
    const f = formData(e.target);
    await api("", { method: "PATCH", body: { ...f, clear_lock_date: !f.lock_date } });
    S.org = null; await loadOrg(); toast("Saved"); await viewSettings();
  });
  on("tfaOn", async () => {
    const r = await api("/auth/2fa/setup", { method: "POST", org: false });
    document.getElementById("tfaBox").innerHTML = `<form id="tfaF" class="panel" style="margin-top:1rem">
      <p>1. In Google Authenticator, Microsoft Authenticator, 1Password or similar, add an account using this key:</p>
      <p><code style="font-size:1.1rem;letter-spacing:.1em">${esc(r.secret.match(/.{1,4}/g).join(" "))}</code></p>
      <p class="muted">On a phone with an authenticator app you can also <a href="${esc(r.otpauth_uri)}">open this link</a>.</p>
      <p>2. Enter the 6-digit code it shows:</p>
      <div class="toolbar"><input name="code" inputmode="numeric" maxlength="6" required style="max-width:140px"><button class="primary">Turn on</button></div></form>`;
    document.getElementById("tfaF").onsubmit = run(async (e) => {
      e.preventDefault();
      const res = await api("/auth/2fa/enable", { method: "POST", body: formData(e.target), org: false });
      document.getElementById("tfaBox").innerHTML = `<div class="panel" style="margin-top:1rem"><p><b>Two-step sign-in is on.</b> Save these recovery codes somewhere safe. Each one works once if you lose your phone.</p>
        <pre>${res.recovery_codes.map(esc).join("\n")}</pre><button data-act="settings">I saved them</button></div>`;
    });
  });
  on("tfaOff", async () => dialog(`<form><h2 style="margin-top:0">Turn off two-step sign-in</h2><div class="field"><label>Your password</label><input type="password" name="password" required></div>
      <div class="toolbar"><button class="danger">Turn off</button><button type="button" data-close>Cancel</button></div></form>`,
    async (f) => { await api("/auth/2fa/disable", { method: "POST", body: f, org: false }); toast("Two-step sign-in is off"); viewSettings(); }));
  on("chpw", async () => dialog(`<form><h2 style="margin-top:0">Change password</h2>
      <div class="field"><label>Current password</label><input type="password" name="current_password" required autocomplete="current-password"></div>
      <div class="field"><label>New password (min 8 characters)</label><input type="password" name="new_password" minlength="8" required autocomplete="new-password"></div>
      <p class="muted">Other devices will be signed out.</p>
      <div class="toolbar"><button class="primary">Change</button><button type="button" data-close>Cancel</button></div></form>`,
    async (f) => { const r = await api("/auth/change-password", { method: "POST", body: f, org: false }); S.token = r.access_token; localStorage.setItem("token", S.token); toast("Password changed"); }));
  on("outAll", async () => { if (!confirm("Sign out on every device, including this one?")) return; await api("/auth/logout-all", { method: "POST", org: false }); logout(); });
  const tf = document.getElementById("tf");
  if (tf) tf.onsubmit = run(async (e) => { e.preventDefault(); await api("/tax-rates", { method: "POST", body: formData(e.target) }); toast("Tax rate added"); viewSettings(); });
  $app.querySelectorAll("[data-save]").forEach((b) => (b.onclick = run(async () => {
    const id = b.dataset.save;
    await api(`/tax-rates/${id}`, { method: "PATCH", body: { name: $app.querySelector(`[data-tn="${id}"]`).value, rate: $app.querySelector(`[data-tr="${id}"]`).value } });
    toast("Tax rate updated"); viewSettings();
  })));
  $app.querySelectorAll("[data-gw]").forEach((b) => (b.onclick = () => {
    const p = b.dataset.gw;
    dialog(`<form><h2 style="margin-top:0">Connect ${cap(p)}</h2>
      ${p === "razorpay" ? `<div class="field"><label>Key ID</label><input name="key_id" required placeholder="rzp_live_…"></div>` : ""}
      <div class="field"><label>${p === "stripe" ? "Secret key (sk_live_… or a restricted key rk_live_…)" : "Key secret"}</label><input name="secret_key" type="password" required autocomplete="off"></div>
      <div class="field"><label>Webhook signing secret${p === "stripe" ? " (whsec_…)" : ""}</label><input name="webhook_secret" type="password" required autocomplete="off"></div>
      <div class="field"><label>Deposit account</label><select name="deposit_account_id"><option value="">Create "${cap(p)} balance" account</option>${banks().map((a) => opt(a.id, `${a.code} ${a.name}`)).join("")}</select></div>
      <p class="muted">Keys are stored encrypted and never shown again.</p>
      <div class="toolbar"><button class="primary">Save</button><button type="button" data-close>Cancel</button></div></form>`,
    async (f) => { f.deposit_account_id = f.deposit_account_id ? Number(f.deposit_account_id) : null; await api(`/payment-gateways/${p}`, { method: "PUT", body: f }); await refreshAccounts(); toast(`${cap(p)} connected`); viewSettings(); });
  }));
  $app.querySelectorAll("[data-gwoff]").forEach((b) => (b.onclick = run(async () => { if (!confirm("Disconnect? Existing links stop recording payments.")) return; await api(`/payment-gateways/${b.dataset.gwoff}`, { method: "DELETE" }); viewSettings(); })));
  const mf = document.getElementById("mf");
  if (mf) mf.onsubmit = run(async (e) => { e.preventDefault(); await api("/members", { method: "POST", body: formData(e.target) }); toast("Member added"); viewSettings(); });
  const yf = document.getElementById("yf");
  if (yf) yf.onsubmit = run(async (e) => {
    e.preventDefault();
    const { fy_end } = formData(e.target);
    if (!confirm(`Close the year ending ${fy_end}? The books will be locked up to that date.`)) return;
    const j = await api(`/year-end-close?fy_end=${fy_end}`, { method: "POST" });
    S.org = null; await loadOrg(); toast(`Year closed (${j.number})`); viewSettings();
  });
  if (isAdmin()) {
    const log = await api("/audit-log?limit=50");
    document.getElementById("audit").innerHTML = `<div class="table-wrap"><table><thead><tr><th>When</th><th>User</th><th>Action</th><th>Record</th></tr></thead><tbody>
      ${log.map((a) => `<tr><td>${esc(new Date(a.at).toLocaleString())}</td><td>${esc(a.user || "")}</td><td>${esc(a.action)}</td><td>${esc(a.entity)} #${esc(a.entity_id ?? "")} ${a.detail?.number ? esc(a.detail.number) : ""}</td></tr>`).join("")}</tbody></table></div>`;
  }
}

// ---------- router ----------
// Clicks on rows and buttons marked data-go / data-act (no inline handlers, so the page can run
// under a Content-Security-Policy that forbids inline script).
document.addEventListener("click", (e) => {
  const act = e.target.closest("[data-act]");
  if (act) { e.preventDefault(); if (act.dataset.act === "print") window.print(); else if (act.dataset.act === "settings") viewSettings(); return; }
  const row = e.target.closest("[data-go]");
  if (!row) return;
  const inner = e.target.closest("a, button, input, select, textarea, label");
  if (inner && row.contains(inner) && inner !== row) return;  // a control inside the row does its own thing
  go(row.dataset.go);
});

// Forms are written as <label>Name</label><input>. Link each such label to its field (for/id) so
// screen readers announce the field's name and clicking the label focuses it.
let labelSeq = 0;
function linkLabels(root) {
  root.querySelectorAll?.("label:not([for])").forEach((l) => {
    if (l.querySelector("input, select, textarea")) return;  // already wraps its field
    const f = l.nextElementSibling;
    if (!f || !f.matches("input, select, textarea")) return;
    if (!f.id) f.id = `f${++labelSeq}`;
    l.htmlFor = f.id;
  });
}
// Fields with no label of their own (table cells in line editors, lists) are named after their
// column heading, else their placeholder or field name. Empty header cells get hidden text.
function nameFields(root) {
  root.querySelectorAll?.("input:not([type=hidden]), select, textarea").forEach((f) => {
    if (f.labels?.length || f.hasAttribute("aria-label") || f.hasAttribute("aria-labelledby")) return;
    const td = f.closest("td");
    const th = td && td.closest("table")?.tHead?.rows[0]?.cells[td.cellIndex];
    const name = th?.textContent.trim() || f.placeholder || f.title ||
      (f.name || "").replace(/_id$/, "").replace(/_/g, " ");
    if (name) f.setAttribute("aria-label", name);
  });
  // Wide tables scroll sideways on phones: let keyboard users focus them to scroll.
  root.querySelectorAll?.(".table-wrap:not([tabindex])").forEach((w) => {
    w.tabIndex = 0; w.setAttribute("role", "region"); w.setAttribute("aria-label", "Table");
  });
  root.querySelectorAll?.("th:empty").forEach((th) => (th.innerHTML = `<span class="sr-only">Actions</span>`));
}
new MutationObserver((ms) => ms.forEach((m) => m.addedNodes.forEach((n) => n.nodeType === 1 && (linkLabels(n.parentNode || n), nameFields(n.parentNode || n)))))
  .observe(document.body, { childList: true, subtree: true });

let draws = 0;
let renderSeq = 0, renderDone = 0, drawsAtDone = 0;
async function render() {
  // If an older page finishes loading after a newer one and draws over it, draw the current page again.
  // Only then: redrawing for nothing would wipe whatever the user has started typing.
  const seq = ++renderSeq;
  try { await route(); } finally {
    if (seq === renderSeq) { renderDone = seq; drawsAtDone = draws; }
    else if (renderDone === renderSeq && draws > drawsAtDone) render();
  }
}
async function route() {
  const [path, query] = (location.hash.slice(1) || "/").split("?");
  const params = new URLSearchParams(query || "");
  const parts = path.split("/").filter(Boolean);
  if (location.pathname.startsWith("/i/")) return viewPublicDoc(location.pathname.slice(3));
  try {
    if (!S.meta) S.meta = await api("/meta", { org: false });
    if (["register", "forgot", "reset"].includes(parts[0]) && !(parts[0] === "register" && S.token)) return viewLogin(parts[0], params);
    if (!S.token) return viewLogin("login");
    if (parts[0] === "orgs" || !S.orgId) return await viewOrgs();
    await loadOrg();
    const [section, id, sub] = parts;
    if (DOCS[section]) {
      if (id === "new") return await viewDocForm(section, null, params);
      if (id && sub === "edit") return await viewDocForm(section, id);
      if (id) return await viewDoc(section, id);
      return await viewDocList(section, params.get("status"));
    }
    switch (section) {
      case "items": return id === "new" ? await viewItemForm(null, params) : id ? await viewItemForm(id) : await viewItems();
      case "stock": return await viewStock();
      case "vouchers": return id === "new" ? await viewVoucherForm(params.get("kind")) : id ? await viewVoucher(id) : await viewVouchers(params.get("kind"));
      case "recurring": return id === "new" ? await viewRecurringForm() : id ? await viewRecurringForm(id) : await viewRecurring();
      case "banking": return await viewBanking(params);
      case "contacts":
        if (id === "new") return await viewContactForm();
        if (id) return await viewContactForm(id);
        return await viewContacts();
      case "accounts": return await viewAccounts();
      case "journals":
        if (id === "new") return await viewJournalForm();
        if (id) return await viewJournal(id);
        return await viewJournals();
      case "reports": await refreshAccounts(); return await viewReports(id, params);
      case "settings": return await viewSettings();
      default: return await viewDashboard();
    }
  } catch (e) {
    if (e.stale) return;
    toast(e.message, true);
    if (/not found/i.test(e.message) && S.orgId && !S.org) { S.orgId = null; localStorage.removeItem("orgId"); go("#/orgs"); }
  }
}
window.addEventListener("hashchange", render);
window.addEventListener("unhandledrejection", (e) => { if (e.reason?.stale) e.preventDefault(); });
render();
if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});
