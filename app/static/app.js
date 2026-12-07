"use strict";
// Ledger web client: a small dependency-free single-page app.

const S = {
  token: localStorage.getItem("token"),
  orgId: Number(localStorage.getItem("orgId")) || null,
  org: null, meta: null, accounts: [], taxRates: [],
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
  return o;
}
const opt = (value, label, sel) => `<option value="${esc(value)}" ${String(value) === String(sel) ? "selected" : ""}>${esc(label)}</option>`;
const statesFor = (country) => (S.meta?.states?.[country]) || {};
const stateName = (country, code) => statesFor(country)[code] || code || "";

async function api(path, { method = "GET", body, org = true } = {}) {
  const url = org ? `/api/orgs/${S.orgId}${path}` : `/api${path}`;
  const res = await fetch(url, {
    method,
    headers: { "Content-Type": "application/json", ...(S.token ? { Authorization: `Bearer ${S.token}` } : {}) },
    body: body ? JSON.stringify(body) : undefined,
  });
  if (res.status === 401) { logout(); throw new Error("Please sign in again"); }
  if (res.status === 204) return null;
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const d = data.detail;
    throw new Error(Array.isArray(d) ? d.map((e) => `${e.loc?.slice(-1)[0]}: ${e.msg}`).join("; ") : d || res.statusText);
  }
  return data;
}
const run = (fn) => async (...a) => { try { await fn(...a); } catch (e) { toast(e.message, true); } };

function logout() {
  localStorage.clear(); S.token = null; S.orgId = null; S.org = null; location.hash = "#/login"; render();
}
function go(hash) { location.hash = hash; }

// ---------- layout ----------
const NAV = [
  ["dashboard", "Dashboard"], ["invoices", "Invoices"], ["bills", "Bills"], ["contacts", "Customers & Vendors"],
  ["accounts", "Chart of Accounts"], ["journals", "Journal Entries"], ["reports", "Reports"], ["settings", "Settings"],
];
function shell(active, html) {
  const o = S.org;
  $app.innerHTML = `<div class="layout">
    <nav class="side">
      <div class="org">${esc(o.name)}<small>${esc(S.meta.countries[o.country].name)} · ${esc(o.base_currency)} · ${esc(o.role)}</small></div>
      ${NAV.map(([k, l]) => `<a href="#/${k}" class="${active === k ? "active" : ""}">${l}</a>`).join("")}
      <div class="spacer"></div>
      <a href="#/orgs">Switch business</a>
      <a id="logout">Sign out</a>
    </nav>
    <main>${html}</main></div>`;
  document.getElementById("logout").onclick = logout;
}
const canWrite = () => ["owner", "admin", "accountant"].includes(S.org?.role);

// ---------- auth & org selection ----------
function viewLogin(mode = "login") {
  const reg = mode === "register";
  $app.innerHTML = `<div class="auth panel">
    <h1>${reg ? "Create your account" : "Sign in"}</h1>
    <form id="f">
      ${reg ? `<div class="field"><label>Name</label><input name="name" required></div>` : ""}
      <div class="field"><label>Email</label><input name="email" type="email" required autocomplete="email"></div>
      <div class="field"><label>Password${reg ? " (min 8 characters)" : ""}</label><input name="password" type="password" minlength="${reg ? 8 : 1}" required></div>
      <button class="primary" style="width:100%">${reg ? "Create account" : "Sign in"}</button>
    </form>
    <p class="muted" style="text-align:center">${reg ? `Already have an account? <a href="#/login">Sign in</a>` : `New here? <a href="#/register">Create an account</a>`}</p>
  </div>`;
  document.getElementById("f").onsubmit = run(async (e) => {
    e.preventDefault();
    const r = await api(reg ? "/auth/register" : "/auth/login", { method: "POST", body: formData(e.target), org: false });
    S.token = r.access_token; localStorage.setItem("token", S.token);
    go("#/orgs");
  });
}

