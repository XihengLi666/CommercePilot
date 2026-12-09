const $ = selector => document.querySelector(selector);
const labels = { laptop: "笔记本", monitor: "显示器", phone: "手机", keyboard: "键盘" };
const titles = { overview: "经营总览", assistant: "运营问答", promotion: "直降试算", quality: "质量与评测" };
const integer = new Intl.NumberFormat("zh-CN");
const yuan = new Intl.NumberFormat("zh-CN", { style: "currency", currency: "CNY" });
const num = value => value == null ? "未知" : integer.format(value);
const money = cents => cents == null ? "未知" : yuan.format(cents / 100);
const percentage = bps => bps == null ? "未知" : (bps / 100).toFixed(2) + "%";
const days = tenths => tenths == null ? "未知" : (tenths / 10).toFixed(1) + " 天";
const risk = key => key === "no_sales" ? "零销量" : "积压候选";

function node(tag, content = "", className = "") {
  const el = document.createElement(tag);
  el.textContent = content;
  if (className) el.className = className;
  return el;
}

async function request(path, body, headers = {}, { method, timeout = 20000 } = {}) {
  const options = { method: method ?? (body ? "POST" : "GET"),
    signal: AbortSignal.timeout(timeout), headers };
  if (body) {
    options.headers = { ...headers, "Content-Type": "application/json" };
    options.body = JSON.stringify(body);
  }
  const response = await fetch(path, options);
  const data = await response.json();
  if (!response.ok) {
    const error = new Error(typeof data.detail === "string" ? data.detail : "请检查输入参数。");
    error.status = response.status;
    throw error;
  }
  return data;
}

const sessionKey = "commercepilot.session";
let sessionCreation;

async function sessionToken() {
  const existing = localStorage.getItem(sessionKey);
  if (existing) return existing;
  sessionCreation ??= request("/sessions", {}).then(({ token }) => {
    localStorage.setItem(sessionKey, token);
    return token;
  }).finally(() => { sessionCreation = undefined; });
  return sessionCreation;
}

async function sessionRequest(path, body, options) {
  const token = await sessionToken();
  const send = value => request(path, body, { Authorization: "Bearer " + value }, options);
  try {
    return await send(token);
  } catch (error) {
    if (error.status !== 401) throw error;
    if (localStorage.getItem(sessionKey) === token) localStorage.removeItem(sessionKey);
    return send(await sessionToken());
  }
}

let qualityModule;
async function showQuality(runId) {
  const page = $("#page-quality");
  try {
    qualityModule ??= import(page.dataset.module).then(({ initQuality }) =>
      initQuality({ request, sessionRequest, node, notice, num, show }));
    (await qualityModule)(runId);
  } catch {
    qualityModule = undefined;
    notice($("#run-list-status"), "质量与评测页面加载失败，请刷新工作台。", true);
  }
}

function notice(el, content, error = false) {
  el.textContent = content;
  el.dataset.error = String(error);
}

function show(view, runId) {
  for (const key of Object.keys(titles)) {
    $("#page-" + key).hidden = key !== view;
    $("[data-view=" + key + "]").setAttribute("aria-pressed", String(key === view));
  }
  $("#page-title").textContent = titles[view];
  if (view === "assistant") openChatPage();
  if (view === "quality") showQuality(runId);
}

for (const button of document.querySelectorAll("[data-view]")) {
  button.addEventListener("click", () => show(button.dataset.view));
}

function tile(title, value, foot = "") {
  const item = node("article", "", "kpi");
  item.append(node("span", title), node("strong", value), node("small", foot));
  return item;
}

function setSnapshot(asOf) {
  $("#snapshot-label").textContent = "快照 " + asOf;
  const start = $("#campaign-start");
  start.min = asOf;
  if (!start.value) {
    const next = new Date(asOf + "T00:00:00Z");
    next.setUTCDate(next.getUTCDate() + 1);
    start.value = next.toISOString().slice(0, 10);
  }
}

