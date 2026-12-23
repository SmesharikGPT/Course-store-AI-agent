const form = document.querySelector("form");
const input = document.querySelector("textarea");
const send = document.querySelector("#send");
const restart = document.querySelector("#restart");
const welcome = document.querySelector("#welcome");
const historyBox = document.querySelector("#history");
const scrollBox = document.querySelector("#scroll");
const modes = document.querySelectorAll("[data-mode]");
const stats = document.querySelector("#stats");

let mode = "single";
let session = "";
let busy = false;

function setBusy(value) {
  busy = value;
  document.querySelectorAll("button").forEach(button => button.disabled = value);
  send.disabled = busy || !input.value.trim();
}

function bubble(text, kind) {
  welcome.hidden = true;
  const item = document.createElement("div");
  item.className = "bubble " + kind;
  item.textContent = text;
  historyBox.append(item);
  scrollBox.scrollTop = scrollBox.scrollHeight;
  return item;
}

async function post(path, payload) {
  let response;
  try {
    response = await fetch("/api/" + path, {
      method: "POST",
      headers: {"Content-Type": "application/json", "X-Session": session},
      body: JSON.stringify(payload)
    });
  } catch {
    throw new Error("Связь с магазином прервалась. Перед повтором операции проверьте статус заказа.");
  }
  const data = await response.json();
  if (!response.ok) throw new Error(data.error);
  return data;
}

async function start() {
  setBusy(true);
  try {
    const data = await post("start", {});
    session = data.session;
    document.querySelector("#model").textContent = data.model;
    historyBox.replaceChildren();
    stats.textContent = "";
    welcome.hidden = false;
    input.value = "";
    input.style.height = "";
  } catch (error) {
    bubble(error.message, "error");
  } finally {
    setBusy(false);
  }
}

function addActions(item, data) {
  const box = document.createElement("div");
  box.className = "actions";
  const label = data.action === "refund" ? "Подтвердить возврат" : "Выдать сертификат";
  for (const [text, approve] of [[label, true], ["Отменить", false]]) {
    const button = document.createElement("button");
    button.textContent = text;
    button.addEventListener("click", () => exchange("decision", {token: data.token, approve}, text));
    box.append(button);
  }
  item.append(box);
  scrollBox.scrollTop = scrollBox.scrollHeight;
}

async function exchange(path, payload, text) {
  if (busy) return;
  setBusy(true);
  historyBox.querySelector(".actions")?.remove();
  bubble(text, "user");
  const pending = bubble(path === "chat" ? "Проверяю…" : "Обрабатываю решение…", "loading");
  try {
    const data = await post(path, payload);
    pending.remove();
    const item = bubble(data.text, "answer");
    if (data.token) addActions(item, data);
    stats.textContent = data.tokens ? data.tokens + " ток. · " + data.seconds.toLocaleString("ru") + " с" : "";
    if (item.offsetHeight > scrollBox.clientHeight * 0.7) item.scrollIntoView({block: "start"});
  } catch (error) {
    pending.remove();
    bubble(error.message, "error");
  } finally {
    setBusy(false);
  }
}

function ask(message) {
  if (busy || !message) return;
  exchange("chat", {message, mode}, message);
}

form.addEventListener("submit", event => {
  event.preventDefault();
  if (busy || !input.value.trim()) return;
  ask(input.value.trim());
  input.value = "";
  input.style.height = "";
});

input.addEventListener("input", () => {
  input.style.height = "auto";
  input.style.height = input.scrollHeight + "px";
  send.disabled = busy || !input.value.trim();
});

input.addEventListener("keydown", event => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    form.requestSubmit();
  }
});

modes.forEach(button => button.addEventListener("click", () => {
  mode = button.dataset.mode;
  modes.forEach(other => other.setAttribute("aria-pressed", String(other === button)));
}));

document.querySelectorAll("[data-text]").forEach(button => {
  button.addEventListener("click", () => ask(button.dataset.text));
});
restart.addEventListener("click", start);
start();