async function viewOrgs() {
  const orgs = await api("/orgs", { org: false });
  const countryOpts = Object.entries(S.meta.countries).map(([k, v]) => opt(k, v.name)).join("");
  $app.innerHTML = `<div class="auth" style="max-width:640px">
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
}
async function refreshAccounts() { S.accounts = await api("/accounts"); }

// ---------- dashboard ----------
async function viewDashboard() {
  const [d, inv] = await Promise.all([api("/reports/dashboard"), api("/invoices?status=overdue")]);
  shell("dashboard", `<h1>Dashboard</h1>
    <div class="cards">
      ${[["Cash & bank", d.cash], ["Receivables", d.receivables], ["Payables", d.payables],
         ["Income (this FY)", d.income_ytd], ["Expenses (this FY)", d.expenses_ytd], ["Net profit (this FY)", d.net_profit_ytd]]
        .map(([l, v]) => `<div class="card"><div class="label">${l}</div><div class="value">${amt(v)}</div></div>`).join("")}
    </div>
    <p class="muted">Fiscal year started ${esc(d.fiscal_year_start)}.</p>
    <h2>Overdue invoices (${d.overdue_invoices})</h2>
    ${docTable(inv, "invoices")}
    ${canWrite() ? `<div class="toolbar" style="margin-top:1rem"><button class="primary" onclick="go('#/invoices/new')">New invoice</button><button onclick="go('#/bills/new')">New bill</button></div>` : ""}`);
}

// ---------- invoices & bills ----------
function statusBadge(d) {
  return `<span class="badge ${esc(d.status)}">${esc(d.status)}</span>${d.overdue ? ` <span class="badge overdue">overdue</span>` : ""}`;
}
function docTable(rows, path) {
  if (!rows.length) return `<div class="panel empty">Nothing here yet.</div>`;
  return `<div class="table-wrap"><table><thead><tr><th>Number</th><th>${path === "bills" ? "Vendor" : "Customer"}</th><th>Date</th><th>Due</th><th>Status</th><th class="num">Total</th><th class="num">Due</th></tr></thead><tbody>
    ${rows.map((d) => `<tr class="click" onclick="go('#/${path}/${d.id}')"><td>${esc(d.number)}</td><td>${esc(d.contact.name)}</td><td>${esc(d.issue_date)}</td><td>${esc(d.due_date)}</td><td>${statusBadge(d)}</td><td class="num">${money(d.total, d.currency)}</td><td class="num">${money(d.amount_due, d.currency)}</td></tr>`).join("")}
  </tbody></table></div>`;
}

async function viewDocList(path, status) {
  const label = path === "bills" ? "Bills" : "Invoices";
  const rows = await api(`/${path}${status ? `?status=${status}` : ""}`);
  const tabs = ["", "draft", "open", "partial", "overdue", "paid", "void"];
  shell(path, `<div class="toolbar"><h1 class="grow" style="margin:0">${label}</h1>
      ${canWrite() ? `<button class="primary" onclick="go('#/${path}/new')">New ${path === "bills" ? "bill" : "invoice"}</button>` : ""}</div>
    <div class="tabs">${tabs.map((t) => `<a href="#/${path}${t ? `?status=${t}` : ""}" class="${(status || "") === t ? "active" : ""}">${t || "all"}</a>`).join("")}</div>
    ${docTable(rows, path)}`);
}

async function viewDocForm(path, id) {
  const isBill = path === "bills";
  const docType = isBill ? "bill" : "invoice";
  const contacts = await api(`/contacts?kind=${isBill ? "vendor" : "customer"}`);
  const existing = id ? await api(`/${path}/${id}`) : null;
  const IN = S.org.country === "IN";
  const lineAccounts = S.accounts.filter((a) => a.is_active && (isBill ? ["expense", "asset"].includes(a.type) && a.subtype !== "bank" && a.subtype !== "receivable" && a.subtype !== "tax" : a.type === "income"));
  const defaultAcct = S.accounts.find((a) => a.system_key === (isBill ? "expenses" : "sales"));
  const taxes = S.taxRates.filter((t) => t.is_active);
  if (!contacts.length) {
    shell(path, `<h1>New ${docType}</h1><div class="panel empty">Add a ${isBill ? "vendor" : "customer"} first. <a href="#/contacts/new">Add contact</a></div>`);
    return;
  }
  const d = existing || { issue_date: today(), lines: [{ description: "", quantity: 1, unit_price: "", account_id: defaultAcct?.id }] };
  const lineRow = (l = {}) => `<tr>
      <td><input name="description" value="${esc(l.description)}" required placeholder="Description"></td>
      ${IN ? `<td style="width:95px"><input name="hsn_sac" value="${esc(l.hsn_sac)}" placeholder="HSN/SAC"></td>` : ""}
      <td style="width:80px"><input name="quantity" type="number" step="any" min="0" value="${esc(l.quantity ?? 1)}"></td>
      <td style="width:120px"><input name="unit_price" type="number" step="0.01" min="0" value="${esc(l.unit_price)}" required></td>
      <td style="width:190px"><select name="account_id">${lineAccounts.map((a) => opt(a.id, `${a.code} ${a.name}`, l.account_id || defaultAcct?.id)).join("")}</select></td>
      <td style="width:170px"><select name="tax_rate_id"><option value="">No tax</option>${taxes.map((t) => opt(t.id, t.name, l.tax_rate_id)).join("")}</select></td>
      <td class="num" style="width:110px" data-amt></td>
      <td style="width:30px"><button type="button" class="link" data-del title="Remove line">✕</button></td></tr>`;
  shell(path, `<h1>${existing ? `Edit ${esc(existing.number)}` : `New ${docType}`}</h1>
    <form id="f"><div class="panel"><div class="grid">
      <div><label>${isBill ? "Vendor" : "Customer"}</label><select name="contact_id" id="contact">${contacts.map((c) => opt(c.id, c.name, d.contact?.id)).join("")}</select></div>
      <div><label>${isBill ? "Bill date" : "Invoice date"}</label><input type="date" name="issue_date" value="${esc(d.issue_date)}" required></div>
      <div><label>Due date (default +30 days)</label><input type="date" name="due_date" value="${esc(d.due_date || "")}"></div>
      <div><label>${isBill ? "Vendor bill #" : "PO / reference"}</label><input name="reference" value="${esc(d.reference || "")}"></div>
      <div id="fxBox"><label id="fxLbl">Exchange rate</label><input name="exchange_rate" type="number" step="any" min="0" value="${esc(d.exchange_rate || "")}"></div>
      ${IN ? `<div><label>Place of supply</label><select name="place_of_supply" id="pos"><option value="">Auto (from contact)</option>${Object.entries(statesFor("IN")).map(([k, v]) => opt(k, `${k} - ${v}`, existing?.place_of_supply)).join("")}</select></div>` : ""}
    </div></div>
    <div class="panel"><table class="lines"><thead><tr><th>Item</th>${IN ? "<th>HSN/SAC</th>" : ""}<th>Qty</th><th>Price</th><th>Account</th><th>${IN ? "GST" : "Tax"}</th><th class="num">Amount</th><th></th></tr></thead>
      <tbody id="lines">${d.lines.map(lineRow).join("")}</tbody></table>
      <button type="button" id="addLine" style="margin-top:.5rem">+ Add line</button>
      <div class="totals"><div><span>Subtotal</span><span id="sub"></span></div><div><span>Tax (estimate)</span><span id="tax"></span></div><div class="grand"><span>Total</span><span id="tot"></span></div></div>
    </div>
    <div class="panel"><label>Notes / terms</label><textarea name="notes">${esc(d.notes || "")}</textarea></div>
    <div class="toolbar"><button type="submit" name="act" value="draft">Save draft</button><button class="primary" type="submit" name="act" value="post">Save & approve</button><a href="#/${path}">Cancel</a></div></form>`);

  const tbody = document.getElementById("lines");
  const contactSel = document.getElementById("contact");
  const curOf = () => contacts.find((c) => String(c.id) === contactSel.value)?.currency || S.org.base_currency;
  const recalc = () => {
    let sub = 0, tax = 0;
    tbody.querySelectorAll("tr").forEach((tr) => {
      const q = num(tr.querySelector("[name=quantity]").value), p = num(tr.querySelector("[name=unit_price]").value);
      const line = Math.round(q * p * 100) / 100;
      const rate = num(taxes.find((t) => String(t.id) === tr.querySelector("[name=tax_rate_id]").value)?.rate);
      sub += line; tax += Math.round(line * rate) / 100;
      tr.querySelector("[data-amt]").textContent = money(line, curOf());
    });
    document.getElementById("sub").textContent = money(sub, curOf());
    document.getElementById("tax").textContent = money(tax, curOf());
    document.getElementById("tot").textContent = money(sub + tax, curOf());
    const foreign = curOf() !== S.org.base_currency;
    document.getElementById("fxBox").style.display = foreign ? "" : "none";
    document.getElementById("fxLbl").textContent = `Exchange rate: 1 ${curOf()} = ? ${S.org.base_currency}`;
  };
  tbody.addEventListener("input", recalc);
  tbody.addEventListener("click", (e) => { if (e.target.dataset.del !== undefined && tbody.rows.length > 1) { e.target.closest("tr").remove(); recalc(); } });
  contactSel.onchange = recalc;
  document.getElementById("addLine").onclick = () => { tbody.insertAdjacentHTML("beforeend", lineRow()); recalc(); };
  recalc();

  document.getElementById("f").onsubmit = run(async (e) => {
    e.preventDefault();
    const act = e.submitter?.value || "draft";
    const f = formData(e.target);
    const lines = [...tbody.rows].map((tr) => {
      const g = (n) => tr.querySelector(`[name=${n}]`)?.value || null;
      return { description: g("description"), hsn_sac: g("hsn_sac"), quantity: g("quantity") || "1", unit_price: g("unit_price"),
               account_id: Number(g("account_id")) || null, tax_rate_id: Number(g("tax_rate_id")) || null };
    });
    const body = { contact_id: Number(f.contact_id), issue_date: f.issue_date, due_date: f.due_date, reference: f.reference,
                   notes: f.notes, place_of_supply: f.place_of_supply, lines,
                   exchange_rate: curOf() !== S.org.base_currency ? f.exchange_rate : null };
    let doc;
    if (existing) {
      doc = await api(`/${path}/${existing.id}`, { method: "PUT", body });
      if (act === "post") doc = await api(`/${path}/${doc.id}/post`, { method: "POST" });
    } else {
      doc = await api(`/${path}${act === "post" ? "?post=true" : ""}`, { method: "POST", body });
    }
    toast(`${doc.number} ${act === "post" ? "approved" : "saved"}`);
    go(`#/${path}/${doc.id}`);
  });
}