function renderOverview(data) {
  const total = data.totals;
  setSnapshot(data.as_of);
  $("#kpis").replaceChildren(
    tile("成交销量", num(total.units) + " 件", "较前期 " + percentage(total.sales_change_bps)),
    tile("成交销售额", money(total.revenue_cents), "成交订单"),
    tile("成交毛利率", percentage(total.margin_bps), "毛利 " + money(total.gross_profit_cents)),
    tile("可售库存", num(total.available_qty) + " 件", "覆盖 " + total.stock_coverage_skus + " 个 SKU"),
  );
  const series = data.series;
  const max = Math.max(1, ...series.map(row => row.units));
  $("#trend-chart").replaceChildren(...series.map(row => {
    const bar = node("div", "", "bar");
    bar.style.setProperty("--bar-height", (row.units / max * 100) + "%");
    bar.setAttribute("role", "img");
    bar.setAttribute("aria-label", row.day + " · " + row.units + " 件");
    bar.title = row.day + " · " + row.units + " 件";
    return bar;
  }));
  $("#trend-labels").replaceChildren(
    node("span", series[0].day), node("span", series.at(-1).day),
  );
  $("#trend-period").textContent = data.scope.days + " 个上海业务日 · 成交日期口径";
  const candidates = data.skus.filter(row => row.candidate);
  $("#candidate-count").textContent = String(candidates.length);
  $("#candidate-list").replaceChildren(...(candidates.length ? candidates.slice(0, 3).map(row => {
    const item = node("li");
    const label = node("span", row.title);
    label.append(node("small", "库存 " + num(row.available_qty) + " 件 · " + row.sku));
    item.append(label, node("span", risk(row.candidate), "risk"));
    return item;
  }) : [node("li", "当前筛选范围内没有积压候选。", "quiet")]));
  const rows = [...data.skus].sort((a, b) => b.units - a.units || a.sku.localeCompare(b.sku));
  $("#product-table").replaceChildren(...rows.map(row => {
    const tr = node("tr");
    const product = node("td", row.title);
    product.append(node("small", row.sku));
    tr.append(product, node("td", labels[row.category]), node("td", num(row.units)),
      node("td", percentage(row.sales_change_bps), row.sales_change_bps < 0 ? "down" : ""),
      node("td", money(row.revenue_cents)), node("td", num(row.available_qty)),
      node("td", row.candidate === "no_sales" ? "零销量" : days(row.inventory_days_tenths)));
    return tr;
  }));
  $("#table-caption").textContent = rows.length + " 个 SKU · 按本期销量排序";
}

async function loadOverview() {
  const status = $("#overview-status");
  const form = $("#analysis-filters");
  const button = form.querySelector("button");
  const params = new URLSearchParams(new FormData(form));
  if (!params.get("category")) params.delete("category");
  button.disabled = true;
  notice(status, "正在读取经营指标…");
  try {
    const data = await request("/operations/metrics?" + params.toString());
    renderOverview(data);
    notice(status, data.window.start + " 至 " + data.as_of);
  } catch (error) {
    notice(status, error.message || "经营查询失败。", true);
  } finally {
    button.disabled = false;
  }
}

$("#analysis-filters").addEventListener("submit", event => {
  event.preventDefault();
  loadOverview();
});
$("#open-promotion").addEventListener("click", () => {
  $("#promotion-category").value = $("#overview-category").value;
  show("promotion");
});

function summarizeMetrics(reply) {
  const scope = reply.metric_scope;
  const { as_of: asOf, policy, sku, candidate_skus: candidates } = reply.metric_details;
  const subject = [labels[scope.category], scope.sku].filter(Boolean).join(" · ") || "全部类目";
  const total = reply.facts;
  const notes = [
    subject + "｜截至 " + asOf + "，可售库存 " + num(total.available_qty) + " 件。",
    "近 " + scope.days + " 天成交 " + num(total.units) + " 件，销售额 "
      + money(total.revenue_cents) + "，毛利率 " + percentage(total.margin_bps) + "。",
    "销量环比 " + percentage(total.sales_change_bps) + "，转化率 "
      + percentage(total.conversion_bps) + "。",
  ];
  if (reply.question?.includes("积压")) {
    notes.push(candidates.length ? "库存关注 " + num(candidates.length) + " 个 SKU，含 "
      + candidates.slice(0, 6).join("、") + "。" : "当前范围内没有积压或零销量库存候选。");
  }
  if (sku && reply.question?.includes("竞品")) {
    notes.push("有效可比竞品 " + sku.comparable_quotes + " 家，最低报价 "
      + money(sku.lowest_price_cents) + "，价格指数 " + percentage(sku.price_index_bps) + "。");
  }
  if (policy && reply.question?.includes("政策")) {
    notes.push("当前政策要求单品毛利率至少 " + percentage(policy.sku_min_margin_bps)
      + "，最长 " + policy.max_campaign_days + " 天。");
  }
  return notes.join("\n");
}

