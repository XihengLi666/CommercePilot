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

async function request(path, body, headers = {}) {
  const options = { signal: AbortSignal.timeout(20000), headers };
  if (body) {
    options.method = "POST";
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

async function sessionRequest(path, body) {
  const token = await sessionToken();
  const send = value => request(path, body, { Authorization: "Bearer " + value });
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
  if (view === "assistant") refreshModelStatus();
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

function summarizeMetrics(data) {
  const scope = data.scope;
  const subject = scope.sku || labels[scope.category] || "全部类目";
  const total = data.totals;
  const policy = data.policy;
  const line = subject + "在最近 " + scope.days + " 天成交 " + num(total.units) + " 件，销售额 "
    + money(total.revenue_cents) + "，毛利率 " + percentage(total.margin_bps) + "。";
  const stock = "可售库存 " + num(total.available_qty) + " 件，销量环比 "
    + percentage(total.sales_change_bps) + "，转化率 " + percentage(total.conversion_bps) + "。";
  const notes = [line, stock];
  if (scope.sku && data.skus.length) {
    const sku = data.skus[0];
    notes.push("有效可比竞品 " + sku.comparable_quotes + " 家，最低报价 "
      + money(sku.lowest_price_cents) + "，价格指数 " + percentage(sku.price_index_bps) + "。");
  }
  notes.push(policy ? "当前政策要求单品毛利率至少 " + percentage(policy.sku_min_margin_bps)
    + "，最长 " + policy.max_campaign_days + " 天。" : "快照内没有可用的促销政策。");
  return notes.join("\n");
}

function promotionMessage(data) {
  if (data.status === "needs_review") return "活动期间缺少适用的结构化政策，需要人工复核。";
  if (data.status === "no_eligible_items") return "当前条件下没有符合规则的可促销商品。";
  return "得到 " + data.items.length + " 个 SKU 的直降草稿，最大补贴 "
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
const examples = [...document.querySelectorAll(".example")];
const modelSelect = $("#model-select");
const modelLabel = name => name === "local-demo" ? "本地演示（离线）" : name;
let modelUsage = {};
let statusRequest = 0;
function campaignMessage(reply) {
  const profiles = { growth: "增长", balanced: "均衡", profit: "利润" };
  const lines = [reply.message];
  for (const [key, strategy] of Object.entries(reply.data.strategies || {})) {
    if (strategy.status !== "feasible") continue;
    const base = strategy.scenarios.find(scenario => scenario.scenario_id === "base");
    lines.push(`${profiles[key]} · 基准销售额 ${money(base.revenue_cents)}，毛利率 ${percentage(base.margin_bps)}，最大补贴 ${money(strategy.max_subsidy_cents)}`);
  }
  return lines.join("\n");
}

function reviewMessage(reply) {
  const revenue = reply.data.comparisons?.revenue_cents;
  if (!revenue) return reply.message;
  return `${reply.message}\n计划销售额 ${money(revenue.planned)}，模拟执行 ${money(revenue.simulated_actual)}，差额 ${money(revenue.delta)}。`;
}

async function ask(question) {
  if (!question.trim() || askForm.querySelector("button").disabled) return;
  const buttons = [askForm.querySelector("button"), ...examples];
  const messages = $("#messages");
  const pending = node("p", "正在读取快照…", "message assistant");
  const model = modelSelect.value;
  for (const button of buttons) button.disabled = true;
  modelSelect.disabled = true;
  $("#question").value = "";
  messages.append(node("p", question, "message user"), pending);
  messages.scrollTop = messages.scrollHeight;
  try {
    const reply = await sessionRequest("/operations/ask", { message: question, model: model || undefined });
    let answer = reply.message;
    if (reply.tool === "get_operating_metrics") answer = summarizeMetrics(reply.data);
    if (reply.tool === "plan_campaign") answer = campaignMessage(reply);
    if (reply.tool === "review_campaign") answer = reviewMessage(reply);
    if (reply.tool === "draft_direct_discount") {
      answer = promotionMessage(reply.data);
      if (reply.defaults.length) answer += "\n" + reply.defaults.join("；") + "。";
      renderPromotion(reply.data);
      const open = node("button", "查看试算结果", "secondary");
      open.type = "button";
      open.addEventListener("click", () => show("promotion"));
      messages.append(node("p", answer, "message assistant"), open);
    } else {
      if (reply.defaults?.length) answer += "\n" + reply.defaults.join("；") + "。";
      messages.append(node("p", answer, "message assistant"));
    }
    if (reply.run_id) {
      const record = node("button", "查看本次运行与反馈", "run-link");
      record.type = "button";
      record.addEventListener("click", () => show("quality", reply.run_id));
      messages.append(record);
    }
  } catch (error) {
    messages.append(node("p", error.message || "查询失败。", "message error"));
  } finally {
    pending.remove();
    for (const button of buttons) button.disabled = false;
    modelSelect.disabled = !modelSelect.value;
    messages.scrollTop = messages.scrollHeight;
    refreshModelStatus();
  }
}
askForm.addEventListener("submit", event => {
  event.preventDefault();
  ask($("#question").value);
});
for (const example of examples) example.addEventListener("click", () => ask(example.textContent));

function renderModelUsage() {
  const usage = modelUsage[modelSelect.value];
  if (!usage) return;
  $("#model-usage").textContent = num(usage.total_tokens) + " tokens";
  const missing = usage.unreported_calls ? " · " + num(usage.unreported_calls) + " 次缺少用量回执" : "";
  $("#model-usage-details").textContent = "输入 " + num(usage.input_tokens) + " · 输出 "
    + num(usage.output_tokens) + missing + " · 自服务启动";
}
modelSelect.addEventListener("change", renderModelUsage);

async function refreshModelStatus() {
  const current = ++statusRequest;
  try {
    const { model, model_usage } = await request("/operations/status");
    if (current !== statusRequest) return;
    modelUsage = model_usage;
    const names = Object.keys(modelUsage);
    const selected = names.includes(modelSelect.value) ? modelSelect.value : model;
    modelSelect.replaceChildren(...names.map(name => new Option(modelLabel(name), name)));
    modelSelect.value = selected;
    modelSelect.disabled = askForm.querySelector("button").disabled;
    renderModelUsage();
  } catch {
    if (current !== statusRequest) return;
    modelUsage = {};
    $("#model-usage").textContent = "暂时无法读取";
    $("#model-usage-details").textContent = "";
  }
}

loadOverview();
