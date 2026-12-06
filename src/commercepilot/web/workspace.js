const form = document.querySelector("#query-form");
const input = document.querySelector("#question");
const messages = document.querySelector("#messages");
const welcome = document.querySelector("#welcome");
const results = document.querySelector("#results-list");
const count = document.querySelector("#result-count");
const mode = document.querySelector("#mode");
const examples = [...document.querySelectorAll(".example")];
const reset = document.querySelector("#reset");
const send = document.querySelector("#send");
const historyList = document.querySelector("#history-list");
const historyNotice = document.querySelector("#history-notice");
const currency = new Intl.NumberFormat("zh-CN", { style: "currency", currency: "CNY" });
const initialHint = results.textContent.trim();
const selectedKey = "commercepilot.selectedConversation";
let busy = false;
let currentId = null;
let conversations = [];
let retry = null;

function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function setMode(value) {
  const labels = { demo: "本地演示", model: "模型已配置", error: "连接异常" };
  mode.dataset.state = value;
  mode.replaceChildren(element("span"), document.createTextNode(labels[value] || "连接中"));
}

function addMessage(kind, text, answer = null) {
  welcome.hidden = true;
  const item = element("div", "", `message ${kind}`);
  const speaker = kind === "user" ? "你" : "采购助手";
  item.append(element("span", speaker, "speaker"), element("p", text, "bubble"));
  if (answer?.products.length) {
    const link = element("a", "查看本次商品结果 ↓", "message-link");
    link.href = "#results-title";
    link.addEventListener("click", () => renderResults(answer));
    item.append(link);
  }
  messages.append(item);
  messages.scrollTop = messages.scrollHeight;
  return item;
}

function showEmpty(text) {
  results.replaceChildren(element("p", text, "empty"));
  count.textContent = "0";
}

function renderProduct(match) {
  const product = match.product;
  const title = element("div");
  title.append(element("span", product.sku, "sku"), element("h3", product.name));
  const priceLabel = match.reference_price_cents === null
    ? "暂无" : currency.format(match.reference_price_cents / 100);
  const price = element("p", priceLabel, "price");
  price.append(element("small", "模拟目录参考价"));
  const header = element("div", "", "result-header");
  header.append(title, price);

  const specs = element("ul", "", "specs");
  for (const text of [
    `内存 ${product.ram_gb} GB`,
    product.vram_gb ? `显存 ${product.vram_gb} GB` : "无独立显存",
    product.cuda ? "支持 CUDA" : "不支持 CUDA",
    `CPU ${product.cpu}`,
    product.gpu,
  ]) {
    specs.append(element("li", text));
  }
  const card = element("article", "", "result");
  card.append(header, specs, element("p", product.description, "description"));
  return card;
}

function renderResults(answer) {
  if (answer.products.length) {
    results.replaceChildren(...answer.products.map(renderProduct));
    results.scrollTop = 0;
    count.textContent = String(answer.products.length);
  } else {
    showEmpty(answer.tool ? "没有匹配的商品。" : "补充查询条件后，这里会显示商品结果。");
  }
}

function renderAnswer(answer) {
  const missing = answer.missing_skus.length
    ? `\n未匹配型号：${answer.missing_skus.join("、")}。` : "";
  addMessage("assistant", answer.answer + missing, answer);
  renderResults(answer);
}

async function requestJson(url, options = {}) {
  const response = await fetch(url, { ...options, signal: AbortSignal.timeout(18000) });
  if (response.status === 204) return null;
  const body = await response.json();
  if (response.ok) return body;
  const error = new Error(typeof body.detail === "string" ? body.detail : "提交失败，请检查后重试。");
  error.status = response.status;
  throw error;
}

function errorMessage(error) {
  if (error instanceof TypeError) return "无法连接服务，请稍后重试。";
  if (error.name === "TimeoutError") return "请求超时，请稍后重试。";
  return error.message;
}

function rememberSelection(id) {
  currentId = id;
  if (id) sessionStorage.setItem(selectedKey, id);
  else sessionStorage.removeItem(selectedKey);
}

function setBusy(value) {
  busy = value;
  for (const control of [send, reset, ...examples, ...historyList.querySelectorAll("button")]) {
    control.disabled = value;
  }
}

