// The clerk's screen. All text goes in with textContent, so a message can never become part of the page.
const $ = (id) => document.getElementById(id);
const POLL_MS = 3000;
const COLOURS = { green: "✓ ברור", yellow: "! לבדוק", red: "✕ להשלים" };
const state = { done: false, selected: null, shown: "", clerk: null, products: [], customers: [], open: null, editing: null, remember: null, busy: false };

function make(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (key in node && key !== "list") node[key] = value;
    else node.setAttribute(key, value);
  }
  node.append(...children.filter((child) => child !== null && child !== undefined));
  return node;
}

class Refused extends Error {
  constructor(status, text) {
    super(text);
    this.status = status;
  }
}

async function api(path, body) {
  let response;
  try {
    response = await fetch(path, body === undefined ? {} : {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
    });
  } catch {
    $("offline").hidden = false;
    throw new Refused(0, "אין קשר עם השרת");
  }
  $("offline").hidden = true;
  const answer = await response.json().catch(() => ({}));
  if (!response.ok) {
    if (response.status === 401 && path !== "/api/login") showLogin();
    throw new Refused(response.status, answer.error || "משהו השתבש, נסו שוב");
  }
  return answer;
}

const number = (value) => new Intl.NumberFormat("he-IL", { maximumFractionDigits: 2 }).format(value);
const PLURAL = { "ארגז": "ארגזים", "יחידה": "יחידות", "שק": "שקים", "דלי": "דליים", "פח": "פחים" };
const amount = (value, unit) => `${number(value)} ${value === 1 ? unit : PLURAL[unit] ?? unit}`;
const time = (iso) => new Date(iso).toLocaleTimeString("he-IL", { hour: "2-digit", minute: "2-digit", timeZone: "Asia/Jerusalem" });
const day = (iso) => new Date(iso).toLocaleDateString("he-IL", { timeZone: "Asia/Jerusalem" });
const fullName = (c) => (c.branch ? `${c.name}, ${c.branch}` : c.name);
const phone = (value) => make("bdi", { dir: "ltr", textContent: value });
const tag = (colour, text) => make("span", { className: `tag ${colour}`, textContent: text });

// ---- queue

function statusTag(m) {
  if (m.status === "manual") return tag("red", "✕ לטיפול ידני");
  if (m.status === "approved") return tag("green", "✓ אושרה");
  if (m.status !== "ready") return tag("grey", `… ${m.status_text}`);
  if (m.red || !m.customer) return tag("red", `✕ להשלים${m.red ? ` ${m.red}` : ""}`);
  if (m.yellow) return tag("yellow", `! לבדוק ${m.yellow}`);
  return tag("green", "✓ מוכנה לאישור");
}

function queueItem(m) {
  const who = m.customer ? make("span", { textContent: fullName({ name: m.customer, branch: m.branch }) })
    : make("span", {}, "לקוח לא מזוהה ", phone(m.phone));
  const button = make("button", { type: "button", onclick: () => select(m.id) },
    make("span", { className: "top" }, who, make("span", { className: "muted", textContent: time(m.received_at) })),
    make("span", { className: "words", dir: "auto", textContent: m.text || "הקלטה" }),
    make("span", { className: "top" }, statusTag(m), m.sample ? make("span", { className: "muted", textContent: m.sample }) : null));
  if (m.id === state.selected) button.setAttribute("aria-current", "true");
  button.dataset.id = m.id;
  return make("li", {}, button);
}

async function refresh() {
  const { messages, demo_date } = await api(`/api/messages?done=${state.done}`);
  const list = $("queue");
  const signature = JSON.stringify([messages, state.selected]);
  if (signature !== list.dataset.signature) { // redraw only on a change, so focus and scroll stay
    const focused = document.activeElement?.closest?.("#queue button")?.dataset.id;
    list.replaceChildren(...messages.map(queueItem));
    if (!messages.length) list.append(make("li", { className: "empty-list", textContent: state.done ? "עוד לא אושרו הזמנות." : "אין הודעות לטיפול." }));
    if (focused) list.querySelector(`[data-id="${focused}"]`)?.focus();
    list.dataset.signature = signature;
  }
  if (!state.done) $("open-count").textContent = `(${messages.length})`;
  $("demo-date").textContent = `תאריך ההדגמה: ${day(demo_date)}`;
  $("new-date").textContent = day(demo_date);
  const current = messages.find((m) => m.id === state.selected);
  if (current && !state.busy && `${current.id}/${current.status}/${current.version}` !== state.shown) await open(current.id);
}

async function select(id) {
  state.selected = id;
  await open(id);
  if (matchMedia("(max-width: 1000px)").matches) $("message").scrollIntoView({ behavior: "smooth" });
  await refresh();
}

