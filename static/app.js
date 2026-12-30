// The clerk's screen. All text goes in with textContent, so a message can never become part of the page.
const $ = (id) => document.getElementById(id);
const POLL_MS = 3000;
const COLOURS = { green: "✓ ברור", yellow: "! לבדוק", red: "✕ להשלים" };
const state = { done: false, selected: null, shown: "", message: "", clerk: null, products: [], customers: [], open: null, edits: {}, remember: {}, changes: 0, busy: false };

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

async function api(path, body, options = {}) {
  let response;
  try {
    response = await fetch(path, body === undefined ? {} : {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body), ...options,
    });
  } catch {
    banner("אין קשר עם השרת. מנסים שוב...");
    throw new Refused(0, "אין קשר עם השרת, הפעולה לא נשמרה");
  }
  banner(response.status >= 500 ? "השרת החזיר שגיאה. מה שמוצג כאן אולי לא מעודכן. מנסים שוב..." : "");
  const answer = await response.json().catch(() => ({}));
  if (!response.ok) {
    if (response.status === 401 && path !== "/api/login") showLogin();
    throw new Refused(response.status, answer.error || "משהו השתבש, נסו שוב");
  }
  return answer;
}

function banner(text) {
  $("offline").textContent = text;
  $("offline").hidden = !text;
}

// A short message over the page, seen wherever she scrolled. Problems stay until the next one or a click.
let toastTimer;
function toast(text, good = false) {
  clearTimeout(toastTimer);
  Object.assign($("toast"), { textContent: text, className: good ? "toast good" : "toast", hidden: !text });
  if (good) toastTimer = setTimeout(() => { $("toast").hidden = true; }, 3000);
}
$("toast").addEventListener("click", () => { $("toast").hidden = true; });

const number = (value) => new Intl.NumberFormat("he-IL", { maximumFractionDigits: 2 }).format(value);
const PLURAL = { "ארגז": "ארגזים", "יחידה": "יחידות", "שק": "שקים", "דלי": "דליים", "פח": "פחים", "יחידה אחרת": "יחידות אחרות" };
const amount = (value, unit) => `${number(value)} ${value === 1 ? unit : PLURAL[unit] ?? unit}`;
const time = (iso) => new Date(iso).toLocaleTimeString("he-IL", { hour: "2-digit", minute: "2-digit", timeZone: "Asia/Jerusalem" });
const day = (iso) => new Date(iso).toLocaleDateString("he-IL", { timeZone: "Asia/Jerusalem" });
const fullName = (c) => (c.branch ? `${c.name}, ${c.branch}` : c.name);
const phone = (value) => make("bdi", { dir: "ltr", textContent: value });
const tag = (colour, text) => make("span", { className: `tag ${colour}`, textContent: text });

// ---- queue

function statusTag(m) {
  if (m.closed_kind) return tag("grey", `✓ ${m.status_text}`);
  if (m.status === "manual") return tag("red", "✕ לטיפול ידני");
  if (m.status === "approved") return tag("green", "✓ אושרה");
  if (m.status !== "ready") return tag("grey", `… ${m.status_text}`);
  if (m.red || !m.customer) return tag("red", `✕ להשלים${m.red ? ` ${m.red}` : ""}`);
  if (m.yellow) return tag("yellow", `! לבדוק ${m.yellow}`);
  if (!m.lines) return tag("red", "✕ אין שורות");
  return tag("green", "✓ מוכנה לאישור");
}

