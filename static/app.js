// The clerk's screen. All text goes in with textContent, so a message can never become part of the page.
const $ = (id) => document.getElementById(id);
const POLL_MS = 3000;
const COLOURS = { green: "✓ ברור", yellow: "! לבדוק", red: "✕ להשלים" };
const state = { done: false, selected: null, shown: "", clerk: null };

function make(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (key in node) node[key] = value;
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
  if (current && `${current.id}/${current.status}/${current.version}` !== state.shown) await open(current.id);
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
  state.shown = `${m.id}/${m.status}/${m.version}`;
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
  if (!m.draft) {
    parts.push(make("p", { className: "muted", textContent: "אין טיוטה להודעה הזו. ההודעה המקורית מוצגת במלואה." }));
    return parts;
  }
  if (m.draft.status === "stale") parts.push(make("p", { className: "warning", textContent: "הטיוטה הזו חושבה ללקוח הקודם, ואי אפשר לאשר אותה." }));
  if (!m.draft.customer) parts.push(customerWarning(m));
  parts.push(make("h2", { textContent: "טיוטת הזמנה" }), summary(m.draft));
  parts.push(...m.draft.notes.map(note));
  parts.push(make("ul", { className: "lines" }, ...m.draft.lines.map(line)));
  return parts;
}

function customerWarning(m) {
  const names = m.same_phone.map(fullName).join(" / ");
  return make("p", { className: "warning", textContent: names
    ? `הטלפון שייך לכמה סניפים, צריך לבחור לקוח: ${names}` : "מספר לא מוכר, צריך לבחור לקוח" });
}

function summary(draft) {
  const count = (colour) => draft.lines.filter((l) => l.colour === colour).length;
  return make("p", {}, ...["red", "yellow", "green"].filter(count).flatMap((c) => [tag(c, `${COLOURS[c]}: ${count(c)}`), " "]));
}

function note(n) {
  return make("p", { className: n.must_confirm ? "note confirm" : "note" },
    make("strong", { textContent: n.must_confirm ? "לבדוק: " : "הערה: " }), make("bdi", { textContent: n.text }));
}

function line(l) {
  const product = l.product;
  const quantity = l.quantity === null ? "כמות חסרה" : product ? `${number(l.quantity)} ${product.unit}`
    : `${number(l.quantity)}${l.said_unit ? ` ${l.said_unit}` : ""}`;
  return make("li", { className: `line ${l.colour}` },
    make("div", { className: "main" },
      tag(l.colour, COLOURS[l.colour]),
      make("span", { className: "name", textContent: product ? product.name : "עוד לא נבחר מוצר" }),
      make("span", { className: "quantity", textContent: quantity }),
      product ? make("span", { className: "muted", textContent: `מק"ט ${product.sku}` }) : null),
    l.origin === "message" ? make("div", { className: "muted" }, "הלקוח כתב: ", make("bdi", { textContent: `"${l.words}"` })) : null,
    l.reason ? make("div", { className: l.colour === "green" ? "muted" : "why", textContent: l.reason }) : null,
    l.colour !== "green" && l.candidates.length ? make("ul", { className: "choices", "aria-label": "מוצרים אפשריים" },
      ...l.candidates.map((c) => make("li", { textContent: c.name }))) : null);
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
  refresh().catch(() => {});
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