function promotionMessage(data) {
  if (data.status === "needs_review") return "活动期间缺少适用的结构化政策，需要人工复核。";
  if (data.status === "no_eligible_items") return "当前条件下没有符合规则的可促销商品。";
  return "得到 " + (data.item_count ?? data.items.length) + " 个 SKU 的直降草稿，最大补贴 "
    + money(data.max_subsidy_cents) + "，剩余预算 " + money(data.remaining_budget_cents) + "。";
}

function renderPromotion(data) {
  const panel = $("#promotion-result");
  const summary = node("p", promotionMessage(data));
  const totals = node("div", "", "result-totals");
  totals.append(tile("全额兑换补贴", money(data.max_subsidy_cents)),
    tile("剩余预算", money(data.remaining_budget_cents)));
  panel.replaceChildren(summary, totals);
  if (data.items.length) {
    const wrap = node("div", "", "table-scroll");
    const table = node("table");
    const head = node("thead");
    const headings = node("tr");
    for (const name of ["SKU", "原价", "促销价", "优惠上限", "最大补贴"]) {
      const th = node("th", name);
      th.scope = "col";
      headings.append(th);
    }
    head.append(headings);
    const body = node("tbody");
    for (const row of data.items) {
      const tr = node("tr");
      for (const content of [row.sku, money(row.list_price_cents), money(row.promo_price_cents),
        num(row.promo_cap_qty) + " 件", money(row.max_subsidy_cents)]) {
        tr.append(node("td", content));
      }
      body.append(tr);
    }
    table.append(head, body);
    wrap.append(table);
    panel.append(wrap);
  }
  if (data.policy) {
    panel.append(node("p", "适用单品毛利下限 " + percentage(data.effective_min_sku_margin_bps)
      + " · 政策 " + data.policy.version, "quiet"));
  }
  for (const note of data.assumptions) panel.append(node("p", note, "quiet"));
}

const promo = $("#promotion-form");
promo.addEventListener("submit", async event => {
  event.preventDefault();
  const values = new FormData(promo);
  const budget = Math.round(Number(values.get("budget")) * 100);
  const button = promo.querySelector("button[type=submit]");
  const status = $("#promotion-status");
  button.disabled = true;
  notice(status, "正在试算…");
  $("#promotion-result").replaceChildren(node("p", "正在校验促销条件…", "quiet"));
  try {
    const result = await request("/operations/promotion", {
      scope: { category: values.get("category") || null },
      budget_cents: budget, campaign_start: values.get("start"),
      campaign_days: Number(values.get("duration")), discount_bps: Number(values.get("discount")),
      min_sku_margin_bps: values.get("margin") ? Math.round(Number(values.get("margin")) * 100) : null,
      excluded_skus: String(values.get("exclude")).split(/[,，\s]+/).filter(Boolean),
    });
    renderPromotion(result);
    notice(status, "数据截止 " + result.as_of);
  } catch (error) {
    notice(status, error.message || "试算失败。", true);
    $("#promotion-result").replaceChildren(node("p", "没有生成草稿。", "quiet"));
  } finally {
    button.disabled = false;
  }
});

const askForm = $("#ask-form");
const messages = $("#messages");
const questionField = $("#question");
const modelSelect = $("#model-select");
const chatStatus = $("#chat-status");
const chatKey = "commercepilot.activeThread";
const modelLabel = name => name === "local-demo" ? "本地演示（离线）" : name;
const chatTime = new Intl.DateTimeFormat("zh-CN", {
  timeZone: "Asia/Shanghai", year: "numeric", month: "2-digit", day: "2-digit",
  hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23",
});
let activeChat = { thread_id: null, turns: [] };
let chatList = [];
let hasMoreChats = false;
let chatInitialized = false;
let chatBusy = false;
let retryTurn;

function timeElement(value) {
  const time = node("time", chatTime.format(new Date(value)));
  time.dateTime = value;
  return time;
}