function queueItem(m) {
  const who = m.customer ? make("span", { textContent: fullName({ name: m.customer, branch: m.branch }) })
    : make("span", {}, "לקוח לא מזוהה ", phone(m.phone));
  const button = make("button", { type: "button", onclick: () => select(m.id).catch((error) => toast(error.message)) },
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
    if (!messages.length) list.append(make("li", { className: "empty-list", textContent: state.done ? "עוד לא טופלו הודעות." : "אין הודעות לטיפול." }));
    if (focused) list.querySelector(`[data-id="${focused}"]`)?.focus();
    list.dataset.signature = signature;
  }
  if (!state.done) $("open-count").textContent = `(${messages.length})`;
  state.today = demo_date;
  $("demo-date").textContent = `תאריך ההדגמה: ${day(demo_date)}`;
  $("new-date").textContent = day(demo_date);
  if (!state.products.length) await loadChoices();
  if (state.selected && !state.busy) await open(state.selected); // by its id, also when it is not in this list
}

async function select(id) {
  state.selected = id;
  toast("");
  await open(id);
  if (matchMedia("(max-width: 1000px)").matches) $("message").scrollIntoView({ behavior: "smooth" });
  await refresh();
}

// ---- one message

async function open(id) {
  const changes = state.changes;
  const m = await api(`/api/messages/${id}`);
  if (state.selected !== id || state.changes !== changes) return; // another message or a change came meanwhile
  const shown = JSON.stringify({ ...m, nearby: null }), near = JSON.stringify([id, m.nearby]);
  const nearIsNew = near !== state.near;
  state.near = near;
  if (shown === state.shown) { // nothing new in this message, so focus, scroll and half-made choices stay
    if (nearIsNew) drawNearby(m);
    return;
  }
  state.shown = shown;
  state.open = m;
  if (m.closed_kind && state.closing?.id === id) state.closing = null; // another clerk closed it while the question was open
  for (const line of Object.keys(edits()))  // somebody removed the line meanwhile
    if (line !== "new" && !m.draft?.lines.some((l) => String(l.id) === line)) delete edits()[line];
  draw();
}

function draw() {
  const m = state.open;
  const key = $("draft").contains(document.activeElement) ? document.activeElement.dataset.key ?? "" : null;
  const seen = JSON.stringify([m.id, m.text, m.status, m.draft?.customer]);
  if (seen !== state.message) showMessage(messagePane(m));
  state.message = seen;
  $("draft").replaceChildren(...draftPane(m));
  if (key === null) return; // the focus was somewhere else, leave it there
  const same = [...$("draft").querySelectorAll("[data-key]")].find((node) => node.dataset.key === key);
  (same ?? $("draft")).focus({ preventScroll: true });
}

// What she typed and did not save yet, by message and line. It outlives a refresh, an error and a look at another message.
// The customer is part of the key: another customer means a new draft with new lines.
const place = () => `${state.open.id}/${state.open.draft?.customer?.priority_code}`;
const edits = () => state.edits[place()] ??= {};
const remembering = () => state.remember[place()] ??= new Set(); // lines that wait for "remember this nickname?"
const isEditing = () => Object.keys(edits()).length > 0;
function startEdit(line, product = "", quantity = "") {
  edits()[line] = { product, quantity };
  draw();
  const inputs = [...$("draft").querySelectorAll(`form[data-line="${line}"] input`)];
  (inputs.find((input) => !input.value) ?? inputs[1]).focus();
}
function stopEdit(line) {
  delete edits()[line];
  draw();
}

// A player that is already there stays in its place: moving it would stop the recording in the middle.
function showMessage(nodes) {
  const player = $("message").querySelector("audio"), at = nodes.findIndex((node) => node.tagName === "AUDIO");
  if (!player || at < 0 || player.src !== nodes[at].src) return $("message").replaceChildren(...nodes);
  for (const node of [...$("message").children]) if (node !== player) node.remove();
  player.before(...nodes.slice(0, at));
  player.after(...nodes.slice(at + 1));
}