async function viewDoc(path, id) {
  const d = await api(`/${path}/${id}`);
  const isBill = path === "bills";
  const o = S.org, c = d.contact, IN = o.country === "IN";
  const cur = d.currency;
  const taxLines = {};
  d.lines.forEach((l) => Object.entries(l.tax_detail).forEach(([k, v]) => {
    const name = { output_cgst: "CGST", output_sgst: "SGST", output_igst: "IGST", input_cgst: "CGST", input_sgst: "SGST", input_igst: "IGST", sales_tax_payable: "Sales tax", capitalize: "Sales tax" }[k] || k;
    taxLines[name] = (taxLines[name] || 0) + num(v);
  }));
  const actions = [];
  if (canWrite()) {
    if (d.status === "draft") actions.push(`<button onclick="go('#/${path}/${d.id}/edit')">Edit</button>`, `<button class="primary" id="post">Approve</button>`, `<button class="danger" id="del">Delete draft</button>`);
    if (["open", "partial"].includes(d.status)) actions.push(`<button class="primary" id="pay">Record ${isBill ? "payment" : "receipt"}</button>`);
    if (["open", "partial", "paid"].includes(d.status)) actions.push(`<button class="danger" id="void">Void</button>`);
  }
  actions.push(`<button onclick="window.print()">Print / PDF</button>`);
  const title = d.status === "draft" ? `Draft ${isBill ? "bill" : "invoice"}` : isBill ? "Bill" : IN && o.tax_id ? "Tax Invoice" : "Invoice";
  shell(path, `<div class="toolbar"><a href="#/${path}">← ${isBill ? "Bills" : "Invoices"}</a><span class="grow"></span>${actions.join("")}</div>
    <div class="panel">
      <div class="doc-head">
        <div><h1 style="margin-bottom:.25rem">${title}${d.status === "draft" ? "" : ` ${esc(d.number)}`}</h1>${statusBadge(d)}
          <div class="who" style="margin-top:.75rem"><b>${esc(isBill ? c.name : o.name)}</b>
${esc(isBill ? c.address || "" : o.address || "")}
${esc(isBill ? (c.tax_id ? (IN ? "GSTIN: " : "Tax ID: ") + c.tax_id : "") : o.tax_id ? (IN ? "GSTIN: " : "EIN: ") + o.tax_id : "")}</div></div>
        <div class="who"><span class="muted">${isBill ? "Billed to" : "Bill to"}</span>
<b>${esc(isBill ? o.name : c.name)}</b>
${esc(isBill ? o.address || "" : c.address || "")}
${esc(isBill ? "" : c.tax_id ? (IN ? "GSTIN: " : "Tax ID: ") + c.tax_id : "")}</div>
        <div><table style="width:auto">
          <tr><td class="muted">Date</td><td>${esc(d.issue_date)}</td></tr>
          <tr><td class="muted">Due</td><td>${esc(d.due_date)}</td></tr>
          ${d.reference ? `<tr><td class="muted">Reference</td><td>${esc(d.reference)}</td></tr>` : ""}
          ${IN && d.place_of_supply ? `<tr><td class="muted">Place of supply</td><td>${esc(d.place_of_supply)} - ${esc(stateName("IN", d.place_of_supply))}</td></tr>` : ""}
          ${cur !== o.base_currency ? `<tr><td class="muted">Exchange rate</td><td>1 ${esc(cur)} = ${esc(d.exchange_rate)} ${esc(o.base_currency)}</td></tr>` : ""}
        </table></div>
      </div>
      <table style="margin-top:1rem"><thead><tr><th>#</th><th>Description</th>${IN ? "<th>HSN/SAC</th>" : ""}<th class="num">Qty</th><th class="num">Rate</th><th class="num">Tax</th><th class="num">Amount</th></tr></thead><tbody>
        ${d.lines.map((l) => `<tr><td>${l.position}</td><td>${esc(l.description)}</td>${IN ? `<td>${esc(l.hsn_sac || "")}</td>` : ""}<td class="num">${esc(num(l.quantity))}</td><td class="num">${money(l.unit_price, cur)}</td><td class="num">${money(l.tax_amount, cur)}</td><td class="num">${money(l.amount, cur)}</td></tr>`).join("")}
      </tbody></table>
      <div class="totals">
        <div><span>Subtotal</span><span>${money(d.subtotal, cur)}</span></div>
        ${Object.entries(taxLines).map(([k, v]) => `<div><span>${esc(k)}</span><span>${money(v, cur)}</span></div>`).join("")}
        <div class="grand"><span>Total</span><span>${money(d.total, cur)}</span></div>
        ${num(d.amount_paid) ? `<div><span>Paid</span><span>${money(d.amount_paid, cur)}</span></div>` : ""}
        <div><b>Amount due</b><b>${money(d.amount_due, cur)}</b></div>
      </div>
      ${d.notes ? `<p class="who" style="margin-top:1rem">${esc(d.notes)}</p>` : ""}
    </div>
    ${d.payments.length ? `<div class="panel no-print"><h2 style="margin-top:0">Payments</h2><table><thead><tr><th>Number</th><th>Date</th><th>Method</th><th>Status</th><th class="num">Amount</th><th></th></tr></thead><tbody>
      ${d.payments.map((p) => `<tr><td>${esc(p.number)}</td><td>${esc(p.date)}</td><td>${esc(p.method || "")} ${esc(p.reference || "")}</td><td><span class="badge ${p.status === "void" ? "void" : "paid"}">${esc(p.status)}</span></td><td class="num">${money(p.amount, cur)}</td>
        <td class="right">${canWrite() && p.status !== "void" ? `<button class="link" data-voidpay="${p.id}">Void</button>` : ""}</td></tr>`).join("")}
      </tbody></table></div>` : ""}
    ${d.journal_entry_id ? `<p class="muted no-print">Journal entry: <a href="#/journals/${d.journal_entry_id}">view posting</a></p>` : ""}`);

  const on = (id, fn) => { const el = document.getElementById(id); if (el) el.onclick = run(fn); };
  on("post", async () => { await api(`/${path}/${d.id}/post`, { method: "POST" }); toast("Approved and posted to the ledger"); viewDoc(path, id); });
  on("del", async () => { if (!confirm("Delete this draft?")) return; await api(`/${path}/${d.id}`, { method: "DELETE" }); go(`#/${path}`); });
  on("void", async () => { if (!confirm(`Void ${d.number}? A reversing journal entry will be posted.`)) return; await api(`/${path}/${d.id}/void`, { method: "POST" }); toast("Voided"); viewDoc(path, id); });
  on("pay", async () => paymentDialog(path, d));
  $app.querySelectorAll("[data-voidpay]").forEach((b) => (b.onclick = run(async () => {
    if (!confirm("Void this payment?")) return;
    await api(`/payments/${b.dataset.voidpay}/void`, { method: "POST" }); toast("Payment voided"); viewDoc(path, id);
  })));
}

