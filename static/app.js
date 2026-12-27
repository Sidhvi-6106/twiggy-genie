// Genie web app. All server text is inserted with textContent, so restaurant data can never run as HTML.
const $ = (id) => document.getElementById(id);
let token = null;
try { token = localStorage.getItem("twiggy_token"); } catch {}
let orderStream = null;
let profile = null;
let busy = false;          // true while Genie is answering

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

// ---------- Cart: edit quantities and check out without typing ----------
const post = async (path, body) => (await api(path, { method: "POST", body: JSON.stringify(body || {}) })).json();
const say = (text, cls = "msg") => { const node = addToLog(el("div", cls)); format(node, text); return node; };

function button(label, onClick, cls = "") {
  const b = el("button", cls, label);
  b.type = "button";
  b.onclick = async () => {
    b.disabled = true;
    try { await onClick(); } catch (err) { say(err.message, "msg error"); }
    b.disabled = false;
  };
  return b;
}

async function setQuantity(dishId, quantity) {
  renderCart(await post("/cart/items", { dish_id: dishId, quantity, mode: "set" }));
  showQuickReplies([]);      // the cart changed, so an earlier preview is no longer valid
}

function renderCart(cart) {
  if (!cart.items?.length) { $("cart").replaceChildren(el("p", "muted", "Nothing here yet. Ask Genie for something!")); return; }
  const lines = cart.items.map((i) => {
    const row = el("div", "line"), qty = el("span", "qty");
    qty.append(button("−", () => setQuantity(i.dish_id, i.quantity - 1), "ghost"), el("b", "", i.quantity),
      button("+", () => setQuantity(i.dish_id, i.quantity + 1), "ghost"));
    row.append(el("span", "grow", i.name), qty, el("span", "", `₹${i.line_total}`));
    return row;
  });
  const total = el("div", "line total");
  total.append(el("span", "grow", "Total"), el("span", "", `₹${cart.total}`));
  const bar = el("meter", "budget");       // how much of the usual budget this cart uses
  bar.max = cart.budget || 1; bar.high = cart.budget * 0.8; bar.optimum = 0; bar.value = cart.total;
  $("cart").replaceChildren(el("strong", "", cart.restaurant_name), ...lines, total, bar,
    el("div", cart.over_budget ? "error" : "muted",
      `${cart.over_budget ? "Over" : "Within"} your ₹${cart.budget} budget · about ${cart.eta_minutes} min`),
    button("Review & place order", checkout, "wide"));
}

// Checkout from the cart uses the same preview -> confirmation id -> place flow as the chat.
async function checkout() {
  const p = await post("/orders/preview");
  showTab("chat");
  const card = el("div", "msg confirm");
  card.append(el("strong", "", `Your order from ${p.restaurant_name}`),
    ...p.items.map((i) => el("div", "", `• ${i.quantity} × ${i.name}: ₹${i.line_total}`)),
    el("div", "", `Total ₹${p.total} · about ${p.eta_minutes} min · to ${p.delivery_address}`));
  let sure = !p.requires_extra_confirmation;     // large orders need a second click
  const yes = button("✓ Place order", async () => {
    if (!sure) { sure = true; yes.textContent = `₹${p.total} is a big order. Click again to confirm`; return; }
    await post("/orders", { confirmation_id: p.confirmation_id, confirm_high_value: p.requires_extra_confirmation });
    card.querySelector(".row").remove();
    card.append(el("div", "muted", "Placed. Track it on the right."));
    renderCart({});
    await loadOrders();
  });
  const row = el("div", "row");
  row.append(yes, button("Not now", () => card.remove(), "ghost"));
  card.append(row);
  addToLog(card);
}

// ---------- Dish cards built from the search tool's result ----------
async function addDish(dish) {
  const body = { dish_id: dish.dish_id, quantity: 1 };
  try {
    renderCart(await post("/cart/items", body));
  } catch (err) {
    if (!/replace/i.test(err.message) || !confirm(`${err.message}\n\nReplace your cart?`)) throw err;
    renderCart(await post("/cart/items", { ...body, replace_cart: true }));
  }
  showQuickReplies([]);
}

function dishCard(d, restaurant) {
  const card = el("div", "card dish"), title = el("div", "dishName");
  title.append(el("span", `dot ${d.diet_type}`), el("strong", "", d.name));
  card.append(title, el("div", "muted", restaurant),
    el("div", "", `₹${d.price} · ★ ${d.rating} · ${d.eta_minutes} min`),
    el("div", "muted", `${"🌶".repeat(d.spice) || "Mild"}${d.allergens.length ? " · has " + d.allergens.join(", ") : ""}`));
  if (d.blocked_reason) { card.classList.add("blocked"); card.append(el("div", "error", `🛡️ ${d.blocked_reason}`)); }
  else card.append(button("+ Add", () => addDish(d)));
  return card;
}