function chatButton(text, action, className = "run-link") {
  const button = node("button", text, className);
  button.type = "button";
  button.addEventListener("click", action);
  return button;
}

function renderChatList() {
  const list = $("#chat-list");
  list.replaceChildren();
  if (!chatList.length) list.append(node("p", "暂无历史对话。", "quiet"));
  for (const chat of chatList) {
    const button = chatButton("", () => chatAction(() => openThread(chat.thread_id)), "chat-item");
    button.setAttribute("aria-current", String(chat.thread_id === activeChat.thread_id));
    const summary = node("small");
    summary.append(timeElement(chat.last_activity), " · " + num(chat.usage.total_tokens) + " tokens");
    if (chat.usage.unreported_calls) summary.append(" · 部分用量缺失");
    button.append(node("strong", chat.title || "新对话"), summary);
    list.append(button);
  }
  $("#more-chats").hidden = !hasMoreChats;
}

function turnAnswer(turn) {
  if (turn.metric_scope) return summarizeMetrics(turn);
  if (turn.promotion_preview) {
    return [promotionMessage(turn.promotion_preview), ...(turn.defaults || [])].join("\n");
  }
  if (turn.base_scenarios) {
    const profiles = { growth: "增长", balanced: "均衡", profit: "利润" };
    return [turn.message, ...Object.entries(turn.strategies).flatMap(([key, strategy]) => {
      const base = turn.base_scenarios[key];
      if (strategy.status !== "feasible" || base?.revenue_cents == null) return [];
      return [`${profiles[key]} · 基准销售额 ${money(base.revenue_cents)}，毛利率 ${percentage(base.margin_bps)}，最大补贴 ${money(strategy.max_subsidy_cents)}`];
    })].join("\n");
  }
  if (turn.tool === "review_campaign" && turn.facts?.revenue_cents) {
    const revenue = turn.facts.revenue_cents;
    return `${turn.message}\n计划销售额 ${money(revenue.planned)}，模拟执行 ${money(revenue.simulated_actual)}，差额 ${money(revenue.delta)}。`;
  }
  return turn.message;
}

function renderTurn(turn) {
  const item = node("article", "", "chat-turn");
  const time = node("small", "", "turn-meta user-meta");
  if (turn.asked_at) time.append(timeElement(turn.asked_at));
  item.append(node("p", turn.question || "提交活动条件", "message user"), time);
  const totals = turn.turn_usage || turn.model_usage;
  const details = [modelLabel(turn.model)];
  details.push(totals ? num(totals.total_tokens) + " tokens" : "用量未记录");
  if (totals?.unreported_calls) details.push(num(totals.unreported_calls) + " 次缺少用量回执");
  item.append(node("p", turnAnswer(turn), "message assistant"),
    node("small", details.filter(Boolean).join(" · "), "turn-meta"));
  if (turn.promotion_preview && turn.artifact_ref) {
    item.append(chatButton("查看试算结果", () => chatAction(async () => {
      renderPromotion(await sessionRequest("/runs/" + turn.run_id + "/artifact"));
      show("promotion");
    })));
  }
  item.append(chatButton("查看本次运行与反馈", () => show("quality", turn.run_id)));
  return item;
}

function renderChat(scroll = "end") {
  const previousHeight = messages.scrollHeight;
  const previousTop = messages.scrollTop;
  const usage = activeChat.usage || {};
  $("#chat-title").textContent = activeChat.title || "新对话";
  $("#delete-chat").hidden = !activeChat.thread_id;
  $("#older-turns").hidden = !activeChat.has_older;
  $("#chat-examples").hidden = Boolean(activeChat.turns.length);
  $("#model-usage").textContent = num(usage.total_tokens ?? 0) + " tokens";
  const missing = usage.unreported_calls ? " · " + num(usage.unreported_calls) + " 次缺少用量回执" : "";
  $("#model-usage-details").textContent = "输入 " + num(usage.input_tokens ?? 0)
    + " · 输出 " + num(usage.output_tokens ?? 0) + missing;
  messages.replaceChildren(...activeChat.turns.map(renderTurn));
  if (!activeChat.turns.length) {
    messages.append(node("p", "可以查询经营数据、试算单品直降、规划大促或复盘模拟活动。",
      "message assistant"));
  }
  messages.scrollTop = scroll === "preserve" ? previousTop + messages.scrollHeight - previousHeight
    : messages.scrollHeight;
  renderChatList();
}