function paymentDialog(path, d) {
  const banks = S.accounts.filter((a) => a.subtype === "bank" && a.is_active);
  const foreign = d.currency !== S.org.base_currency;
  const dlg = document.createElement("dialog");
  dlg.innerHTML = `<form id="pf"><h2 style="margin-top:0">Record ${path === "bills" ? "payment" : "receipt"}: ${esc(d.number)}</h2>
    <div class="field"><label>Date</label><input type="date" name="date" value="${today()}" required></div>
    <div class="field"><label>Amount (${esc(d.currency)})</label><input type="number" step="0.01" min="0.01" name="amount" value="${esc(d.amount_due)}" required></div>
    ${foreign ? `<div class="field"><label>Exchange rate on payment date (1 ${esc(d.currency)} = ? ${esc(S.org.base_currency)})</label><input type="number" step="any" name="exchange_rate" value="${esc(d.exchange_rate)}" required></div>` : ""}
    <div class="field"><label>${path === "bills" ? "Paid from" : "Deposit to"}</label><select name="bank_account_id">${banks.map((b) => opt(b.id, `${b.code} ${b.name}`, S.accounts.find((a) => a.system_key === "bank")?.id)).join("")}</select></div>
    <div class="field"><label>Method</label><select name="method">${["Bank transfer", "UPI", "ACH", "Wire", "Check", "Cash", "Card"].map((m) => opt(m, m)).join("")}</select></div>
    <div class="field"><label>Reference</label><input name="reference"></div>
    <div class="toolbar"><button class="primary">Save</button><button type="button" id="cancel">Cancel</button></div></form>`;
  document.body.appendChild(dlg); dlg.showModal();
  dlg.querySelector("#cancel").onclick = () => dlg.remove();
  dlg.querySelector("#pf").onsubmit = run(async (e) => {
    e.preventDefault();
    const f = formData(e.target);
    f.bank_account_id = Number(f.bank_account_id);
    await api(`/${path}/${d.id}/payments`, { method: "POST", body: f });
    dlg.remove(); toast("Payment recorded"); viewDoc(path, d.id);
  });
}

