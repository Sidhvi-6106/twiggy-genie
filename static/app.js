// Genie web app. All server text is inserted with textContent, so restaurant data can never run as HTML.
const $ = (id) => document.getElementById(id);
let token = null;
try { token = localStorage.getItem("twiggy_token"); } catch {}
let orderStream = null;

async function api(path, options = {}) {
  const headers = { "Content-Type": "application/json" };
  if (token) headers.Authorization = `Bearer ${token}`;
  const res = await fetch(`/api${path}`, { ...options, headers });
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    const detail = Array.isArray(body.detail) ? body.detail.map((d) => `${d.loc.at(-1)}: ${d.msg}`).join("; ") : body.detail;
    throw Object.assign(new Error(detail || res.statusText), { status: res.status });
  }
  return res;
}

// EventSource cannot send an Authorization header, so we read the SSE stream with fetch.
async function readEvents(path, options, onEvent) {
  const res = await api(path, options);
  const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) return;
    buffer += value;
    const frames = buffer.split("\n\n");
    buffer = frames.pop();
    for (const frame of frames) if (frame.startsWith("data: ")) onEvent(JSON.parse(frame.slice(6)));
  }
}

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}
function addToLog(node) { $("log").append(node); node.scrollIntoView({ block: "end" }); return node; }
function format(node, text) {   // only **bold** is supported
  node.replaceChildren(...text.split("**").map((part, i) => (i % 2 ? el("strong", "", part) : part)));
}

function renderCart(cart) {
  if (!cart.items?.length) { $("cart").textContent = "Empty"; return; }
  const row = (a, b, cls = "line") => { const d = el("div", cls); d.append(el("span", "", a), el("span", "", b)); return d; };
  $("cart").replaceChildren(
    el("div", "", cart.restaurant_name),
    ...cart.items.map((i) => row(`${i.quantity} × ${i.name}`, `₹${i.line_total}`)),
    row("Total", `₹${cart.total}`, "line total"),
    el("div", "", `About ${cart.eta_minutes} min${cart.over_budget ? " · over your budget" : ""}`));
}

async function send(text) {
  addToLog(el("div", "msg user", text));
  let bubble = null, said = "", lastTool = null;
  const button = $("chatForm").querySelector("button:last-child");
  button.disabled = true;
  try {
    await readEvents("/chat", { method: "POST", body: JSON.stringify({ text }) }, (e) => {
      if (e.type === "tool_call") {
        lastTool = el("details", "tool");
        lastTool.append(el("summary", "", `⚙ ${e.name} …`), el("pre", "", JSON.stringify(e.args, null, 2)));
        addToLog(lastTool);
        bubble = null;
      } else if (e.type === "tool_result") {
        lastTool.querySelector("summary").textContent = `${e.ok ? "✓" : "✗"} ${e.name}${e.ok ? "" : ": " + e.data.error}`;
        lastTool.querySelector("pre").textContent += "\n→ " + JSON.stringify(e.data, null, 2);
        if (e.ok && ["add_to_cart", "view_cart", "preview_order"].includes(e.name)) renderCart(e.data);
      } else if (e.type === "text") {
        if (!bubble) { bubble = addToLog(el("div", "msg")); said = ""; }
        said += e.text;
        format(bubble, said.trimStart());
        bubble.scrollIntoView({ block: "end" });
      } else if (e.type === "cart") renderCart(e.cart);
    });
    if ($("speak").checked && said) speechSynthesis.speak(new SpeechSynthesisUtterance(said.replace(/\*\*|•/g, "")));
  } catch (err) {
    addToLog(el("div", "msg error", err.message));
  } finally {
    button.disabled = false;
  }
}

async function watchOrders() {
  orderStream?.abort();
  orderStream = new AbortController();
  const signal = orderStream.signal;
  while (!signal.aborted) {
    try {
      await readEvents("/orders/stream", { signal }, (o) =>
        addToLog(el("div", "msg order", `Order ${o.order_id}: ${o.status.replaceAll("_", " ")}`)));
    } catch { /* reconnect below */ }
    await new Promise((r) => setTimeout(r, 3000));
  }
}

async function start() {
  try {
    const me = await (await api("/profile")).json();
    $("who").textContent = `${me.name || me.email} · ${me.city} · ${me.diet}`;
    $("auth").hidden = true;
    $("app").hidden = false;
    renderCart(await (await api("/cart")).json());
    watchOrders();
  } catch { logout(); }
}

function logout() {
  orderStream?.abort();
  token = null;
  try { localStorage.removeItem("twiggy_token"); } catch {}
  $("auth").hidden = false;
  $("app").hidden = true;
  $("who").textContent = "";
  $("log").replaceChildren();
}

$("authForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const action = event.submitter?.value || "login";
  const form = Object.fromEntries(new FormData(event.target));
  form.allergens = form.allergens.split(",").map((s) => s.trim()).filter(Boolean);
  form.budget = Number(form.budget);
  $("authError").textContent = "";
  try {
    token = null;
    const body = action === "signup" ? form : { email: form.email, password: form.password };
    token = (await (await api(`/auth/${action}`, { method: "POST", body: JSON.stringify(body) })).json()).token;
    try { localStorage.setItem("twiggy_token", token); } catch {}
    start();
  } catch (err) { $("authError").textContent = err.message; }
});

$("chatForm").addEventListener("submit", (event) => {
  event.preventDefault();
  const text = $("text").value.trim();
  if (!text || $("chatForm").querySelector("button:last-child").disabled) return;
  $("text").value = "";
  send(text);
});
$("reset").onclick = async () => { await api("/chat/reset", { method: "POST" }); $("log").replaceChildren(); renderCart({}); };
$("logout").onclick = logout;

// Voice input (bonus). Uses the browser's speech recognition where available.
const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
if (!Recognition) $("mic").hidden = true;
else $("mic").onclick = () => {
  const rec = new Recognition();
  rec.lang = "en-IN";
  rec.onresult = (e) => send(e.results[0][0].transcript);
  rec.onstart = () => $("mic").classList.add("on");
  rec.onend = () => $("mic").classList.remove("on");
  rec.start();
};

fetch("/api/cities").then((r) => r.json()).then((cities) =>
  document.querySelector("[name=city]").replaceChildren(...cities.map((c) => el("option", "", c))));
if (token) start();