function messagePane(m) {
  const customer = m.draft ? m.draft.customer : m.customer && { name: m.customer, branch: m.branch };
  return [
    make("h2", { textContent: customer ? fullName(customer) : "לקוח לא מזוהה" }),
    make("p", { className: "muted" }, phone(m.phone), ` · ${day(m.received_at)} ${time(m.received_at)}`),
    customer?.agent ? make("p", { className: "muted", textContent: `סוכן שטח: ${customer.agent}` }) : null,
    m.has_audio ? make("audio", { controls: true, preload: "none", src: `/api/messages/${m.id}/audio`, "aria-label": "ההקלטה של הלקוח" }) : null,
    m.text ? make("div", { className: "bubble", dir: "auto", textContent: m.text }) : null,
    m.kind === "audio" ? make("p", { className: "muted", textContent: m.text ? "תמלול אוטומטי. בספק, כדאי להקשיב." : m.status === "manual" ? "אין תמלול להקלטה הזו." : "התמלול בהכנה. זה יכול לקחת כמה דקות." }) : null,
  ].filter(Boolean);
}

function draftPane(m) {
  if (["queued", "transcribing", "processing"].includes(m.status))
    return [make("p", { className: "empty", textContent: `הטיוטה בהכנה. היא תופיע כאן לבד${m.kind === "audio" ? " אחרי התמלול" : " בעוד כמה שניות"}.` }), nearby(m)];
  const parts = [];
  if (m.closed_kind) parts.push(closed(m));
  else if (m.status === "manual") parts.push(make("p", { className: "warning", textContent: m.reason_text || "להקלדה ידנית" }));
  if (["ready", "manual"].includes(m.status) && m.can_choose_customer) parts.push(customerChoice(m));
  if (m.typed_note) parts.push(make("div", { className: "note confirm" }, make("span", {}, make("strong", { textContent: "לבדוק: " }), make("bdi", { textContent: m.typed_note }))));
  if (!m.draft) {
    parts.push(nearby(m), make("p", { className: "muted", textContent: "אין טיוטה להודעה הזו. ההודעה המקורית מוצגת במלואה." }));
    if (!m.closed_kind) parts.push(closing(m));
    return parts;
  }
  if (m.draft.export) parts.push(approved(m.draft.export));
  if (m.draft.status === "stale") parts.push(make("p", { className: "warning", textContent: "הטיוטה הזו חושבה ללקוח הקודם, ואי אפשר לאשר אותה." }));
  parts.push(make("h2", { textContent: "טיוטת הזמנה" }), summary(m.draft));
  const editable = m.status === "ready" && m.draft.status === "open" && !m.closed_kind;
  parts.push(...m.draft.notes.map((n) => note(n, editable)), nearby(m));
  parts.push(make("ul", { className: "lines" }, ...m.draft.lines.map((l) => line(l, editable))));
  if (editable) parts.push(addLine(), approval(m.draft));
  if (!m.closed_kind && m.status !== "approved") parts.push(closing(m));
  return parts;
}

// Every change goes to the server first. What is drawn afterwards is what the server saved.
// Returns whether it was saved; `saved` runs before the new draft is drawn. A problem is told also when she already moved to another message.
async function change(path, body = {}, saved = () => {}) {
  if (state.busy) return false;
  state.busy = true;
  const { id, draft } = state.open;
  let failed = null;
  try {
    const { ask_to_remember } = await api(path, { version: draft?.version ?? null, ...body });
    if (ask_to_remember) remembering().add(Number(path.split("/").pop()));
    saved();
  } catch (error) {
    failed = error;
  }
  state.busy = false;
  state.changes += 1; // answers that were asked for before this change are old
  toast(failed ? failed.message : "");
  try {
    if (state.selected === id) await open(id);
    await refresh();
  } catch { /* the next refresh tries again */ }
  return !failed;
}

const linePath = (l) => `/api/drafts/${state.open.draft.id}/lines/${l.id}`;
// The second click of a double click is ignored: after a redraw it would land on whatever moved under the pointer.
function button(text, action, className = "", line = "") {
  const node = make("button", { type: "button", className, textContent: text, onclick: (event) => { if (event.detail < 2) action(); } });
  node.dataset.key = `${line} ${text}`;
  return node;
}

