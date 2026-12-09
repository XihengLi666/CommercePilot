const labels = {
  ok: "成功", feasible: "有可行方案", draft: "草稿", awaiting_confirmation: "待确认",
  needs_input: "待补充", infeasible: "不可行", no_feasible_found: "未找到可行方案",
  passed: "通过", failed: "失败", error: "错误", timeout: "超时", skipped: "跳过",
  evaluator_error: "评分异常", completed: "已完成", running: "运行中", interrupted: "已中断",
  new: "待审阅", reviewed: "已审阅", regression_added: "已纳入回归", fixed: "已修复",
  verified: "已验证", rejected: "已驳回", "local-demo": "本地演示", "offline-demo": "离线演示",
};
const stateLabel = value => labels[value] ?? value ?? "—";
const passRate = value => value == null ? "—" : new Intl.NumberFormat("zh-CN", {
  style: "percent", maximumFractionDigits: 1,
}).format(value);
const localTime = new Intl.DateTimeFormat("zh-CN", {
  timeZone: "Asia/Shanghai", dateStyle: "short", timeStyle: "short",
});
const dateLabel = time => time ? localTime.format(new Date(time)) : "—";
const dataset = item => item.split + ":v" + item.version;
const asText = value => value == null ? "—" : typeof value === "string"
  ? value : JSON.stringify(value, null, 2);
const compact = value => value ? value.slice(0, 8) : "—";
const $ = selector => document.querySelector(selector);