function showDishes(results) {
  const cards = results.flatMap((r) => r.open_now ? r.dishes.filter((d) => !d.blocked_reason).map((d) => dishCard(d, r.name)) : []);
  if (!cards.length) return;
  const strip = el("div", "dishes");
  strip.append(...cards.slice(0, 8));
  addToLog(strip);
}

// ---------- Browse: search and order without the AI ----------
function showTab(name) {
  $("chat").hidden = name !== "chat";
  $("browse").hidden = name !== "browse";
  $("tabChat").classList.toggle("active", name === "chat");
  $("tabBrowse").classList.toggle("active", name === "browse");
  if (name === "browse") searchRestaurants().catch((err) => $("results").replaceChildren(el("p", "error", err.message)));
}

async function searchRestaurants() {
  const params = new URLSearchParams();
  if ($("query").value.trim()) params.set("q", $("query").value.trim());
  if ($("vegOnly").checked) params.set("veg", "true");
  if ($("topRated").checked) params.set("min_rating", "4");
  if ($("under300").checked) params.set("max_price", "300");
  const { results } = await (await api(`/restaurants?${params}`)).json();
  if (!results.length) { $("results").replaceChildren(el("p", "muted", "No open restaurant matches. Try removing a filter.")); return; }
  $("results").replaceChildren(...results.map((r) => {
    const box = el("div", "card restaurant"), head = el("div", "line"), strip = el("div", "dishes");
    head.append(el("strong", "grow", r.name), el("span", "badge", `★ ${r.rating}`), el("span", "badge", `🕒 ${r.eta_minutes} min`));
    strip.append(...r.dishes.map((d) => dishCard(d, r.cuisine)));
    box.append(head, el("div", "muted", r.cuisine), strip, button("View full menu →", () => openMenu(r.restaurant_id), "ghost"));
    return box;
  }));
}

async function openMenu(id) {
  const { restaurant, dishes } = await (await api(`/restaurants/${id}/menu`)).json();
  const grid = el("div", "menu");
  grid.append(...dishes.map((d) => dishCard(d, restaurant.cuisine)));
  $("results").replaceChildren(button("← Back to results", searchRestaurants, "ghost"),
    el("h2", "", `${restaurant.name} · ★ ${restaurant.rating}${restaurant.open_now ? "" : " · Closed now"}`), grid);
  $("results").scrollTop = 0;
}

// ---------- Quick replies ----------
const STARTERS = ["Something spicy under ₹300", "Dinner for two under ₹600", "Mujhe kuch meetha chahiye", "Order my usual"];

function showQuickReplies(options) {
  $("quick").replaceChildren(...options.map(([label, text]) => button(label, () => send(text), "chip")));
}
function welcome() {
  $("log").replaceChildren();
  say(`Hi ${profile.name || "there"}! I'm **Genie**. Tell me what you're craving, or tap a suggestion below.`);
  showQuickReplies(STARTERS.map((s) => [s, s]));
}

// ---------- Chat ----------
const TOOL_LABELS = { search_restaurants: "Searching restaurants", get_menu: "Reading the menu", add_to_cart: "Updating your cart",
  view_cart: "Checking your cart", preview_order: "Preparing your preview", place_order: "Placing your order",
  track_order: "Tracking your order", cancel_order: "Cancelling your order" };