function customerChoice(m) {
  const known = m.draft?.customer;
  const pick = make("select", { "aria-label": "לקוח" }, make("option", { value: "", textContent: "בחירת לקוח..." }),
    ...state.customers.map((c) => make("option", { value: c.id, textContent: `${fullName(c)} (${c.priority_code})` })));
  pick.dataset.key = "customer";
  const choose = (id) => {
    if (!id) return toast("קודם בוחרים לקוח מהרשימה");
    if (m.draft?.lines.length && (known || m.draft.version > 1) && !confirm("הטיוטה תחושב מחדש, ותיקונים שכבר נעשו בה יימחקו. להמשיך?")) return;
    change(`/api/messages/${m.id}/customer`, { customer_id: Number(id) });
  };
  const list = make("div", { className: "edit" }, pick, button("זה הלקוח", () => choose(pick.value)));
  if (known || m.customer) return make("details", { className: "change-customer" }, make("summary", { textContent: "הלקוח לא נכון?" }), list);
  const shared = m.same_phone.length > 1;
  return make("div", { className: "warning" },
    make("p", { textContent: shared ? "הטלפון שייך לכמה סניפים, צריך לבחור לקוח:" : "מספר לא מוכר, צריך לבחור לקוח:" }),
    shared ? make("div", { className: "buttons" }, ...m.same_phone.map((c) => button(fullName(c), () => choose(c.id)))) : list);
}

function summary(draft) {
  const count = (colour) => draft.lines.filter((l) => l.colour === colour && !l.confirmed).length;
  return make("p", {}, ...["red", "yellow", "green"].filter(count).flatMap((c) => [tag(c, `${COLOURS[c]}: ${count(c)}`), " "]));
}

// R-10: the other orders of this customer within 2 hours, so that nobody has to look for them in the queue.
function nearby(m) {
  return make("section", { className: "nearby", "aria-label": "הזמנות נוספות של הלקוח", hidden: !m.nearby.length },
    make("strong", { textContent: m.nearby.length > 1 ? "ההודעות הנוספות:" : "ההודעה הנוספת:" }),
    make("ul", {}, ...m.nearby.map((o) => make("li", {},
      make("span", { className: "top" }, make("span", {}, `${time(o.received_at)} · `, o.customer ? fullName({ name: o.customer, branch: o.branch }) : "לקוח לא מזוהה"), statusTag(o)),
      make("span", { className: "words", dir: "auto", textContent: o.text || "הקלטה" }),
      openNearby(o)))));
}

function openNearby(o) {
  const open = button("לפתוח אותה", () => select(o.id).catch((error) => toast(error.message)), "", `near ${o.id}`);
  open.setAttribute("aria-label", `לפתוח אותה: ${o.customer || "לקוח לא מזוהה"}, ${time(o.received_at)}`);
  return open;
}

// Another clerk worked on one of them: only this part changes, and what she does in the open message stays.
function drawNearby(m) {
  state.open = m;
  const old = $("draft").querySelector(".nearby"), key = old.contains(document.activeElement) ? document.activeElement.dataset.key : null;
  old.replaceWith(nearby(m));
  if (key) ($("draft").querySelector(`[data-key="${key}"]`) ?? $("draft")).focus({ preventScroll: true });
}

function note(n, editable) {
  const waiting = n.must_confirm && !n.confirmed;
  return make("div", { className: waiting ? "note confirm" : "note" },
    make("span", {}, make("strong", { textContent: waiting ? "לבדוק: " : n.must_confirm ? "✓ נבדק: " : "" }), make("bdi", { textContent: n.text })),
    waiting && editable ? button("בדקתי", () => change(`/api/drafts/${state.open.draft.id}/notes/${n.id}/confirm`), "", `note ${n.id}`) : null);
}