// ---- one message

async function open(id) {
  const m = await api(`/api/messages/${id}`);
  if (state.selected !== id) return; // another message was chosen meanwhile
  if (state.open?.id !== m.id || state.open?.version !== m.version) state.editing = null;
  if (state.open?.id !== m.id) state.remember = null;
  state.shown = `${m.id}/${m.status}/${m.version}`;
  state.open = m;
  draw();
}

function draw() {
  const m = state.open;
  $("message").replaceChildren(...messagePane(m));
  $("draft").replaceChildren(...draftPane(m));
}

function messagePane(m) {
  const customer = m.draft?.customer;
  return [
    make("h2", { textContent: customer ? fullName(customer) : "לקוח לא מזוהה" }),
    make("p", { className: "muted" }, phone(m.phone), ` · ${day(m.received_at)} ${time(m.received_at)}`),
    customer ? make("p", { className: "muted", textContent: `סוכן שטח: ${customer.agent}` }) : null,
    make("div", { className: "bubble", dir: "auto", textContent: m.text || "הקלטה" }),
  ].filter(Boolean);
}

function draftPane(m) {
  if (["queued", "transcribing", "processing"].includes(m.status))
    return [make("p", { className: "empty", textContent: "הטיוטה בהכנה. היא תופיע כאן לבד בעוד כמה שניות." })];
  const parts = [];
  if (m.status === "manual") parts.push(make("p", { className: "warning", textContent: m.reason_text || "להקלדה ידנית" }));
  if (["ready", "manual"].includes(m.status) && m.can_choose_customer) parts.push(customerChoice(m));
  if (!m.draft) {
    parts.push(make("p", { className: "muted", textContent: "אין טיוטה להודעה הזו. ההודעה המקורית מוצגת במלואה." }));
    return parts;
  }
  if (m.draft.export) parts.push(approved(m.draft.export));
  if (m.draft.status === "stale") parts.push(make("p", { className: "warning", textContent: "הטיוטה הזו חושבה ללקוח הקודם, ואי אפשר לאשר אותה." }));
  parts.push(make("h2", { textContent: "טיוטת הזמנה" }), summary(m.draft));
  const editable = m.status === "ready" && m.draft.status === "open";
  parts.push(...m.draft.notes.map((n) => note(n, editable)));
  parts.push(make("ul", { className: "lines" }, ...m.draft.lines.map((l) => line(l, editable))));
  if (editable) parts.push(addLine(), approval(m.draft));
  return parts;
}

// Every change goes to the server first. What is drawn afterwards is what the server saved.
async function change(path, body = {}) {
  if (state.busy) return;
  state.busy = true;
  const id = state.open.id;
  let failed = null;
  try {
    const { ask_to_remember } = await api(path, { version: state.open.draft?.version ?? null, ...body });
    state.editing = null;
    state.remember = ask_to_remember ? Number(path.split("/").pop()) : null;
  } catch (error) {
    failed = error;
  }
  state.busy = false;
  try {
    if (!failed || failed.status === 409) {
      await open(id);
      await refresh();
    }
  } catch { /* the next refresh tries again */ }
  if (failed && state.selected === id) showProblem(failed.message);
}

function showProblem(text) {
  $("draft").querySelector(".problem")?.remove();
  $("draft").prepend(make("p", { className: "warning problem", role: "alert", textContent: text }));
  $("draft").scrollTop = 0;
}

const linePath = (l) => `/api/drafts/${state.open.draft.id}/lines/${l.id}`;
const button = (text, onclick, className = "") => make("button", { type: "button", className, onclick, textContent: text });

function customerChoice(m) {
  const known = m.draft?.customer;
  const shared = m.same_phone.length > 1;
  const choices = shared ? m.same_phone : [];
  const pick = make("select", { "aria-label": "לקוח" }, make("option", { value: "", textContent: "בחירת לקוח..." }),
    ...state.customers.map((c) => make("option", { value: c.id, textContent: `${fullName(c)} (${c.priority_code})` })));
  const choose = (id) => {
    if (m.draft?.lines.length && known && !confirm("הטיוטה תחושב מחדש, ותיקונים שכבר נעשו בה יימחקו. להמשיך?")) return;
    change(`/api/messages/${m.id}/customer`, { customer_id: Number(id) });
  };
  pick.addEventListener("change", () => { if (pick.value) choose(pick.value); });
  if (known || m.customer) return make("details", { className: "change-customer" }, make("summary", { textContent: "הלקוח לא נכון?" }), pick);
  return make("div", { className: "warning" },
    make("p", { textContent: shared ? "הטלפון שייך לכמה סניפים, צריך לבחור לקוח:" : "מספר לא מוכר, צריך לבחור לקוח:" }),
    choices.length ? make("div", { className: "buttons" }, ...choices.map((c) => button(fullName(c), () => choose(c.id)))) : pick);
}

