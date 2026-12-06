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
const currency = new Intl.NumberFormat("zh-CN", { style: "currency", currency: "CNY" });
const initialHint = results.textContent.trim();
let busy = false;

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

function addMessage(kind, text, showResults = false) {
  welcome.hidden = true;
  const item = element("div", "", `message ${kind}`);
  const speaker = kind === "user" ? "你" : "采购助手";
  item.append(element("span", speaker, "speaker"), element("p", text, "bubble"));
  if (showResults) {
    const link = element("a", "查看本次商品结果 ↓", "message-link");
    link.href = "#results-title";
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

async function ask(value) {
  const message = value.trim();
  if (!message || busy) return;
  busy = true;
  for (const control of [send, reset, ...examples]) control.disabled = true;
  for (const link of messages.querySelectorAll(".message-link")) link.remove();
  input.value = "";
  addMessage("user", message);
  const pending = addMessage("assistant", "正在查询商品目录…");
  showEmpty("正在查询…");
  results.setAttribute("aria-busy", "true");
  try {
    const response = await fetch("/agent/ask", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message }),
      signal: AbortSignal.timeout(18000),
    });
    const data = await response.json();
    if (!response.ok) {
      throw new Error(typeof data.detail === "string" ? data.detail : "提交失败，请检查问题后重试。");
    }
    setMode(data.mode);
    pending.remove();
    const missing = data.missing_skus.length
      ? `\n未匹配型号：${data.missing_skus.join("、")}。` : "";
    addMessage("assistant", data.answer + missing, data.products.length > 0);
    if (data.products.length) {
      results.replaceChildren(...data.products.map(renderProduct));
      results.scrollTop = 0;
      count.textContent = String(data.products.length);
    } else {
      showEmpty(data.tool ? "没有匹配的商品。" : "补充查询条件后，这里会显示商品结果。");
    }
  } catch (error) {
    pending.remove();
    const text = error instanceof TypeError ? "无法连接服务，请稍后重试。"
      : error.name === "TimeoutError" ? "查询超时，请稍后重试。" : error.message;
    addMessage("error", text);
    showEmpty("查询失败。");
    if (!input.value) input.value = message;
  } finally {
    busy = false;
    for (const control of [send, reset, ...examples]) control.disabled = false;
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
  messages.replaceChildren(welcome);
  welcome.hidden = false;
  input.value = "";
  showEmpty(initialHint);
  input.focus();
});

try {
  const response = await fetch("/agent/status", { signal: AbortSignal.timeout(5000) });
  if (!response.ok) throw new Error();
  setMode((await response.json()).mode);
} catch {
  if (!mode.dataset.state) setMode("error");
}