function line(l, editable) {
  const product = l.product;
  const quantity = l.quantity === null ? "כמות חסרה" : product ? amount(l.quantity, product.unit)
    : (l.said_unit ? amount(l.quantity, l.said_unit) : number(l.quantity));
  const editing = editable && edits()[l.id] !== undefined;
  const others = l.colour === "green" || l.confirmed ? [] : l.candidates.filter((c) => c.sku !== l.sku);
  return make("li", { className: `line ${l.confirmed ? "green" : l.colour}` },
    make("div", { className: "main" },
      l.confirmed ? tag("green", "✓ נבדק") : tag(l.colour, COLOURS[l.colour]),
      make("span", { className: "name", textContent: product ? product.name : "עוד לא נבחר מוצר" }),
      make("span", { className: "quantity", textContent: quantity }),
      product ? make("span", { className: "muted", textContent: `מק"ט ${product.sku}` }) : null,
      editable && !editing ? make("span", { className: "actions" },
        l.colour === "yellow" && !l.confirmed ? button("בדקתי, זה נכון", () => change(`${linePath(l)}/confirm`), "confirm", l.id) : null,
        button("תיקון", () => startEdit(l.id, product ? label(product) : "", l.quantity ?? ""), "", l.id),
        button("הסרה", () => { state.removing = l.id; draw(); }, "quiet", l.id)) : null),
    editable && state.removing === l.id ? removal(l) : null,
    l.origin === "message" ? make("div", { className: "muted" }, "הלקוח כתב: ", make("bdi", { textContent: `"${l.words}"` }), l.quantity === null && l.said_quantity !== null
      ? `, ${l.said_unit ? amount(l.said_quantity, l.said_unit) : number(l.said_quantity)}` : "") : null,
    l.reason ? make("div", { className: l.colour === "green" || l.confirmed ? "muted" : "why", textContent: l.reason }) : null,
    others.length && !editing ? make("div", { className: "choices" }, make("span", { className: "muted", textContent: product ? "אולי:" : "לבחור:" }),
      ...others.map((c) => editable ? button(c.name, () => change(linePath(l), { sku: c.sku }), "", l.id) : make("span", { className: "choice", textContent: c.name }))) : null,
    editing ? lineForm(l.id, "שמירה", (p, quantity, saved) => change(linePath(l), { sku: p.sku, quantity }, saved)) : null,
    editable && remembering().has(l.id) && l.origin === "message" && product ? remember(l) : null);
}

function removal(l) {
  return make("div", { className: "remember" }, make("span", { textContent: "להסיר את השורה הזו מההזמנה?" }),
    button("כן, להסיר", () => change(`${linePath(l)}/remove`), "", l.id),
    button("לא להסיר", () => { state.removing = null; draw(); }, "quiet", l.id));
}

function remember(l) {
  return make("div", { className: "remember" },
    make("span", {}, "לזכור את הכינוי ללקוח הזה? ", make("bdi", { textContent: `"${l.words}"` }), ` = ${l.product.name}`),
    button("לזכור", async () => {
      if (!await change(`${linePath(l)}/remember`)) return;
      remembering().delete(l.id);
      draw();
      toast("הכינוי נשמר ללקוח הזה", true);
    }, "", l.id),
    button("לא", () => { remembering().delete(l.id); draw(); }, "quiet", l.id));
}

const label = (p) => `${p.name} (${p.sku})`;