// ---------- contacts ----------
async function viewContacts() {
  const rows = await api("/contacts");
  shell("contacts", `<div class="toolbar"><h1 class="grow" style="margin:0">Customers & Vendors</h1>${canWrite() ? `<button class="primary" onclick="go('#/contacts/new')">New contact</button>` : ""}</div>
    ${rows.length ? `<div class="table-wrap"><table><thead><tr><th>Name</th><th>Type</th><th>Location</th><th>Tax ID</th><th>Currency</th><th>Email</th></tr></thead><tbody>
    ${rows.map((c) => `<tr class="click" onclick="go('#/contacts/${c.id}')"><td>${esc(c.name)}</td><td><span class="badge">${esc(c.kind)}</span></td><td>${esc(stateName(c.country, c.state_code))}${c.state_code ? ", " : ""}${esc(c.country)}</td><td>${esc(c.tax_id || "")}</td><td>${esc(c.currency)}</td><td>${esc(c.email || "")}</td></tr>`).join("")}
    </tbody></table></div>` : `<div class="panel empty">No contacts yet.</div>`}`);
}

async function viewContactForm(id) {
  const c = id ? await api(`/contacts/${id}`) : { kind: "customer", country: S.org.country, state_code: S.org.state_code };
  const countries = { US: "United States", IN: "India", GB: "United Kingdom", AE: "United Arab Emirates", SG: "Singapore", CA: "Canada", AU: "Australia", DE: "Germany", FR: "France", JP: "Japan", CN: "China", OT: "Other" };
  shell("contacts", `<h1>${id ? esc(c.name) : "New contact"}</h1>
    <form id="f" class="panel"><div class="grid">
      <div><label>Type</label><select name="kind">${["customer", "vendor", "both"].map((k) => opt(k, k, c.kind)).join("")}</select></div>
      <div><label>Name</label><input name="name" value="${esc(c.name || "")}" required></div>
      <div><label>Email</label><input name="email" type="email" value="${esc(c.email || "")}"></div>
      <div><label>Phone</label><input name="phone" value="${esc(c.phone || "")}"></div>
      <div><label>Country</label><select name="country" id="country">${Object.entries(countries).map(([k, v]) => opt(k, v, c.country)).join("")}</select></div>
      <div id="stateBox"><label>State</label><select name="state_code" id="state"></select></div>
      <div><label id="taxLbl">Tax ID</label><input name="tax_id" value="${esc(c.tax_id || "")}"></div>
      <div><label>Currency</label><select name="currency">${S.meta.currencies.map((k) => opt(k, k, c.currency || "")).join("")}<option value="" ${c.currency ? "" : "selected"}>Auto</option></select></div>
      <div style="grid-column:1/-1"><label>Address</label><textarea name="address">${esc(c.address || "")}</textarea></div>
    </div><div class="toolbar" style="margin-top:1rem">${canWrite() ? `<button class="primary">Save</button>` : ""}<a href="#/contacts">Back</a></div></form>`);
  const country = document.getElementById("country");
  const fill = () => {
    const st = statesFor(country.value);
    document.getElementById("stateBox").style.display = Object.keys(st).length ? "" : "none";
    document.getElementById("state").innerHTML = `<option value="">-</option>` + Object.entries(st).filter(([k]) => k !== "96").map(([k, v]) => opt(k, country.value === "IN" ? `${k} - ${v}` : v, c.state_code)).join("");
    document.getElementById("taxLbl").textContent = country.value === "IN" ? "GSTIN" : country.value === "US" ? "EIN / Tax ID" : "Tax ID";
  };
  country.onchange = fill; fill();
  document.getElementById("f").onsubmit = run(async (e) => {
    e.preventDefault();
    const f = formData(e.target);
    if (!statesFor(f.country) || !Object.keys(statesFor(f.country)).length) f.state_code = null;
    const saved = await api(id ? `/contacts/${id}` : "/contacts", { method: id ? "PUT" : "POST", body: f });
    toast("Contact saved"); go(`#/contacts/${saved.id}`);
  });
}