async function send(text) {
  if (busy) return;
  busy = true;
  $("sendButton").disabled = true;
  showQuickReplies([]);
  addToLog(el("div", "msg user", text));
  const typing = addToLog(el("div", "typing", "Genie is thinking"));
  let bubble = null, said = "", lastTool = null, found = [], answer = "";
  try {
    await readEvents("/chat", { method: "POST", body: JSON.stringify({ text }) }, (e) => {
      if (e.type === "tool_call") {
        lastTool = el("details", "tool");
        lastTool.append(el("summary", "", `⏳ ${TOOL_LABELS[e.name] || e.name} (${e.name})`), el("pre", "", JSON.stringify(e.args, null, 2)));
        addToLog(lastTool);
        bubble = null;
      } else if (e.type === "tool_result") {
        lastTool.querySelector("summary").textContent =
          `${e.ok ? "✓" : "✗"} ${TOOL_LABELS[e.name] || e.name} (${e.name})${e.ok ? "" : ": " + e.data.error}`;
        lastTool.querySelector("pre").textContent += "\n→ " + JSON.stringify(e.data, null, 2);
        if (e.ok && ["add_to_cart", "view_cart", "preview_order"].includes(e.name)) renderCart(e.data);
        if (e.ok && e.name === "search_restaurants") found = e.data.results;
      } else if (e.type === "text") {
        typing.remove();
        if (!bubble) { bubble = addToLog(el("div", "msg")); said = ""; }
        // The free AI tier has limits. Say so plainly and point to Browse, which needs no model.
        const chunk = e.text.includes("couldn't reach the language model")
          ? "Genie's AI is busy or out of free quota right now. You can still order from the **🍽️ Browse** tab."
          : e.text;
        said += chunk;
        answer += chunk;
        format(bubble, said.trimStart());
        bubble.scrollIntoView({ block: "end" });
      } else if (e.type === "cart") renderCart(e.cart);
    });
    showDishes(found);
    // Only offer Yes/No when Genie is actually waiting for a yes. The server still checks it.
    if (answer.includes("**yes**")) showQuickReplies([["✓ Yes", "yes"], ["✕ No", "no"]]);
    if ($("speak").checked && answer) speechSynthesis.speak(new SpeechSynthesisUtterance(answer.replace(/\*\*|•/g, "")));
    await loadOrders();
  } catch (err) {
    say(err.message, "msg error");
  } finally {
    typing.remove();
    busy = false;
    $("sendButton").disabled = false;
  }
}

// ---------- Live order tracking ----------
const STEPS = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"];
const pretty = (status) => status.replaceAll("_", " ").toLowerCase();

function orderCard(o) {
  const card = el("div", "order");
  card.append(el("strong", "", o.restaurant_name), el("div", "muted", `₹${o.total} · ${o.order_id}`));
  if (o.status !== "CANCELLED") {
    const bar = el("div", "steps");
    bar.append(...STEPS.map((s, i) => el("i", i <= STEPS.indexOf(o.status) ? "done" : "")));
    card.append(bar);
  }
  card.append(el("div", "status", pretty(o.status)));
  if (["PLACED", "ACCEPTED"].includes(o.status))
    card.append(button("Cancel order", async () => { await post(`/orders/${o.order_id}/cancel`); await loadOrders(); }, "ghost"));
  return card;
}

async function loadOrders() {
  const orders = await (await api("/orders")).json();
  $("orders").replaceChildren(...(orders.length ? orders.slice(0, 3).map(orderCard) : [el("p", "muted", "No orders yet.")]));
}

async function watchOrders() {
  orderStream?.abort();
  orderStream = new AbortController();
  const signal = orderStream.signal;
  while (!signal.aborted) {
    try {
      await readEvents("/orders/stream", { signal }, (o) => {
        say(`🛵 Order from ${o.restaurant_name}: **${pretty(o.status)}**`, "msg update");
        loadOrders();
      });
    } catch { /* reconnect below */ }
    await new Promise((r) => setTimeout(r, 3000));
  }
}

// ---------- Profile ----------
function showProfile() {
  const who = $("who");
  if (!profile.name && profile.email.endsWith("@twiggy.test")) profile.name = "Demo user";   // demo and eval accounts
  who.replaceChildren(el("span", "", profile.name || profile.email), el("span", "badge", `📍 ${profile.city}`),
    el("span", "badge", `🥗 ${profile.diet}`), el("span", "badge", `💰 ₹${profile.budget}`),
    ...(profile.allergens.length ? [el("span", "badge warn", `🛡️ blocks ${profile.allergens.join(", ")}`)] : []));
}

$("editProfile").onclick = () => {
  const form = $("profileForm");
  for (const key of ["name", "address", "city", "diet", "budget"]) form.elements[key].value = profile[key];
  form.elements.allergens.value = profile.allergens.join(", ");
  $("profileError").textContent = "";
  $("profileDialog").showModal();
};
$("profileForm").addEventListener("submit", async (event) => {
  if (event.submitter?.value !== "save") return;          // Close button: let the dialog close
  event.preventDefault();
  const body = Object.fromEntries(new FormData(event.target));
  body.allergens = body.allergens.split(",").map((s) => s.trim()).filter(Boolean);
  body.budget = Number(body.budget);
  if (body.city === profile.city) { body.lat = profile.lat; body.lng = profile.lng; }
  try {
    profile = await (await api("/profile", { method: "PUT", body: JSON.stringify(body) })).json();
    showProfile();
    renderCart(await (await api("/cart")).json());
    $("profileDialog").close();
    if (!$("browse").hidden) await searchRestaurants();
  } catch (err) { $("profileError").textContent = err.message; }
});