function summary(draft) {
  const count = (colour) => draft.lines.filter((l) => l.colour === colour && !l.confirmed).length;
  return make("p", {}, ...["red", "yellow", "green"].filter(count).flatMap((c) => [tag(c, `${COLOURS[c]}: ${count(c)}`), " "]));
}

function note(n, editable) {
  const waiting = n.must_confirm && !n.confirmed;
  return make("div", { className: waiting ? "note confirm" : "note" },
    make("span", {}, make("strong", { textContent: waiting ? "לבדוק: " : n.must_confirm ? "✓ נבדק: " : "הערה: " }), make("bdi", { textContent: n.text })),
    waiting && editable ? button("בדקתי", () => change(`/api/drafts/${state.open.draft.id}/notes/${n.id}/confirm`)) : null);
}

function line(l, editable) {
  const product = l.product;
  const quantity = l.quantity === null ? "כמות חסרה" : product ? amount(l.quantity, product.unit)
    : (l.said_unit ? amount(l.quantity, l.said_unit) : number(l.quantity));
  const editing = editable && state.editing === l.id;
  const others = l.colour === "green" || l.confirmed ? [] : l.candidates.filter((c) => c.sku !== l.sku);
  return make("li", { className: `line ${l.confirmed ? "green" : l.colour}` },
    make("div", { className: "main" },
      l.confirmed ? tag("green", "✓ נבדק") : tag(l.colour, COLOURS[l.colour]),
      make("span", { className: "name", textContent: product ? product.name : "עוד לא נבחר מוצר" }),
      make("span", { className: "quantity", textContent: quantity }),
      product ? make("span", { className: "muted", textContent: `מק"ט ${product.sku}` }) : null,
      editable && !editing ? make("span", { className: "actions" },
        l.colour === "yellow" && !l.confirmed ? button("בדקתי, זה נכון", () => change(`${linePath(l)}/confirm`), "confirm") : null,
        button("תיקון", () => { state.editing = l.id; draw(); $("draft").querySelector(".edit input")?.focus(); }),
        button("הסרה", () => change(`${linePath(l)}/remove`), "quiet")) : null),
    l.origin === "message" ? make("div", { className: "muted" }, "הלקוח כתב: ", make("bdi", { textContent: `"${l.words}"` })) : null,
    l.reason ? make("div", { className: l.colour === "green" || l.confirmed ? "muted" : "why", textContent: l.reason }) : null,
    others.length && !editing ? make("div", { className: "choices" }, make("span", { className: "muted", textContent: product ? "אולי:" : "לבחור:" }),
      ...others.map((c) => editable ? button(c.name, () => change(linePath(l), { sku: c.sku })) : make("span", { className: "choice", textContent: c.name }))) : null,
    editing ? lineForm(l) : null,
    editable && state.remember === l.id && product ? remember(l) : null);
}

function remember(l) {
  return make("div", { className: "remember" },
    make("span", {}, "לזכור את הכינוי ללקוח הזה? ", make("bdi", { textContent: `"${l.words}"` }), ` = ${l.product.name}`),
    button("לזכור", () => change(`${linePath(l)}/remember`)), button("לא", () => { state.remember = null; draw(); }, "quiet"));
}

const label = (p) => `${p.name} (${p.sku})`;

// A product field with suggestions while typing. Returns the chosen product, or null.
function productField(value) {
  const input = make("input", { type: "text", list: "products", value, placeholder: "מתחילים להקליד שם", autocomplete: "off", "aria-label": "מוצר" });
  return [input, () => {
    const typed = input.value.trim();
    return state.products.find((p) => label(p) === typed || p.sku === typed || p.name === typed) ?? null;
  }];
}

function lineFields(product, quantity, submitText, submit, cancel) {
  const [productInput, chosen] = productField(product ? label(product) : "");
  const quantityInput = make("input", { type: "number", min: 0, step: "any", value: quantity ?? "", "aria-label": "כמות", className: "small" });
  const unit = make("span", { textContent: product?.unit ?? "" });
  const problem = make("p", { className: "error", role: "alert" });
  productInput.addEventListener("input", () => { unit.textContent = chosen()?.unit ?? ""; });
  return make("form", { className: "edit", noValidate: true, onsubmit: (event) => {
    event.preventDefault();
    if (!chosen()) problem.textContent = "צריך לבחור מוצר מהרשימה שנפתחת";
    else if (!(Number(quantityInput.value) > 0)) problem.textContent = "צריך למלא כמות גדולה מ-0";
    else submit(chosen(), Number(quantityInput.value));
  } }, productInput, make("span", { className: "amount" }, quantityInput, unit),
    make("button", { type: "submit", className: "primary", textContent: submitText }), cancel ? button("ביטול", cancel) : null, problem);
}

