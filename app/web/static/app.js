const $ = (id) => document.getElementById(id);
const statusLabels = {
  normal: ["✓", "Норма"],
  attention: ["⚠", "Внимание"],
  critical: ["⛔", "Критично"],
  insufficient_data: ["○", "Недостаточно данных"],
};
const stageLabels = {
  queued: "Операция ожидает запуска…",
  collecting: "Читаем события и рассчитываем статистику…",
  analyzing: "Модель анализирует подготовленные данные…",
  saving: "Проверяем и сохраняем отчёт…",
};

async function fetchJson(url, options = {}) {
  const response = await fetch(url, options);
  let data = null;
  try { data = await response.json(); } catch { data = null; }
  if (!response.ok) {
    const detail = data?.detail;
    if (Array.isArray(detail)) throw new Error(detail.map((item) => item.msg).join("; "));
    throw new Error(typeof detail === "string" ? detail : `Ошибка HTTP ${response.status}`);
  }
  return data;
}

function jsonOptions(method, body) {
  return { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
}

function formatDate(value) {
  return new Intl.DateTimeFormat("ru-RU", { dateStyle: "short", timeStyle: "medium" }).format(new Date(value));
}

function toLocalInput(value) {
  if (!value) return "";
  const date = new Date(value);
  const local = new Date(date.getTime() - date.getTimezoneOffset() * 60000);
  return local.toISOString().slice(0, 16);
}

function showError(message) {
  $("error-banner").textContent = message;
  $("error-banner").hidden = false;
}

function clearError() {
  $("error-banner").hidden = true;
  $("error-banner").textContent = "";
}

function appendCell(row, value, className = "") {
  const cell = document.createElement("td");
  cell.textContent = String(value);
  if (className) cell.className = className;
  row.appendChild(cell);
  return cell;
}

function appendList(container, items, emptyText) {
  container.replaceChildren();
  const values = items?.length ? items : [emptyText];
  values.forEach((item) => {
    const li = document.createElement("li");
    li.textContent = item;
    container.appendChild(li);
  });
}

function renderEvidence(problem, container) {
  if (!problem.evidence?.length) return;
  const title = document.createElement("h4");
  title.textContent = "Доказательства";
  container.appendChild(title);
  problem.evidence.forEach((evidence) => {
    const item = document.createElement("div");
    item.className = "evidence";
    item.textContent = `${evidence.provider} · Event ID ${evidence.event_id} · ${evidence.count} событий · ${formatDate(evidence.first_seen)} — ${formatDate(evidence.last_seen)}`;
    container.appendChild(item);
  });
}

function renderProblemList(title, items, container) {
  if (!items?.length) return;
  const heading = document.createElement("h4");
  heading.textContent = title;
  const list = document.createElement("ul");
  items.forEach((item) => {
    const li = document.createElement("li");
    li.textContent = item;
    list.appendChild(li);
  });
  container.append(heading, list);
}

function renderProblems(problems) {
  const container = $("problems");
  container.replaceChildren();
  if (!problems?.length) {
    const empty = document.createElement("p");
    empty.className = "muted";
    empty.textContent = "Анализатор не выделил отдельных проблем.";
    container.appendChild(empty);
    return;
  }
  problems.forEach((problem) => {
    const article = document.createElement("article");
    article.className = "problem";
    const header = document.createElement("div");
    header.className = "problem__header";
    const title = document.createElement("h3");
    title.textContent = problem.title;
    const severity = document.createElement("span");
    severity.className = "severity";
    severity.textContent = `Уровень: ${problem.severity}`;
    header.append(title, severity);
    const description = document.createElement("p");
    description.textContent = problem.description;
    article.append(header, description);
    renderEvidence(problem, article);
    renderProblemList("Возможные причины", problem.possible_causes, article);
    renderProblemList("Рекомендуемые проверки", problem.recommended_checks, article);
    container.appendChild(article);
  });
}

function renderReport(report) {
  clearError();
  $("empty-report").hidden = true;
  $("report").hidden = false;
  const failed = report.execution_status === "failed";
  const [icon, label] = failed
    ? ["✕", "Ошибка выполнения"]
    : statusLabels[report.analysis.status] || ["?", report.analysis.status];
  const badge = $("overall-status");
  badge.className = `status-badge status-badge--${failed ? "critical" : report.analysis.status}`;
  badge.textContent = `${icon} ${label}`;
  $("report-meta").textContent = `Создан: ${formatDate(report.created_at)} · Период: ${formatDate(report.period_start)} — ${formatDate(report.period_end)} · ${report.analyzer.name} · ${report.analyzer.model}`;
  $("demo-notice").hidden = !report.analyzer.is_demo;
  const executionError = $("execution-error");
  executionError.hidden = !failed;
  executionError.textContent = failed
    ? `Этап: ${report.error?.stage || "неизвестно"}. Причина: ${report.error?.message || "не указана"}. Отчёт сохранён с доступными данными.`
    : "";
  $("report-summary").textContent = report.analysis.summary;
  $("stat-total").textContent = report.stats.total_events;
  $("stat-critical").textContent = report.stats.critical_count;
  $("stat-error").textContent = report.stats.error_count;
  $("stat-warning").textContent = report.stats.warning_count;

  renderProblems(report.analysis.problems);
  const groups = $("groups-body");
  groups.replaceChildren();
  report.groups.forEach((group) => {
    const row = document.createElement("tr");
    appendCell(row, group.provider);
    appendCell(row, group.event_id, "numeric");
    appendCell(row, group.level_name);
    appendCell(row, group.count, "numeric");
    appendCell(row, group.message_template);
    groups.appendChild(row);
  });
  if (!report.groups.length) {
    const row = document.createElement("tr");
    appendCell(row, "Нет групп");
    groups.appendChild(row);
  }

  const providers = $("providers-body");
  providers.replaceChildren();
  report.stats.top_providers.forEach((provider) => {
    const row = document.createElement("tr");
    appendCell(row, provider.provider);
    appendCell(row, provider.count, "numeric");
    providers.appendChild(row);
  });
  appendList($("limitations"), report.limitations, "Дополнительных ограничений нет.");
  appendList($("uncertainties"), report.analysis.uncertainties, "Анализатор не указал неопределённости.");
  window.scrollTo({ top: 0, behavior: "smooth" });
}

async function loadReport(id) {
  try {
    const report = await fetchJson(`/api/reports/${encodeURIComponent(id)}`);
    renderReport(report);
  } catch (error) { showError(error.message); }
}

async function loadHistory() {
  const container = $("history");
  try {
    const reports = await fetchJson("/api/reports");
    container.replaceChildren();
    if (!reports.length) {
      const empty = document.createElement("p");
      empty.className = "muted";
      empty.textContent = "Сохранённых отчётов пока нет.";
      container.appendChild(empty);
      return;
    }
    const seenIds = new Set();
    reports.forEach((report) => {
      if (seenIds.has(report.id)) return;
      seenIds.add(report.id);
      const link = document.createElement("a");
      link.className = "history-item";
      link.href = `/reports/${encodeURIComponent(report.id)}`;
      const stateLabel = report.execution_status === "failed"
        ? "Ошибка выполнения"
        : statusLabels[report.status]?.[1] || report.status;
      const values = [formatDate(report.created_at), stateLabel, report.model, `Событий: ${report.total_events}`];
      values.forEach((value) => {
        const span = document.createElement("span");
        span.textContent = value;
        link.appendChild(span);
      });
      container.appendChild(link);
    });
  } catch (error) {
    container.textContent = error.message;
  }
}

function updateCustomVisibility() {
  const custom = $("period-preset").value === "custom";
  $("custom-start-wrap").hidden = !custom;
  $("custom-end-wrap").hidden = !custom;
  $("custom-start").required = custom;
  $("custom-end").required = custom;
}

async function pollJob(id) {
  try {
    const job = await fetchJson(`/api/jobs/${encodeURIComponent(id)}`);
    if (job.status === "completed") {
      $("job-panel").textContent = "Отчёт сформирован и сохранён.";
      $("run-analysis").disabled = false;
      await loadReport(job.report_id);
      await loadHistory();
      return;
    }
    if (job.status === "failed") {
      $("job-panel").hidden = true;
      $("run-analysis").disabled = false;
      showError(job.error || "Анализ завершился ошибкой.");
      return;
    }
    $("job-panel").textContent = stageLabels[job.stage] || "Выполняется анализ…";
    setTimeout(() => pollJob(id), 1000);
  } catch (error) {
    $("job-panel").hidden = true;
    $("run-analysis").disabled = false;
    showError(error.message);
  }
}

$("analysis-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  clearError();
  $("report").hidden = true;
  $("empty-report").hidden = false;
  $("empty-title").textContent = "Выполняется новый анализ";
  $("empty-text").textContent = "Предыдущий отчёт и его данные не используются.";
  $("run-analysis").disabled = true;
  $("job-panel").hidden = false;
  $("job-panel").textContent = stageLabels.queued;
  const preset = $("period-preset").value;
  try {
    const payload = {
      period_preset: preset,
      custom_start: preset === "custom" ? new Date($("custom-start").value).toISOString() : null,
      custom_end: preset === "custom" ? new Date($("custom-end").value).toISOString() : null,
      analyzer: $("analyzer").value,
    };
    const job = await fetchJson("/api/analysis", jsonOptions("POST", payload));
    pollJob(job.id);
  } catch (error) {
    $("job-panel").hidden = true;
    $("run-analysis").disabled = false;
    showError(error.message);
  }
});

$("period-preset").addEventListener("change", updateCustomVisibility);
$("refresh-history").addEventListener("click", loadHistory);

async function initialize() {
  updateCustomVisibility();
  try {
    const data = await fetchJson("/api/settings");
    const settings = data.settings;
    $("period-preset").value = settings.period_preset;
    $("custom-start").value = toLocalInput(settings.custom_start);
    $("custom-end").value = toLocalInput(settings.custom_end);
    $("analyzer").innerHTML = '<option value="ollama"></option><option value="demo">Демо · синтетические данные</option>';
    $("analyzer").querySelector("option").textContent = `Ollama · ${settings.ollama_model}`;
    updateCustomVisibility();
  } catch (error) { showError(error.message); }
  await loadHistory();
  if (window.INITIAL_REPORT_ID) await loadReport(window.INITIAL_REPORT_ID);
}

initialize();