function lineForm(line, submitText, submit) {
  const typed = edits()[line];
  const field = (name, props) => {
    const input = make("input", { autocomplete: "off", value: typed[name], ...props, oninput: () => { typed[name] = input.value; unit.textContent = chosen()?.unit ?? ""; } });
    input.dataset.key = `${line} ${name}`;
    return input;
  };
  const chosen = () => state.products.find((p) => [label(p), p.sku, p.name].includes(typed.product.trim())) ?? null;
  const unit = make("span", { textContent: chosen()?.unit ?? "" });
  const problem = make("p", { className: "error", role: "alert" });
  const form = make("form", { className: "edit", noValidate: true, onsubmit: (event) => {
    event.preventDefault();
    problem.textContent = "";
    toast("");
    const product = chosen();
    const quantity = Number(typed.quantity);
    if (!product) problem.textContent = "צריך לבחור מוצר מהרשימה שנפתחת";
    else if (!(quantity > 0)) problem.textContent = "צריך למלא כמות גדולה מ-0";
    else {
      const mine = edits();
      submit(product, quantity, () => { delete mine[line]; });
    }
  } }, make("label", { className: "wide" }, "מוצר", field("product", { type: "text", list: "products", placeholder: "מתחילים להקליד שם" })),
  make("label", { className: "amount" }, "כמות", field("quantity", { type: "number", min: 0, step: "any", className: "small" }), unit),
  make("button", { type: "submit", className: "primary", textContent: submitText }), button("ביטול", () => stopEdit(line), "", line), problem);
  form.dataset.line = line;
  return form;
}

function approval(draft) {
  const approve = button("אישור והעברה ל-Priority", () => change(`/api/drafts/${draft.id}/approve`), "primary");
  const removing = draft.lines.some((l) => l.id === state.removing);
  const asked = state.closing?.id === state.open.id;
  approve.disabled = Boolean(draft.why_not) || isEditing() || removing || asked;
  return make("div", { className: "approval" }, approve,
    make("span", { className: "muted", textContent: asked ? "קודם עונים אם ההזמנה כבר הוקלדה" : removing ? "קודם עונים אם להסיר את השורה" : isEditing() ? "קודם שומרים או מבטלים את התיקון" : draft.why_not || "הכול נבדק" }));
}

// R-21. Leaving a message without pressing anything leaves it open, so the question comes only after a press.
const CLOSING = {
  typed: { press: "הוקלד ידנית", ask: "כבר הקלדת את ההזמנה ב-Priority?", yes: "כן, הקלדתי" },
  handled: { press: "טופל", ask: "סיימת לטפל בהודעה?", yes: "כן, סיימתי" },
};
function closing(m) {
  const asked = state.closing?.id === m.id ? CLOSING[state.closing.kind] : null;
  const ask = (kind) => { state.closing = kind && { id: m.id, kind }; draw(); };
  if (asked) return make("div", { className: "remember", role: "group", "aria-label": asked.ask }, make("span", { textContent: asked.ask }),
    button(asked.yes, () => { const { kind } = state.closing; change(`/api/messages/${m.id}/close`, { kind, closings: m.closings }, () => { state.closing = null; }); }, "", "close"),
    button("עוד לא", () => ask(null), "quiet", "close"));
  const kinds = m.reason === "not an order" ? ["handled", "typed"] : ["typed"];
  return make("div", { className: "buttons" }, ...kinds.map((kind) => button(CLOSING[kind].press, () => ask(kind), "quiet", "close")));
}

function closed(m) {
  return make("div", { className: "done" }, make("strong", { textContent: `✓ ${m.status_text}` }),
    make("span", {}, ` · ${m.closed_by}, ${day(m.closed_at)} ${time(m.closed_at)} `),
    button("להחזיר לרשימה", () => change(`/api/messages/${m.id}/reopen`, { closings: m.closings }), "quiet", "close"));
}

function approved({ clerk, approved_at, status, file }) {
  return make("div", { className: status === "done" ? "done" : "warning" },
    make("strong", { textContent: status === "done" ? "✓ ההזמנה אושרה ויצאה" : "אושרה, עוד לא יצאה. המערכת מנסה שוב לבד" }),
    make("span", {}, ` · ${clerk}, ${day(approved_at)} ${time(approved_at)}`, file ? " · " : "", file ? make("bdi", { dir: "ltr", textContent: file }) : ""));
}

function addLine() {
  if (!edits().new) return make("div", {}, button("+ הוספת מוצר", () => startEdit("new"), "", "new"));
  return make("div", { className: "line" }, lineForm("new", "הוספה",
    (p, quantity, saved) => change(`/api/drafts/${state.open.draft.id}/lines`, { sku: p.sku, quantity }, saved)));
}