// ---------- chart of accounts ----------
async function viewAccounts() {
  await refreshAccounts();
  const groups = ["asset", "liability", "equity", "income", "expense"];
  shell("accounts", `<div class="toolbar"><h1 class="grow" style="margin:0">Chart of Accounts</h1></div>
    ${canWrite() ? `<form id="f" class="panel grid"><div><label>Code</label><input name="code" required></div><div><label>Name</label><input name="name" required></div>
      <div><label>Type</label><select name="type">${groups.map((g) => opt(g, g)).join("")}</select></div>
      <div><label>Subtype</label><select name="subtype"><option value="">-</option>${opt("bank", "Bank / cash")}${opt("cogs", "Cost of sales")}${opt("fixed", "Fixed asset")}${opt("other", "Other")}</select></div>
      <div style="align-self:end"><button class="primary">Add account</button></div></form>` : ""}
    <div class="table-wrap"><table><thead><tr><th>Code</th><th>Name</th><th>Type</th><th class="num">Balance</th><th></th></tr></thead><tbody>
    ${groups.map((g) => `<tr class="sub"><td colspan="5" style="text-transform:capitalize">${g}</td></tr>` +
      S.accounts.filter((a) => a.type === g).map((a) => `<tr class="click" onclick="go('#/reports/ledger?account=${a.id}')"><td>${esc(a.code)}</td><td>${esc(a.name)} ${a.system_key ? `<span class="muted" title="Used automatically by the system">●</span>` : ""} ${a.is_active ? "" : `<span class="badge void">inactive</span>`}</td><td>${esc(a.subtype || "")}</td><td class="num">${amt(a.balance)}</td>
        <td class="right">${canWrite() && !a.system_key ? `<button class="link" data-toggle="${a.id}" data-active="${a.is_active}" onclick="event.stopPropagation()">${a.is_active ? "Deactivate" : "Activate"}</button>` : ""}</td></tr>`).join("")).join("")}
    </tbody></table></div>`);
  const f = document.getElementById("f");
  if (f) f.onsubmit = run(async (e) => { e.preventDefault(); await api("/accounts", { method: "POST", body: formData(e.target) }); toast("Account added"); viewAccounts(); });
  $app.querySelectorAll("[data-toggle]").forEach((b) => (b.onclick = run(async (e) => {
    e.stopPropagation();
    await api(`/accounts/${b.dataset.toggle}`, { method: "PATCH", body: { is_active: b.dataset.active !== "true" } }); viewAccounts();
  })));
}

// ---------- journals ----------
async function viewJournals() {
  const rows = await api("/journals?limit=200");
  shell("journals", `<div class="toolbar"><h1 class="grow" style="margin:0">Journal Entries</h1>${canWrite() ? `<button class="primary" onclick="go('#/journals/new')">New journal entry</button>` : ""}</div>
    ${rows.length ? `<div class="table-wrap"><table><thead><tr><th>Number</th><th>Date</th><th>Memo</th><th>Source</th><th class="num">Amount</th></tr></thead><tbody>
    ${rows.map((j) => `<tr class="click" onclick="go('#/journals/${j.id}')"><td>${esc(j.number)}</td><td>${esc(j.date)}</td><td>${esc(j.memo || "")} ${j.reversed_by_id ? `<span class="badge void">reversed</span>` : ""}</td><td><span class="badge">${esc(j.source_type)}</span></td><td class="num">${money(j.lines.reduce((s, l) => s + num(l.debit), 0))}</td></tr>`).join("")}
    </tbody></table></div>` : `<div class="panel empty">No entries yet. Approving invoices, bills and payments creates entries automatically.</div>`}`);
}

async function viewJournal(id) {
  const j = await api(`/journals/${id}`);
  const dr = j.lines.reduce((s, l) => s + num(l.debit), 0), cr = j.lines.reduce((s, l) => s + num(l.credit), 0);
  shell("journals", `<div class="toolbar"><a href="#/journals">← Journal</a><span class="grow"></span>
      ${canWrite() && j.source_type === "manual" && !j.reversed_by_id && !j.reverses_id ? `<button class="danger" id="rev">Reverse</button>` : ""}</div>
    <div class="panel"><h1>${esc(j.number)}</h1><p>${esc(j.date)} · ${esc(j.memo || "")} · <span class="badge">${esc(j.source_type)}</span>
      ${j.currency !== S.org.base_currency ? ` · ${esc(j.currency)} @ ${esc(j.exchange_rate)}` : ""}
      ${j.reverses_id ? ` · reverses <a href="#/journals/${j.reverses_id}">entry</a>` : ""}${j.reversed_by_id ? ` · reversed by <a href="#/journals/${j.reversed_by_id}">entry</a>` : ""}</p>
    <table><thead><tr><th>Account</th><th>Description</th><th class="num">Debit</th><th class="num">Credit</th></tr></thead><tbody>
      ${j.lines.map((l) => `<tr><td>${esc(l.account_code)} ${esc(l.account_name)}</td><td>${esc(l.description || "")}</td><td class="num">${num(l.debit) ? money(l.debit) : ""}</td><td class="num">${num(l.credit) ? money(l.credit) : ""}</td></tr>`).join("")}
      <tr class="total"><td colspan="2">Total</td><td class="num">${money(dr)}</td><td class="num">${money(cr)}</td></tr></tbody></table></div>`);
  const rev = document.getElementById("rev");
  if (rev) rev.onclick = run(async () => { const r = await api(`/journals/${id}/reverse`, { method: "POST" }); toast(`Reversed by ${r.number}`); go(`#/journals/${r.id}`); });
}