function lineForm(l) {
  return lineFields(l.product, l.quantity, "שמירה", (p, quantity) => change(linePath(l), { sku: p.sku, quantity }), () => { state.editing = null; draw(); });
}

function approval(draft) {
  const approve = button("אישור והעברה ל-Priority", () => change(`/api/drafts/${draft.id}/approve`), "primary");
  approve.disabled = Boolean(draft.why_not) || state.editing !== null;
  return make("div", { className: "approval" }, approve,
    make("span", { className: "muted", textContent: state.editing !== null ? "קודם שומרים או מבטלים את התיקון" : draft.why_not || "הכול נבדק" }));
}

function approved({ clerk, approved_at, status, file }) {
  return make("div", { className: status === "done" ? "done" : "warning" },
    make("strong", { textContent: status === "done" ? "✓ ההזמנה אושרה ויצאה" : "אושרה, עוד לא יצאה. המערכת מנסה שוב לבד" }),
    make("span", {}, ` · ${clerk}, ${day(approved_at)} ${time(approved_at)}`, file ? " · " : "", file ? make("bdi", { dir: "ltr", textContent: file }) : ""));
}

function addLine() {
  if (state.editing !== "new") return make("div", {}, button("+ הוספת מוצר", () => { state.editing = "new"; draw(); $("draft").querySelector(".edit input")?.focus(); }));
  return make("div", { className: "line" }, lineFields(null, null, "הוספה",
    (p, quantity) => change(`/api/drafts/${state.open.draft.id}/lines`, { sku: p.sku, quantity }), () => { state.editing = null; draw(); }));
}

// ---- login, new message

async function showLogin() {
  state.clerk = null;
  $("app").hidden = true;
  $("login").hidden = false;
  const { clerk, names, mode } = await api("/api/login");
  if (clerk) return showApp(clerk, mode);
  $("login-name").replaceChildren(...names.map((name) => make("option", { textContent: name })));
  $("login-hint").hidden = mode === "live";
  $("login-password").focus();
}

function showApp(clerk, mode) {
  state.clerk = clerk;
  $("login").hidden = true;
  $("app").hidden = false;
  $("clerk").textContent = clerk;
  $("mode").hidden = mode === "live";
  $("mode").textContent = mode === "off" ? "המודל כבוי" : "מצב הדגמה";
  $("message").replaceChildren(make("p", { className: "empty", textContent: "בוחרים הודעה מהתור." }));
  $("draft").replaceChildren();
  loadChoices().catch(() => {});
  refresh().catch(() => {});
}

async function loadChoices() {
  const { products, customers } = await api("/api/choices");
  Object.assign(state, { products, customers });
  $("products").replaceChildren(...products.map((p) => make("option", { value: label(p) })));
}

$("login-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  $("login-error").textContent = "";
  try {
    const { clerk } = await api("/api/login", { name: $("login-name").value, password: $("login-password").value });
    const { mode } = await api("/api/login");
    showApp(clerk, mode);
  } catch (error) {
    $("login-error").textContent = error.message;
  }
  $("login-password").value = "";
});

$("logout").addEventListener("click", async () => {
  await api("/api/logout", {}).catch(() => {});
  location.reload();
});

for (const [id, done] of [["tab-open", false], ["tab-done", true]]) {
  $(id).addEventListener("click", () => {
    state.done = done;
    $("tab-open").setAttribute("aria-pressed", String(!done));
    $("tab-done").setAttribute("aria-pressed", String(done));
    refresh().catch(() => {});
  });
}

$("new-button").addEventListener("click", () => {
  $("new-error").textContent = "";
  $("new-dialog").showModal();
  $("new-text").focus();
});
$("new-cancel").addEventListener("click", () => $("new-dialog").close());
$("new-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = event.submitter;
  button.disabled = true;
  try {
    const { id } = await api("/api/messages", { phone: $("new-phone").value, text: $("new-text").value });
    $("new-text").value = "";
    $("new-dialog").close();
    $("tab-open").click();
    await select(id);
  } catch (error) {
    $("new-error").textContent = error.message;
  }
  button.disabled = false;
});

setInterval(() => { if (state.clerk && !document.hidden) refresh().catch(() => {}); }, POLL_MS);
showLogin().catch(() => {});