// ---- login, new message

async function showLogin() {
  state.clerk = null;
  $("app").hidden = true;
  $("login").hidden = false;
  for (const dialog of document.querySelectorAll("dialog[open]")) dialog.close(); // it would cover the login; what she typed stays in it
  let answer;
  try {
    answer = await api("/api/login");
  } catch {
    $("login-error").textContent = "אין קשר עם השרת. מנסים שוב...";
    setTimeout(showLogin, POLL_MS);
    return;
  }
  $("login-error").textContent = "";
  const { clerk, names, mode } = answer;
  if (clerk) return showApp(clerk, mode);
  $("login-name").replaceChildren(make("option", { value: "", textContent: "בחירת שם..." }), ...names.map((name) => make("option", { textContent: name })));
  $("login-hint").hidden = mode === "live";
  $("login-name").focus();
}

function showApp(clerk, mode) {
  Object.assign(state, { clerk, selected: null, shown: "", message: "" });
  $("login").hidden = true;
  $("app").hidden = false;
  $("clerk").textContent = clerk;
  $("mode").hidden = mode === "live";
  $("mode").textContent = mode === "off" ? "המודל כבוי" : "מצב הדגמה";
  $("message").replaceChildren(make("p", { className: "empty", textContent: "בוחרים הודעה מהתור." }));
  $("draft").replaceChildren();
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
  try {
    await api("/api/logout", {});
  } catch (error) {
    if (error.status !== 401) return toast(`היציאה לא הצליחה, ${$("clerk").textContent} עדיין במערכת. כדאי לנסות שוב`);
  }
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

const DAY = [["received", "נכנסו"], ["approved_unchanged", "אושרו בלי תיקון"], ["approved_corrected", "אושרו אחרי תיקון או השלמה"], ["typed_with_draft", "הוקלדו ידנית, למרות שהייתה טיוטה"], ["typed_without_draft", "הוקלדו ידנית, בלי טיוטה"], ["handled", "פניות שטופלו"], ["manual", "מחכות לטיפול ידני"], ["waiting", "עוד מחכות"]];
async function showDay() {
  $("day-error").textContent = "";
  const asked = $("day-date").value;
  if (!asked) return;
  try {
    const counts = await api(`/api/day?date=${asked}`);
    if (asked === $("day-date").value) $("day-counts").replaceChildren(...DAY.flatMap(([key, text]) => [make("dt", { textContent: text }), make("dd", { textContent: number(counts[key]) })]));
  } catch (error) {
    $("day-counts").replaceChildren();
    $("day-error").textContent = error.message;
  }
}
$("day-button").addEventListener("click", () => {
  $("day-date").value ||= state.today;
  $("day-dialog").showModal();
  showDay();
});
$("day-date").addEventListener("change", showDay);
$("day-close").addEventListener("click", () => $("day-dialog").close());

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
    const phone = $("new-phone").value, file = $("new-audio").files[0], text = $("new-text").value.trim();
    if (Boolean(file) === Boolean(text)) throw new Refused(422, file ? "או הודעה כתובה או הקלטה, לא שתיהן" : "צריך לכתוב הודעה או לבחור הקלטה");
    if (/[^ -~]/.test(phone)) throw new Refused(422, "הטלפון לא תקין"); // a header takes plain characters only
    const { id } = file ? await api("/api/recordings", file, { headers: { "Content-Type": "application/octet-stream", "X-Phone": phone }, body: file })
      : await api("/api/messages", { phone, text });
    $("new-text").value = $("new-audio").value = "";
    $("new-dialog").close();
    $("tab-open").click();
    await select(id);
  } catch (error) {
    $("new-error").textContent = error.message;
  }
  button.disabled = false;
});

setInterval(() => { if (state.clerk && !document.hidden) refresh().catch(() => {}); }, POLL_MS);
showLogin();