function renderHistory(error = "") {
  historyNotice.textContent = error || (conversations.length ? "" : "还没有保存的查询。");
  historyList.replaceChildren(...conversations.map(conversation => {
    const row = element("li", "", "history-row");
    row.dataset.active = String(conversation.id === currentId);
    const open = element("button", conversation.title, "history-open");
    open.type = "button";
    open.title = conversation.title;
    open.disabled = busy;
    if (conversation.id === currentId) open.setAttribute("aria-current", "true");
    open.addEventListener("click", () => openHistory(conversation.id));
    const remove = element("button", "×", "history-delete");
    remove.type = "button";
    remove.disabled = busy;
    remove.title = "删除查询";
    remove.setAttribute("aria-label", `删除查询：${conversation.title}`);
    remove.addEventListener("click", () => deleteHistory(conversation));
    row.append(open, remove);
    return row;
  }));
}

function showConversation(conversation = null) {
  rememberSelection(conversation?.id ?? null);
  retry = null;
  messages.replaceChildren(welcome);
  welcome.hidden = false;
  input.value = "";
  showEmpty(initialHint);
  for (const turn of conversation?.turns ?? []) {
    addMessage("user", turn.question);
    renderAnswer(turn.answer);
  }
  renderHistory();
}

async function openHistory(id) {
  if (busy || id === currentId) return;
  setBusy(true);
  try {
    showConversation(await requestJson(`/conversations/${id}`));
  } catch (error) {
    if (error.status === 404) conversations = conversations.filter(item => item.id !== id);
    renderHistory(errorMessage(error));
  } finally {
    setBusy(false);
  }
}

async function deleteHistory(conversation) {
  if (busy || !window.confirm(`删除「${conversation.title}」及其中的查询记录？`)) return;
  setBusy(true);
  try {
    await requestJson(`/conversations/${conversation.id}`, { method: "DELETE" })
      .catch(error => { if (error.status !== 404) throw error; });
    conversations = conversations.filter(item => item.id !== conversation.id);
    if (currentId === conversation.id) showConversation();
    else renderHistory();
  } catch (error) {
    renderHistory(errorMessage(error));
  } finally {
    setBusy(false);
  }
}

async function ask(value) {
  const message = value.trim();
  if (!message || busy) return;
  setBusy(true);
  if (retry?.message !== message || retry.conversation_id !== currentId) {
    retry = { message, conversation_id: currentId, request_id: crypto.randomUUID() };
  }
  input.value = "";
  const prompt = addMessage("user", message);
  const pending = addMessage("assistant", "正在查询商品目录…");
  showEmpty("正在查询…");
  results.setAttribute("aria-busy", "true");
  try {
    const saved = await requestJson("/conversations/ask", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(retry),
    });
    retry = null;
    setMode(saved.turn.answer.mode);
    rememberSelection(saved.conversation.id);
    conversations = [saved.conversation, ...conversations.filter(item => item.id !== currentId)];
    renderHistory();
    pending.remove();
    renderAnswer(saved.turn.answer);
  } catch (error) {
    if (error.status === 404) {
      conversations = conversations.filter(item => item.id !== currentId);
      showConversation();
    }
    prompt.remove();
    pending.remove();
    addMessage("error", errorMessage(error));
    showEmpty("查询失败。");
    if (!input.value) input.value = message;
  } finally {
    setBusy(false);
    results.removeAttribute("aria-busy");
  }
}

form.addEventListener("submit", event => {
  event.preventDefault();
  ask(input.value);
});

input.addEventListener("keydown", event => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing && event.keyCode !== 229) {
    event.preventDefault();
    form.requestSubmit();
  }
});

for (const example of examples) {
  example.addEventListener("click", () => ask(example.dataset.question));
}

reset.addEventListener("click", () => {
  showConversation();
  input.focus();
});

setBusy(true);
await Promise.all([
  requestJson("/agent/status").then(data => setMode(data.mode)).catch(() => setMode("error")),
  (async () => {
    try {
      conversations = await requestJson("/conversations");
      const selected = sessionStorage.getItem(selectedKey);
      if (conversations.some(item => item.id === selected)) {
        showConversation(await requestJson(`/conversations/${selected}`));
      } else {
        rememberSelection(null);
        renderHistory();
      }
    } catch (error) {
      renderHistory(errorMessage(error));
    }
  })(),
]);
setBusy(false);