async function start() {
  try {
    profile = await (await api("/profile")).json();
    showProfile();
    $("auth").hidden = true;
    for (const id of ["app", "tabs", "userActions"]) $(id).hidden = false;
    showTab("chat");
    welcome();
    renderCart(await (await api("/cart")).json());
    await loadOrders();
    watchOrders();
  } catch { logout(); }
}

function logout() {
  orderStream?.abort();
  token = null;
  try { localStorage.removeItem("twiggy_token"); } catch {}
  $("auth").hidden = false;
  for (const id of ["app", "tabs", "userActions"]) $(id).hidden = true;
  $("who").textContent = "";
  $("log").replaceChildren();
  $("who").replaceChildren();
}

$("authForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const action = event.submitter?.value || "login";
  const form = Object.fromEntries(new FormData(event.target));
  form.allergens = (form.allergens || "").split(",").map((s) => s.trim()).filter(Boolean);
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
  if (!text || busy) return;
  $("text").value = "";
  send(text);
});
$("reset").onclick = async () => { await api("/chat/reset", { method: "POST" }); showTab("chat"); welcome(); renderCart({}); };
$("logout").onclick = logout;

// Voice input (bonus): tap the mic, speak, tap again to stop. Nothing is sent until you press Send.
const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
let listening = null;
if (!Recognition) $("mic").hidden = true;
else $("mic").onclick = () => {
  if (listening) return listening.stop();          // second tap stops
  const rec = new Recognition();
  const before = $("text").value.trim();           // keep what is already in the box
  rec.lang = "en-IN";
  rec.continuous = true;                           // don't stop at the first pause
  rec.interimResults = true;                       // show words while you speak
  rec.onstart = () => $("mic").classList.add("on");
  rec.onresult = (e) => {
    const heard = [...e.results].map((r) => r[0].transcript).join("");
    $("text").value = `${before} ${heard}`.trim();
  };
  rec.onerror = (e) => { if (e.error !== "aborted") say(`Voice input problem: ${e.error}`, "msg error"); };
  rec.onend = () => { listening = null; $("mic").classList.remove("on"); $("text").focus(); };
  listening = rec;
  rec.start();
};

$("tabChat").onclick = () => showTab("chat");
$("tabBrowse").onclick = () => showTab("browse");
$("searchForm").addEventListener("submit", (e) => { e.preventDefault(); searchRestaurants(); });
for (const id of ["vegOnly", "topRated", "under300"]) $(id).onchange = () => searchRestaurants();
$("cuisines").replaceChildren(...["Biryani", "Paneer", "Dosa", "Pizza", "Dessert"].map((name) =>
  button(name, () => { $("query").value = name; return searchRestaurants(); }, "chip")));

// Sign up and log in share one form.
function setMode(mode) {
  const signup = mode === "signup";
  $("profileFields").hidden = $("profileFields").disabled = !signup;
  $("authButton").value = mode;
  $("authButton").textContent = signup ? "Create account" : "Log in";
  $("modeSignup").classList.toggle("active", signup);
  $("modeLogin").classList.toggle("active", !signup);
  $("authError").textContent = "";
}
$("modeSignup").onclick = () => setMode("signup");
$("modeLogin").onclick = () => setMode("login");
$("demo").onclick = async () => {
  try {
    token = null;
    token = (await post("/eval/token", { diet: "nonveg", allergens: [], city: "Hyderabad", budget: 500 })).token;
    try { localStorage.setItem("twiggy_token", token); } catch {}
    start();
  } catch (err) { $("authError").textContent = err.message; }
};

// Light and dark theme, remembered on this device.
function setTheme(theme) {
  document.documentElement.dataset.theme = theme;
  try { localStorage.setItem("twiggy_theme", theme); } catch {}
}
let savedTheme = null;
try { savedTheme = localStorage.getItem("twiggy_theme"); } catch {}
setTheme(savedTheme || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light"));
$("theme").onclick = () => setTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark");

fetch("/api/cities").then((r) => r.json()).then((cities) =>
  document.querySelectorAll("[name=city]").forEach((select) => select.replaceChildren(...cities.map((c) => el("option", "", c)))))
  .then(() => { if (token) start(); });