async function viewJournalForm() {
  const accts = S.accounts.filter((a) => a.is_active);
  const row = () => `<tr><td><select name="account_id">${accts.map((a) => opt(a.id, `${a.code} ${a.name}`)).join("")}</select></td><td><input name="description"></td>
    <td style="width:140px"><input name="debit" type="number" step="0.01" min="0"></td><td style="width:140px"><input name="credit" type="number" step="0.01" min="0"></td></tr>`;
  shell("journals", `<h1>New journal entry</h1><form id="f">
    <div class="panel grid"><div><label>Date</label><input type="date" name="date" value="${today()}" required></div><div style="grid-column:span 2"><label>Memo</label><input name="memo"></div></div>
    <div class="panel"><table class="lines"><thead><tr><th>Account</th><th>Description</th><th>Debit</th><th>Credit</th></tr></thead><tbody id="lines">${row()}${row()}</tbody>
      <tfoot><tr class="total"><td colspan="2">Total <span id="diff" class="neg"></span></td><td class="num" id="tdr"></td><td class="num" id="tcr"></td></tr></tfoot></table>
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
const REPORTS = [["pl", "Profit & Loss"], ["bs", "Balance Sheet"], ["tb", "Trial Balance"], ["ar", "Receivables Aging"], ["ap", "Payables Aging"], ["tax", "Tax Summary"], ["ledger", "General Ledger"]];
function rowsTable(rows, total, totalLabel) {
  return `${rows.map((r) => `<tr${r.account_id ? ` class="click" onclick="go('#/reports/ledger?account=${r.account_id}')"` : ""}><td>${esc(r.code)} ${esc(r.name)}</td><td class="num">${amt(r.amount)}</td></tr>`).join("")}
    <tr class="sub"><td>${totalLabel}</td><td class="num">${amt(total)}</td></tr>`;
}
async function viewReports(tab, params) {
  tab = tab || "pl";
  const end = params.get("end") || params.get("as_of") || today();
  const start = params.get("start") || "";
  const qs = (o) => new URLSearchParams(Object.entries(o).filter(([, v]) => v)).toString();
  let body = "", filters = "";
  const range = (from = start) => `<div><label>From</label><input type="date" name="start" value="${esc(from)}"></div><div><label>To</label><input type="date" name="end" value="${esc(end)}"></div>`;
  const asOf = `<div><label>As of</label><input type="date" name="as_of" value="${esc(end)}"></div>`;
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
  } else if (tab === "tb") {
    const r = await api(`/reports/trial-balance?${qs({ as_of: end })}`);
    filters = asOf;
    body = `<table><thead><tr><th>Account</th><th class="num">Debit</th><th class="num">Credit</th></tr></thead><tbody>
      ${r.rows.map((x) => `<tr class="click" onclick="go('#/reports/ledger?account=${x.account_id}')"><td>${esc(x.code)} ${esc(x.name)}</td><td class="num">${num(x.debit) ? money(x.debit) : ""}</td><td class="num">${num(x.credit) ? money(x.credit) : ""}</td></tr>`).join("")}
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
      ${IN ? reg(r.sales_register, "Sales register (for GSTR-1)") + reg(r.purchase_register, "Purchase register (for ITC reconciliation)") : `<p class="muted">US sales tax rules vary by state and city. Check filing frequency and rates with your state's Department of Revenue.</p>`}`;
  } else if (tab === "ledger") {
    const acctId = params.get("account") || S.accounts.find((a) => a.system_key === "bank")?.id;
    const r = await api(`/reports/general-ledger/${acctId}?${qs({ start, end })}`);
    filters = `<div><label>Account</label><select name="account">${S.accounts.map((a) => opt(a.id, `${a.code} ${a.name}`, acctId)).join("")}</select></div>` + range();
    body = `<p class="muted">${esc(r.account.code)} ${esc(r.account.name)} · ${esc(r.start)} to ${esc(r.end)}</p><table><thead><tr><th>Date</th><th>Entry</th><th>Description</th><th class="num">Debit</th><th class="num">Credit</th><th class="num">Balance</th></tr></thead><tbody>
      <tr class="sub"><td colspan="5">Opening balance</td><td class="num">${amt(r.opening_balance)}</td></tr>
      ${r.rows.map((x) => `<tr class="click" onclick="go('#/journals/${x.entry_id}')"><td>${esc(x.date)}</td><td>${esc(x.number)}</td><td>${esc(x.memo || "")}</td><td class="num">${num(x.debit) ? money(x.debit) : ""}</td><td class="num">${num(x.credit) ? money(x.credit) : ""}</td><td class="num">${amt(x.balance)}</td></tr>`).join("")}
      <tr class="total"><td colspan="5">Closing balance</td><td class="num">${amt(r.closing_balance)}</td></tr></tbody></table>`;
  }
  shell("reports", `<h1>Reports</h1><div class="tabs">${REPORTS.map(([k, l]) => `<a href="#/reports/${k}" class="${k === tab ? "active" : ""}">${l}</a>`).join("")}</div>
    <form id="rf" class="toolbar no-print" style="align-items:end">${filters}<button>Run</button><button type="button" onclick="window.print()">Print / PDF</button></form>
    <div class="panel">${body}</div>`);
  document.getElementById("rf").onsubmit = (e) => { e.preventDefault(); go(`#/reports/${tab}?${qs(formData(e.target))}`); };
}

// ---------- settings ----------
async function viewSettings() {
  const o = S.org, IN = o.country === "IN";
  const isAdmin = ["owner", "admin"].includes(o.role);
  const members = await api("/members");
  S.taxRates = await api("/tax-rates");
  shell("settings", `<h1>Settings</h1>
    <form id="of" class="panel"><h2 style="margin-top:0">Business details</h2><div class="grid">
      <div><label>Name</label><input name="name" value="${esc(o.name)}"></div>
      <div><label>${IN ? "GSTIN" : "EIN"}</label><input name="tax_id" value="${esc(o.tax_id || "")}"></div>
      <div><label>State</label><input disabled value="${esc(stateName(o.country, o.state_code))}"></div>
      <div><label>Base currency</label><input disabled value="${esc(o.base_currency)}"></div>
      <div style="grid-column:1/-1"><label>Address</label><textarea name="address">${esc(o.address || "")}</textarea></div>
      <div><label>Lock books up to (closing date)</label><input type="date" name="lock_date" value="${esc(o.lock_date || "")}"></div>
    </div><p class="muted">After you lock a date, nobody can post, edit or void transactions on or before it. Use this after filing returns or closing a month.</p>
    ${isAdmin ? `<button class="primary">Save</button>` : ""}</form>
    <div class="panel"><h2 style="margin-top:0">${IN ? "GST rates" : "Sales tax rates"}</h2>
      <table><thead><tr><th>Name</th><th class="num">Rate %</th><th></th></tr></thead><tbody>
      ${S.taxRates.map((t) => `<tr><td><input data-tn="${t.id}" value="${esc(t.name)}" ${canWrite() ? "" : "disabled"}></td><td style="width:120px"><input data-tr="${t.id}" type="number" step="any" value="${esc(t.rate)}" ${canWrite() ? "" : "disabled"}></td><td style="width:80px">${canWrite() ? `<button class="link" data-save="${t.id}">Save</button>` : ""}</td></tr>`).join("")}
      </tbody></table>
      ${canWrite() ? `<form id="tf" class="toolbar" style="margin-top:.75rem"><input name="name" placeholder="${IN ? "e.g. GST 3%" : "e.g. Austin, TX 8.25%"}" required style="max-width:260px"><input name="rate" type="number" step="any" min="0" max="100" placeholder="Rate %" required style="max-width:120px"><button>Add rate</button></form>` : ""}
      ${IN ? `<p class="muted">Intra-state sales split into CGST + SGST automatically. Inter-state sales and exports use IGST.</p>` : `<p class="muted">US sales tax on invoices goes to Sales Tax Payable. Tax paid on bills is added to the expense.</p>`}
    </div>
    <div class="panel"><h2 style="margin-top:0">Team</h2><table><thead><tr><th>Name</th><th>Email</th><th>Role</th></tr></thead><tbody>
      ${members.map((m) => `<tr><td>${esc(m.name)}</td><td>${esc(m.email)}</td><td><span class="badge">${esc(m.role)}</span></td></tr>`).join("")}</tbody></table>
      ${isAdmin ? `<form id="mf" class="toolbar" style="margin-top:.75rem"><input name="email" type="email" placeholder="colleague@company.com" required style="max-width:280px"><select name="role" style="max-width:160px">${opt("accountant", "Accountant")}${opt("viewer", "Viewer (read-only)")}${opt("admin", "Admin")}</select><button>Add member</button></form><p class="muted">The person must create an account first.</p>` : ""}
    </div>
    ${isAdmin ? `<div class="panel"><h2 style="margin-top:0">Audit log</h2><div id="audit" class="muted">Loading…</div></div>` : ""}`);
  document.getElementById("of").onsubmit = run(async (e) => {
    e.preventDefault();
    const f = formData(e.target);
    await api("", { method: "PATCH", body: { ...f, clear_lock_date: !f.lock_date } });
    S.org = null; await loadOrg(); toast("Saved"); await viewSettings();
  });
  const tf = document.getElementById("tf");
  if (tf) tf.onsubmit = run(async (e) => { e.preventDefault(); await api("/tax-rates", { method: "POST", body: formData(e.target) }); toast("Tax rate added"); viewSettings(); });
  $app.querySelectorAll("[data-save]").forEach((b) => (b.onclick = run(async () => {
    const id = b.dataset.save;
    await api(`/tax-rates/${id}`, { method: "PATCH", body: { name: $app.querySelector(`[data-tn="${id}"]`).value, rate: $app.querySelector(`[data-tr="${id}"]`).value } });
    toast("Tax rate updated"); viewSettings();
  })));
  const mf = document.getElementById("mf");
  if (mf) mf.onsubmit = run(async (e) => { e.preventDefault(); await api("/members", { method: "POST", body: formData(e.target) }); toast("Member added"); viewSettings(); });
  if (isAdmin) {
    const log = await api("/audit-log?limit=50");
    document.getElementById("audit").innerHTML = `<table><thead><tr><th>When</th><th>User</th><th>Action</th><th>Record</th></tr></thead><tbody>
      ${log.map((a) => `<tr><td>${esc(new Date(a.at).toLocaleString())}</td><td>${esc(a.user || "")}</td><td>${esc(a.action)}</td><td>${esc(a.entity)} #${esc(a.entity_id ?? "")} ${a.detail?.number ? esc(a.detail.number) : ""}</td></tr>`).join("")}</tbody></table>`;
  }
}

// ---------- router ----------
async function render() {
  const [path, query] = (location.hash.slice(1) || "/").split("?");
  const params = new URLSearchParams(query || "");
  const parts = path.split("/").filter(Boolean);
  try {
    if (!S.meta) S.meta = await api("/meta", { org: false });
    if (!S.token) return viewLogin(parts[0] === "register" ? "register" : "login");
    if (parts[0] === "orgs" || !S.orgId) return await viewOrgs();
    await loadOrg();
    const [section, id, sub] = parts;
    switch (section) {
      case "invoices": case "bills":
        if (id === "new") return await viewDocForm(section);
        if (id && sub === "edit") return await viewDocForm(section, id);
        if (id) return await viewDoc(section, id);
        return await viewDocList(section, params.get("status"));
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
    toast(e.message, true);
    if (/not found/i.test(e.message) && S.orgId && !S.org) { S.orgId = null; localStorage.removeItem("orgId"); go("#/orgs"); }
  }
}
window.addEventListener("hashchange", render);
render();