function setChatBusy(busy) {
  chatBusy = busy;
  for (const button of document.querySelectorAll("#page-assistant button")) button.disabled = busy;
  questionField.readOnly = busy;
  modelSelect.disabled = busy || !modelSelect.value;
}

async function chatAction(action) {
  if (chatBusy) return;
  setChatBusy(true);
  notice(chatStatus, "");
  try {
    await action();
  } catch (error) {
    notice(chatStatus, error.message || "对话操作失败，请重试。", true);
  } finally {
    setChatBusy(false);
  }
}

async function loadChats(append = false) {
  const offset = append ? chatList.length : 0;
  const page = await sessionRequest("/threads?offset=" + offset);
  chatList = append ? [...chatList, ...page.threads] : page.threads;
  hasMoreChats = page.has_more;
  renderChatList();
}

async function openThread(threadId) {
  const thread = await sessionRequest("/threads/" + threadId + "/turns");
  if (activeChat.thread_id !== threadId) {
    questionField.value = "";
    retryTurn = undefined;
  }
  activeChat = thread;
  localStorage.setItem(chatKey, threadId);
  renderChat();
}

function startNewChat() {
  activeChat = { thread_id: null, turns: [] };
  retryTurn = undefined;
  localStorage.removeItem(chatKey);
  questionField.value = "";
  renderChat();
}

function openChatPage() {
  if (chatInitialized) return;
  chatAction(async () => {
    const { model, model_usage: availableModels } = await request("/operations/status");
    modelSelect.replaceChildren(...Object.keys(availableModels)
      .map(name => new Option(modelLabel(name), name)));
    modelSelect.value = model;
    await loadChats();
    const saved = localStorage.getItem(chatKey);
    if (saved) {
      try {
        await openThread(saved);
      } catch (error) {
        if (error.status !== 404) throw error;
        startNewChat();
      }
    }
    if (!activeChat.thread_id && chatList.length) await openThread(chatList[0].thread_id);
    renderChat();
    chatInitialized = true;
  });
}

function ask(question) {
  const message = question.trim();
  if (!message) return;
  chatAction(async () => {
    questionField.value = message;
    if (!activeChat.thread_id) {
      const { thread_id: threadId } = await sessionRequest("/threads", {});
      activeChat.thread_id = threadId;
      localStorage.setItem(chatKey, threadId);
    }
    const model = modelSelect.value || undefined;
    if (retryTurn?.message !== message || retryTurn?.model !== model) {
      retryTurn = { message, model, message_id: crypto.randomUUID() };
    }
    notice(chatStatus, "正在处理…");
    await sessionRequest("/threads/" + activeChat.thread_id + "/messages",
      retryTurn, { timeout: 120000 });
    await openThread(activeChat.thread_id);
    retryTurn = undefined;
    questionField.value = "";
    notice(chatStatus, "");
    await loadChats();
  });
}

askForm.addEventListener("submit", event => {
  event.preventDefault();
  ask(questionField.value);
});
for (const example of document.querySelectorAll(".example")) {
  example.addEventListener("click", () => ask(example.textContent));
}
$("#new-chat").addEventListener("click", () => chatAction(() => {
  startNewChat();
  questionField.focus();
}));
$("#more-chats").addEventListener("click", () => chatAction(() => loadChats(true)));
$("#older-turns").addEventListener("click", () => chatAction(async () => {
  const page = await sessionRequest("/threads/" + activeChat.thread_id
    + "/turns?offset=" + activeChat.turns.length);
  const current = new Set(activeChat.turns.map(turn => turn.run_id));
  activeChat = { ...page, turns: [...page.turns.filter(turn => !current.has(turn.run_id)),
    ...activeChat.turns] };
  renderChat("preserve");
}));
$("#delete-chat").addEventListener("click", () => chatAction(async () => {
  if (!window.confirm("删除这条对话？待确认的草稿会同时失效。")) return;
  await sessionRequest("/threads/" + activeChat.thread_id, undefined, { method: "DELETE" });
  startNewChat();
  await loadChats();
  if (chatList.length) await openThread(chatList[0].thread_id);
}));

loadOverview();