export function initQuality({ request, sessionRequest, node, notice, num, show }) {
  const pageSize = 20;
  let tab = "runs";
  let offset = 0;
  let runsVersion = 0;
  let runDetailVersion = 0;
  let evalVersion = 0;
  let reportVersion = 0;
  let evalRuns = [];

  function button(label, action, className = "run-link") {
    const el = node("button", label, className);
    el.type = "button";
    el.addEventListener("click", action);
    return el;
  }

  function badge(value) {
    const el = node("span", stateLabel(value), "quality-badge");
    if (["error", "failed", "timeout", "evaluator_error", "infeasible"].includes(value)) {
      el.dataset.tone = "error";
    } else if (["ok", "passed", "verified", "feasible"].includes(value)) {
      el.dataset.tone = "good";
    }
    return el;
  }

  function table(headings, rows) {
    const result = node("table", "", "quality-table");
    const head = result.createTHead().insertRow();
    for (const heading of headings) {
      const th = node("th", heading);
      th.scope = "col";
      head.append(th);
    }
    const body = result.createTBody();
    for (const cells of rows) {
      const row = body.insertRow();
      for (const cell of cells) row.insertCell().append(cell instanceof Node ? cell : asText(cell));
    }
    return result;
  }

  function statGrid(items) {
    const summary = node("dl", "", "quality-stats");
    for (const [label, value] of items) {
      const item = node("div");
      item.append(node("dt", label), node("dd", value));
      summary.append(item);
    }
    return summary;
  }

  function metadata(items) {
    const list = node("dl", "", "quality-meta");
    for (const [label, value] of items) {
      list.append(node("dt", label), node("dd", asText(value)));
    }
    return list;
  }

  function tableBox(content) {
    const box = node("div", "", "table-scroll");
    box.append(content);
    return box;
  }

  function reveal(panel, ...children) {
    panel.replaceChildren(...children);
    panel.hidden = false;
  }

  function detailHeading(title, extra) {
    const header = node("header", "", "panel-header quality-heading");
    header.append(node("h2", title));
    if (extra) header.append(extra);
    return header;
  }

  async function loadRuns() {
    const version = ++runsVersion;
    const status = $("#run-list-status");
    const query = new URLSearchParams({ limit: pageSize + 1, offset });
    for (const [field, value] of new FormData($("#run-filters"))) {
      if (value.trim()) query.set(field, value.trim());
    }
    notice(status, "正在读取运行…");
    $("#run-list").replaceChildren();
    $("#run-pages").hidden = true;
    $("#quality-ask").hidden = true;
    try {
      const { runs } = await sessionRequest("/runs?" + query);
      if (version !== runsVersion) return;
      const visible = runs.slice(0, pageSize);
      notice(status, visible.length ? "第 " + (offset / pageSize + 1) + " 页" :
        "当前筛选下暂无运行。可在运营问答发送一条问题。");
      $("#quality-ask").hidden = visible.length > 0;
      const headers = ["问题 / 运行", "状态", "模型", "Agent 模式", "时间"];
      if (visible.length) {
        $("#run-list").append(table(headers, visible.map(run => [
          button(run.question || run.tool || compact(run.run_id), () => openRun(run.run_id)),
          badge(run.status), stateLabel(run.model), run.agent_variant, dateLabel(run.created_at),
        ])));
      }
      $("#run-pages").hidden = !(offset || runs.length > pageSize);
      $("#run-prev").disabled = offset === 0;
      $("#run-next").disabled = runs.length <= pageSize;
    } catch (error) {
      if (version === runsVersion) notice(status, error.message || "读取失败。", true);
    }
  }

  function feedbackForm(runId, entries) {
    const section = node("section", "", "quality-block");
    section.append(node("h3", "运行反馈"));
    const history = node("ul", "", "quality-list");
    function renderFeedback(items) {
      history.replaceChildren(...items.map(entry =>
        node("li", entry.rating + " / 5 · " + (entry.note || "无备注") + " · " + dateLabel(entry.created_at))));
      history.hidden = items.length === 0;
    }
    renderFeedback(entries);
    const form = node("form", "", "quality-feedback");
    const scoreLabel = node("label", "评分");
    const score = node("select");
    for (const number of [5, 4, 3, 2, 1]) score.add(new Option(number + " 分", number));
    scoreLabel.append(score);
    const noteLabel = node("label", "反馈备注");
    const note = node("textarea");
    note.rows = 2;
    note.maxLength = 500;
    note.placeholder = "记录你看到的问题或正确的结果";
    noteLabel.append(note);
    const submit = node("button", "提交反馈", "primary");
    const status = node("p", "", "quiet");
    status.setAttribute("role", "status");
    form.append(scoreLabel, noteLabel, submit, status);
    form.addEventListener("submit", async event => {
      event.preventDefault();
      submit.disabled = true;
      try {
        await sessionRequest("/runs/" + runId + "/feedback", {
          rating: Number(score.value), note: note.value,
        });
        note.value = "";
        notice(status, "反馈已保存。");
        try {
          const { feedback } = await sessionRequest("/runs/" + runId + "/feedback");
          renderFeedback(feedback);
        } catch {
          notice(status, "反馈已保存，刷新详情可查看。");
        }
      } catch (error) {
        notice(status, error.message || "保存失败。", true);
      } finally {
        submit.disabled = false;
      }
    });
    section.append(form, history);
    return section;
  }

  function runReports(runId, detail) {
    const reports = node("section", "", "quality-block");
    reports.append(node("h3", "研究报告"));
    if (detail.specialist_reports && Object.keys(detail.specialist_reports).length) {
      for (const [name, report] of Object.entries(detail.specialist_reports)) {
        const card = node("details");
        card.append(node("summary", name + " · " + stateLabel(report.status)),
          node("pre", asText(report.findings || report)));
        reports.append(card);
      }
    }
    if (detail.report_refs?.length) {
      const load = button("读取完整报告", async () => {
        load.disabled = true;
        try {
          const items = await sessionRequest("/runs/" + runId + "/reports");
          const formatted = items.map(item => {
            const card = node("details");
            card.append(node("summary", item.domain + " · " + item.action), node("pre", asText(item.report)));
            return card;
          });
          load.replaceWith(...formatted);
        } catch (error) {
          load.textContent = error.message || "读取失败，重试";
          load.disabled = false;
        }
      }, "secondary");
      reports.append(load);
    }
    return reports;
  }

  async function openRun(runId) {
    const version = ++runDetailVersion;
    const panel = $("#run-detail");
    reveal(panel, node("p", "正在读取运行详情…", "quiet"));
    panel.focus();
    try {
      const path = "/runs/" + runId;
      const [run, history] = await Promise.all([
        sessionRequest(path), sessionRequest(path + "/feedback"),
      ]);
      if (version !== runDetailVersion) return;
      const usage = run.turn_usage || run.model_usage;
      const children = [
        detailHeading(run.question || "运行详情", badge(run.status)),
        node("p", run.message || "—", "quality-answer"),
        metadata([
          ["运行 ID", run.run_id], ["快照", run.snapshot_id], ["模型", stateLabel(run.model)],
          ["Agent 模式", run.agent_variant], ["Trace ID", run.trace_id],
          ["Token 用量", usage ? num(usage.total_tokens) : null],
          ["缺少用量回执", usage?.unreported_calls ? num(usage.unreported_calls) : null],
        ]),
        node("h3", "工具轨迹"),
      ];
      const spans = run.tool_spans || [];
      children.push(spans.length ? tableBox(table(["工具", "状态", "查询 ID", "耗时"], spans.map(span => [
        span.tool || span.name, badge(span.status), span.query_id || span.result?.query_id,
        span.duration_ms == null ? "—" : num(span.duration_ms) + " ms",
      ]))) : node("p", "该运行没有已记录的工具调用。", "quiet"));
      if (run.report_refs?.length || Object.keys(run.specialist_reports || {}).length) {
        children.push(runReports(runId, run));
      }
      children.push(feedbackForm(runId, history.feedback));
      reveal(panel, ...children);
    } catch (error) {
      if (version === runDetailVersion) reveal(panel, node("p", error.message, "quiet"));
    }
  }

  function renderEvalRuns() {
    const selected = new FormData($("#eval-filters"));
    const rows = evalRuns.filter(run =>
      (!selected.get("dataset") || selected.get("dataset") === dataset(run)) &&
      (!selected.get("variant") || selected.get("variant") === run.agent_variant));
    const status = $("#eval-list-status");
    notice(status, rows.length ? rows.length + " 次评测" : "当前筛选下暂无评测。可通过 CLI 运行后刷新。");
    $("#eval-list").replaceChildren();
    if (!rows.length) return;
    $("#eval-list").append(table(
      ["数据集 / 运行", "模式与模型", "状态", "通过率", "硬约束失败", "时间"],
      rows.map(run => [
        button(dataset(run) + " · " + compact(run.eval_run_id), () => openReport(run.eval_run_id)),
        run.agent_variant + " · " + stateLabel(run.model), badge(run.status),
        passRate(run.summary?.success_rate), run.summary?.hard_failures, dateLabel(run.started_at),
      ]),
    ));
  }

  function renderBadCases(items) {
    const section = $("#bad-cases");
    section.hidden = !items.length;
    section.replaceChildren(detailHeading("Bad Case 回归记录"));
    for (const item of items) {
      const card = node("article", "", "quality-case");
      card.append(detailHeading(item.description, badge(item.status)), metadata([
        ["分类", item.category], ["原因", item.root_cause],
        ["回归用例", item.regression_case_id], ["修复提交", item.fix_commit],
      ]));
      const actions = node("div", "", "quality-actions");
      if (item.failed_eval_run_id) actions.append(button("查看失败评测", () =>
        openReport(item.failed_eval_run_id, item.failed_result_id), "secondary"));
      if (item.verified_eval_run_id) actions.append(button("查看通过的回归", () =>
        openReport(item.verified_eval_run_id, item.verified_result_id), "secondary"));
      card.append(actions);
      section.append(card);
    }
  }

  async function loadEvaluations() {
    const version = ++evalVersion;
    const status = $("#eval-list-status");
    notice(status, "正在读取评测…");
    try {
      const data = await request("/quality/evaluations");
      if (version !== evalVersion) return;
      const select = $("#eval-filters").elements.dataset;
      const previous = select.value;
      select.replaceChildren(new Option("全部数据集", ""), ...data.datasets.map(row =>
        new Option(dataset(row), dataset(row))));
      if ([...select.options].some(option => option.value === previous)) select.value = previous;
      $("#eval-datasets").replaceChildren(...data.datasets.map(row =>
        node("span", dataset(row) + " · " + num(row.case_count) + " 题", "quality-badge")));
      evalRuns = data.runs;
      renderEvalRuns();
      renderBadCases(data.bad_cases);
    } catch (error) {
      if (version !== evalVersion) return;
      evalRuns = [];
      $("#eval-list").replaceChildren();
      $("#eval-datasets").replaceChildren();
      $("#bad-cases").hidden = true;
      notice(status, error.message || "读取失败。", true);
    }
  }

  function traceControls(trial) {
    const box = node("section", "", "quality-block");
    const actions = node("div", "", "quality-actions");
    const detail = node("div");
    let version = 0;
    async function load(source, offset = 0) {
      const current = ++version;
      const base = "/quality/evaluation-results/" + trial.result_id + "/trace";
      detail.replaceChildren(node("p", "正在读取 Trace…", "quiet"));
      try {
        const trace = await request(base + "?" + new URLSearchParams({ source, offset }));
        if (current !== version) return;
        const events = trace.events.map(event => {
          const disclosure = node("details");
          disclosure.append(node("summary", event.event_type + " · " + dateLabel(event.recorded_at)),
            node("pre", asText(event.payload)));
          return [
            disclosure, event.span_id || "—", event.parent_span_id || "—",
            event.duration_ms == null ? "—" : num(event.duration_ms) + " ms",
          ];
        });
        detail.replaceChildren(
          metadata([["Trace ID", trace.run.run_id], ["快照", trace.run.snapshot_id]]),
          tableBox(table(["执行事件", "Span", "父 Span", "耗时"], events)),
        );
        const pages = node("div", "", "quality-actions");
        if (offset) pages.append(button("上一页事件", () => load(source, offset - 50), "secondary"));
        if (events.length === 50) pages.append(button("下一页事件", () => load(source, offset + 50), "secondary"));
        detail.append(pages);
      } catch (error) {
        if (current === version) detail.replaceChildren(node("p", error.message, "quiet"));
      }
    }
    if (trial.trace_id) actions.append(button("查看工作流 Trace", () => load("workflow"), "secondary"));
    if (trial.agent_trace_id) actions.append(button("查看 Agent Trace", () => load("agent"), "secondary"));
    if (!actions.childElementCount) return node("p", "该用例没有运行轨迹。", "quiet");
    box.append(actions, detail);
    return box;
  }

  function renderTrial(container, trial, input) {
    const children = [detailHeading(trial.case_id + " · 第 " + trial.trial + " 次", badge(trial.status))];
    if (input?.turns?.length) {
      const prompts = node("ol", "", "quality-list");
      for (const turn of input.turns) prompts.append(node("li", turn.message || asText(turn.revision)));
      children.push(prompts);
    }
    if (input?.retrieval_query) children.push(node("p", input.retrieval_query, "quality-answer"));
    if (trial.error_type) children.push(node("p", "错误类型 " + trial.error_type, "quiet"));
    if (trial.metrics?.length) {
      children.push(tableBox(table(["核对项", "期望", "实际", "结果"], trial.metrics.map(metric => [
        metric.name + (metric.hard ? " · 硬约束" : ""),
        node("pre", asText(metric.expected)), node("pre", asText(metric.actual)),
        badge(metric.passed ? "passed" : "failed"),
      ]))));
    }
    children.push(traceControls(trial));
    reveal(container, ...children);
    container.focus();
  }

  async function openReport(runId, resultId) {
    const version = ++reportVersion;
    const panel = $("#eval-detail");
    reveal(panel, node("p", "正在读取逐题结果…", "quiet"));
    panel.focus();
    try {
      const report = await request("/quality/evaluations/" + runId);
      if (version !== reportVersion) return;
      const counts = report.summary || {};
      const summary = statGrid([
        ["通过率", passRate(counts.success_rate)], ["覆盖率", passRate(counts.coverage)],
        ["硬约束失败", num(counts.hard_failures)],
        ["已执行 / 计划", num(counts.executed) + " / " + num(counts.scheduled)],
      ]);
      const filterLabel = node("label", "用例结果");
      const filter = node("select");
      for (const code of ["", "passed", "failed", "error", "timeout", "evaluator_error", "skipped"]) {
        filter.add(new Option(code ? stateLabel(code) : "全部结果", code));
      }
      filterLabel.append(filter);
      const results = node("div");
      const trialPanel = node("section", "", "quality-block");
      trialPanel.tabIndex = -1;
      trialPanel.hidden = true;
      function listTrials() {
        const trials = report.trials.filter(trial => !filter.value || trial.status === filter.value);
        results.replaceChildren(trials.length ? tableBox(table(
          ["用例", "试验", "结果", "失败项 / 原因", "耗时"],
          trials.map(trial => [
            button(trial.case_id, () => renderTrial(trialPanel, trial, report.inputs[trial.case_id])),
            trial.trial, badge(trial.status),
            trial.metrics?.filter(metric => !metric.passed).map(metric => metric.name).join("、") ||
              trial.error_type || "—",
            trial.duration_ms == null ? "—" : num(Math.round(trial.duration_ms)) + " ms",
          ]),
        )) : node("p", "当前筛选下没有用例。", "quiet"));
      }
      filter.addEventListener("change", () => {
        trialPanel.hidden = true;
        listTrials();
      });
      listTrials();
      reveal(panel, detailHeading(dataset(report) + " · " + report.config.agent_variant, badge(report.status)),
        summary, metadata([
          ["模型", stateLabel(report.config.model_id)], ["快照", report.config.snapshot_id],
          ["代码版本", report.config.git_commit], ["数据集摘要", report.dataset_hash],
          ["运行 ID", report.eval_run_id],
        ]), filterLabel, results, trialPanel);
      const trial = report.trials.find(entry => entry.result_id === resultId);
      if (trial) renderTrial(trialPanel, trial, report.inputs[trial.case_id]);
    } catch (error) {
      if (version === reportVersion) reveal(panel, node("p", error.message, "quiet"));
    }
  }

  function selectTab(name) {
    tab = name;
    for (const control of document.querySelectorAll("[data-quality]")) {
      control.setAttribute("aria-pressed", String(control.dataset.quality === tab));
    }
    $("#quality-runs").hidden = tab !== "runs";
    $("#quality-eval").hidden = tab !== "eval";
    if (tab === "runs") {
      loadRuns();
    } else {
      loadEvaluations();
    }
  }

  for (const control of document.querySelectorAll("[data-quality]")) {
    control.addEventListener("click", () => selectTab(control.dataset.quality));
  }
  $("#refresh-runs").addEventListener("click", loadRuns);
  $("#refresh-evals").addEventListener("click", loadEvaluations);
  $("#quality-ask").addEventListener("click", () => show("assistant"));
  $("#run-filters").addEventListener("submit", event => {
    event.preventDefault();
    offset = 0;
    loadRuns();
  });
  $("#run-prev").addEventListener("click", () => { offset -= pageSize; loadRuns(); });
  $("#run-next").addEventListener("click", () => { offset += pageSize; loadRuns(); });
  $("#eval-filters").addEventListener("change", renderEvalRuns);
  $("#eval-filters").addEventListener("submit", event => event.preventDefault());
  request("/operations/status").then(status => {
    $("#quality-models").replaceChildren(...Object.keys(status.model_usage).map(name =>
      new Option(stateLabel(name), name)));
  }).catch(() => { /* Model IDs may still be entered directly. */ });
  return runId => {
    selectTab(runId ? "runs" : tab);
    if (runId) openRun(runId);
  };
}
