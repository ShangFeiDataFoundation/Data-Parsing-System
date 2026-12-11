const state = {
  meta: null,
  files: [],
  source: "files",
  job: null,
  selectedRunId: null,
  run: null,
  details: new Map(),
  history: [],
  task: null,
  page: "upload",
  cy: null,
  selectedField: null,
  pollToken: 0,
};

const statusText = {
  queued: "排队中",
  running: "运行中",
  complete: "已完成",
  partial: "部分完成",
  failed: "失败",
  pending: "待提取",
  processing: "提取中",
};

const $ = (id) => document.getElementById(id);

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

function formatPercent(value) {
  const number = Number(value);
  return Number.isFinite(number) ? `${Math.round(number)}%` : "—";
}

async function api(path, options = {}) {
  const response = await fetch(path, {
    cache: "no-store",
    ...options,
    headers: {
      ...(options.body instanceof FormData ? {} : { "Content-Type": "application/json" }),
      ...(options.headers || {}),
    },
  });
  if (!response.ok) {
    let detail = `HTTP ${response.status}`;
    try {
      const payload = await response.json();
      detail = payload.detail || payload.message || detail;
    } catch {
      const text = await response.text();
      if (text) detail = text.slice(0, 500);
    }
    throw new Error(detail);
  }
  const contentType = response.headers.get("content-type") || "";
  return contentType.includes("application/json") ? response.json() : response.text();
}

function postJSON(path, payload) {
  return api(path, { method: "POST", body: JSON.stringify(payload) });
}

function showToast(message, type = "info") {
  const toast = document.createElement("div");
  toast.className = `toast ${type === "error" ? "error" : ""}`;
  toast.textContent = String(message);
  $("toastRegion").appendChild(toast);
  setTimeout(() => toast.remove(), 4200);
}

function setPage(page) {
  state.page = page;
  document.querySelectorAll(".workflow-page").forEach((section) => {
    section.classList.toggle("hidden", section.id !== `${page}Page`);
  });
  document.querySelectorAll(".nav-step").forEach((button) => {
    button.classList.toggle("active", button.dataset.page === page);
  });
  window.scrollTo({ top: 0, behavior: "smooth" });
  if (page === "visual") loadBatchDetails();
}

function updateNavAvailability() {
  const hasRun = Boolean(state.run);
  document.querySelector('[data-page="parse"]').disabled = !state.job;
  document.querySelector('[data-page="semantic"]').disabled = !hasRun;
  document.querySelector('[data-page="visual"]').disabled = !hasRun;
  $("toSemanticButton").disabled = !hasRun;
}

async function loadMeta() {
  const meta = await api("/api/v1/meta");
  state.meta = meta;
  $("engineSelect").innerHTML = meta.engines
    .map((item) => `<option value="${escapeHtml(item.value)}">${escapeHtml(item.label)}</option>`)
    .join("");
  $("categorySelect").innerHTML = [
    '<option value="auto">大模型自动识别</option>',
    ...meta.document_types.map(
      (item) => `<option value="${escapeHtml(item)}">${escapeHtml(item)}</option>`
    ),
  ].join("");
  $("businessStageSelect").innerHTML = meta.business_stages
    .map(
      (item) =>
        `<option value="${escapeHtml(item.value)}">${escapeHtml(item.label)}</option>`
    )
    .join("");
  renderModelState(meta.model);
}

function renderModelState(model) {
  const configured = Boolean(model?.configured);
  $("modelButtonStatus").textContent = configured ? "今日已配置" : "未配置";
  $("modelStateText").textContent = configured
    ? `${model.model || "模型"} · 今日可用`
    : "需要配置模型连接";
  $("modelStatePanel").classList.toggle("configured", configured);
  if (model) {
    $("settingsBaseUrl").value = model.base_url || "";
    $("settingsModel").value = model.model || "";
    $("settingsApiKey").value = configured ? model.masked_key || "" : "";
    $("settingsStatus").textContent = configured
      ? "今日模型连接已配置并通过测试。密钥不会回显。"
      : "今日尚未配置模型连接，执行语义抽取前需完成连接测试。";
  }
}

async function loadHealth() {
  try {
    const result = await api("/health");
    $("healthBadge").className = "health-badge online";
    $("healthText").textContent = result.model_configured ? "服务在线" : "服务在线 · 模型未配置";
  } catch {
    $("healthBadge").className = "health-badge offline";
    $("healthText").textContent = "服务离线";
  }
}

function setSource(source) {
  state.source = source;
  document.querySelectorAll(".source-mode").forEach((button) => {
    button.classList.toggle("active", button.dataset.source === source);
  });
  $("summarySource").textContent = source === "folder" ? "文件夹" : "文件";
  $("selectedFilesLabel").textContent =
    source === "folder" ? "选择文档文件夹" : "选择文档";
  $("fileScanNote").textContent =
    source === "folder"
      ? "保留文件夹内相对路径，批量解析其中的文档"
      : "支持 PDF、Office、文本、Markdown、HTML、图片等常见格式";
}

function fileRelativePath(file) {
  return file.webkitRelativePath || file.name;
}

function updateSelectedFiles(files) {
  state.files = Array.from(files || []);
  const count = state.files.length;
  $("fileCountLabel").textContent = String(count);
  $("summaryCount").textContent = String(count);
  $("selectedFilesLabel").textContent = count
    ? `已选择 ${count} 个文件`
    : state.source === "folder"
      ? "选择文档文件夹"
      : "选择文档";
  $("uploadHint").textContent = count ? "文件已就绪，可以开始解析" : "等待选择文档";
  const list = $("fileList");
  if (!count) {
    list.innerHTML = '<li class="empty-list">尚未选择文件</li>';
    return;
  }
  const visible = state.files.slice(0, 100);
  list.innerHTML =
    visible
      .map((file) => {
        const path = fileRelativePath(file);
        const ext = path.includes(".") ? path.split(".").pop().toUpperCase() : "FILE";
        return `<li title="${escapeHtml(path)}"><span>${escapeHtml(path)}</span><span>${escapeHtml(ext)}</span></li>`;
      })
      .join("") +
    (count > visible.length
      ? `<li class="empty-list">另有 ${count - visible.length} 个文件未在列表中展开</li>`
      : "");
}

async function startParse() {
  if (!state.files.length) {
    showToast("请先选择文档或文件夹。", "error");
    return;
  }
  const button = $("startButton");
  button.disabled = true;
  button.textContent = "正在上传…";
  try {
    const form = new FormData();
    state.files.forEach((file) => {
      form.append("files", file, file.name);
      form.append("relative_paths", fileRelativePath(file));
    });
    form.append("engine", $("engineSelect").value);
    form.append("category", $("categorySelect").value);
    form.append("business_stage", $("businessStageSelect").value);
    form.append("force_reparse", $("forceReparse").checked ? "true" : "false");
    const job = await api("/api/v1/jobs", { method: "POST", body: form });
    state.job = job;
    state.selectedRunId = null;
    state.run = null;
    state.details.clear();
    $("uploadRunLabel").textContent = job.id;
    renderJobStatus(job);
    updateNavAvailability();
    setPage("parse");
    pollJob(job.id);
  } catch (error) {
    showToast(error.message, "error");
  } finally {
    button.disabled = false;
    button.textContent = "开始批量解析";
  }
}

function renderJobStatus(job) {
  const status = job?.status || "queued";
  $("jobStatus").textContent = statusText[status] || status;
  $("jobStatus").className = `status-pill ${status}`;
  $("jobStage").textContent = job?.stage || "等待任务";
  $("jobMessage").textContent = job?.message || "—";
  const progress = Math.max(0, Math.min(Number(job?.progress || 0), 100));
  $("jobProgressText").textContent = `${progress.toFixed(0)}%`;
  $("jobProgressBar").style.width = `${progress}%`;
}

async function pollJob(jobId) {
  const token = ++state.pollToken;
  while (token === state.pollToken) {
    try {
      const job = await api(`/api/v1/jobs/${jobId}`);
      state.job = job;
      renderJobStatus(job);
      renderDocumentLists();
      if (job.status === "complete" || job.status === "failed") {
        if (job.status === "complete") {
          const first = job.items.find((item) => item.status === "success" && item.run_id);
          if (first) await selectRun(first.run_id);
          showToast(job.message);
        } else {
          showToast(job.message || "解析失败", "error");
        }
        updateNavAvailability();
        loadHistory();
        return;
      }
    } catch (error) {
      showToast(error.message, "error");
      return;
    }
    await new Promise((resolve) => setTimeout(resolve, 1000));
  }
}

function itemStatusClass(item) {
  if (item.status !== "success") return item.status;
  return item.semantic_status || "pending";
}

function renderResourceList(elementId, items, selectedId, clickHandler) {
  const root = $(elementId);
  if (!items.length) {
    root.innerHTML = '<div class="empty-state"><strong>暂无文档</strong></div>';
    return;
  }
  root.innerHTML = items
    .map((item) => {
      const selected = item.run_id === selectedId ? "selected" : "";
      const semanticLabel = statusText[item.semantic_status] || "待提取";
      const stateClass = itemStatusClass(item);
      return `
        <button class="resource-item ${selected}" type="button" data-run-id="${escapeHtml(item.run_id || "")}">
          <strong title="${escapeHtml(item.relative_path || item.filename)}">${escapeHtml(item.filename)}</strong>
          <span>${escapeHtml(item.document_type || "—")} · ${escapeHtml(item.file_type || "FILE")}</span>
          <span class="resource-item-meta">
            <span class="status-mini"><span class="status-dot ${stateClass}"></span>${escapeHtml(
              item.status === "success" ? semanticLabel : statusText[item.status] || item.status
            )}</span>
          </span>
        </button>`;
    })
    .join("");
  root.querySelectorAll(".resource-item").forEach((button) => {
    button.addEventListener("click", () => clickHandler(button.dataset.runId));
  });
}

function renderDocumentLists() {
  const items = state.job?.items || [];
  $("documentCount").textContent = String(items.length);
  $("semanticDocumentCount").textContent = String(items.length);
  const handler = (runId) => {
    if (!runId) {
      showToast("该文档没有可用解析结果。", "error");
      return;
    }
    selectRun(runId);
  };
  renderResourceList("documentList", items, state.selectedRunId, handler);
  renderResourceList("semanticDocumentList", items, state.selectedRunId, handler);
  renderResourceList("visualDocumentList", items, state.selectedRunId, handler);
}

async function selectRun(runId) {
  if (!runId) return;
  try {
    const run = await api(`/api/v1/runs/${runId}`);
    state.selectedRunId = runId;
    state.run = run;
    state.details.set(runId, run);
    state.selectedField = null;
    renderDocumentLists();
    renderParseDetail();
    renderSemantic();
    renderVisual();
    updateNavAvailability();
  } catch (error) {
    showToast(error.message, "error");
  }
}

function classificationLabel(run) {
  return (
    run.classification?.document_type ||
    run.metadata?.document_category ||
    "—"
  );
}

function renderParseDetail() {
  const root = $("parseDetail");
  if (!state.run) {
    root.innerHTML =
      '<div class="empty-state"><strong>暂无解析结果</strong><span>请选择一个解析完成的文档。</span></div>';
    return;
  }
  const run = state.run;
  const confidence = run.classification?.confidence;
  const reason = run.classification?.reason || "未提供分类依据。";
  root.innerHTML = `
    <section class="classification-card">
      <span class="eyebrow">解析结论</span>
      <h2 title="${escapeHtml(run.metadata.filename)}">${escapeHtml(run.metadata.filename)}</h2>
      <div class="classification-grid">
        <div><span>文件格式</span><strong>${escapeHtml(
          String(run.metadata.filename).split(".").pop().toUpperCase()
        )}</strong></div>
        <div><span>业务类型</span><strong>${escapeHtml(classificationLabel(run))}</strong></div>
        <div><span>分类置信度</span><strong>${formatPercent(
          typeof confidence === "number" ? confidence * 100 : null
        )}</strong></div>
        <div><span>结构区块</span><strong>${escapeHtml(run.counts.blocks)}</strong></div>
      </div>
      <p class="classification-note">判断依据：${escapeHtml(reason)}</p>
    </section>
    <div class="detail-tabs">
      <button class="detail-tab active" type="button" data-tab="preview">Markdown 预览</button>
      <button class="detail-tab" type="button" data-tab="source">Markdown 源码</button>
      <button class="detail-tab" type="button" data-tab="info">解析信息</button>
    </div>
    <div class="markdown-panel" id="parseTabContent"></div>
  `;
  root.querySelectorAll(".detail-tab").forEach((button) => {
    button.addEventListener("click", () => {
      root.querySelectorAll(".detail-tab").forEach((item) => {
        item.classList.toggle("active", item === button);
      });
      renderParseTab(button.dataset.tab);
    });
  });
  renderParseTab("preview");
}

function renderParseTab(tab) {
  const content = $("parseTabContent");
  if (!content || !state.run) return;
  if (tab === "source") {
    content.className = "markdown-panel markdown-source";
    content.textContent = state.run.markdown || "";
    return;
  }
  if (tab === "info") {
    content.className = "markdown-panel";
    content.innerHTML = `
      <h2>解析处理信息</h2>
      <p><strong>解析器：</strong>${escapeHtml(state.run.parser.name || "—")} ${escapeHtml(
        state.run.parser.version || ""
      )}</p>
      <p><strong>结构解析耗时：</strong>${escapeHtml(state.run.parser.parse_seconds ?? "—")} 秒</p>
      <p><strong>缓存状态：</strong>${state.run.parser.cache_hit ? "命中" : "未命中"}</p>
      <p><strong>实体 / 关系：</strong>${escapeHtml(state.run.counts.entities)} / ${escapeHtml(
        state.run.counts.relations
      )}</p>
      <p><strong>质量评分：</strong>${escapeHtml(state.run.quality.score)}</p>
      <p><strong>复核状态：</strong>${escapeHtml(state.run.quality.review_status)}</p>
      ${
        state.run.quality.warnings?.length
          ? `<h3>处理提示</h3><p>${state.run.quality.warnings.map(escapeHtml).join("<br>")}</p>`
          : ""
      }
    `;
    return;
  }
  content.className = "markdown-panel";
  content.innerHTML = markdownToHtml(state.run.markdown || "");
}

function inlineMarkdown(value) {
  return value
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
}

function markdownToHtml(markdown) {
  const lines = escapeHtml(markdown).split("\n");
  const output = [];
  let inList = false;
  for (const line of lines) {
    const heading = line.match(/^(#{1,4})\s+(.+)$/);
    if (heading) {
      if (inList) {
        output.push("</ul>");
        inList = false;
      }
      const level = Math.min(3, heading[1].length);
      output.push(`<h${level}>${inlineMarkdown(heading[2])}</h${level}>`);
      continue;
    }
    const item = line.match(/^\s*[-*]\s+(.+)$/);
    if (item) {
      if (!inList) {
        output.push("<ul>");
        inList = true;
      }
      output.push(`<li>${inlineMarkdown(item[1])}</li>`);
      continue;
    }
    if (inList) {
      output.push("</ul>");
      inList = false;
    }
    if (line.trim()) output.push(`<p>${inlineMarkdown(line)}</p>`);
  }
  if (inList) output.push("</ul>");
  return output.join("") || '<div class="empty-state">文档没有可显示的 Markdown 内容。</div>';
}

function currentItem() {
  return (state.job?.items || []).find((item) => item.run_id === state.selectedRunId);
}

function renderSemantic() {
  const title = $("semanticDocumentTitle");
  const root = $("semanticResult");
  if (!state.run) {
    title.textContent = "尚未选择";
    root.innerHTML =
      '<div class="empty-state"><strong>尚未提取语义结果</strong><span>请选择一个解析完成的文档。</span></div>';
    return;
  }
  title.textContent = state.run.metadata.filename;
  const item = currentItem();
  const semanticStatus = state.run.semantic_status || item?.semantic_status || "pending";
  if (!state.run.semantic_view?.documents?.length) {
    root.innerHTML =
      '<div class="empty-state"><strong>尚未提取语义结果</strong><span>点击“提取当前文档”执行语义抽取。</span></div>';
    $("semanticBatchStatus").innerHTML =
      `<span class="status-dot ${semanticStatus}"></span><span>${escapeHtml(
        statusText[semanticStatus] || semanticStatus
      )}</span>`;
    return;
  }
  $("semanticBatchStatus").innerHTML =
    `<span class="status-dot ${semanticStatus}"></span><span>当前文档：${escapeHtml(
      statusText[semanticStatus] || semanticStatus
    )}。结果仍需业务复核。</span>`;
  const view = state.run.semantic_view;
  const documentRow = view.documents[0];
  const columns = view.columns || [];
  const categories = [...new Set(columns.map((column) => column.category))];
  const firstColumn = columns[0];
  if (!state.selectedField) state.selectedField = firstColumn?.field_code;
  root.innerHTML = `
    <div class="semantic-summary">
      <div class="semantic-fields">
        ${columns
          .map((column) => {
            const field = documentRow.fields?.[column.field_code];
            const values = field?.values || [];
            return `<button class="semantic-field ${
              state.selectedField === column.field_code ? "active" : ""
            }" type="button" data-field-code="${escapeHtml(column.field_code)}">
              <strong>${escapeHtml(column.field_name)}</strong>
              <span>${escapeHtml(column.category)} · ${
                values.length ? values.map((value) => value.value).join("；") : "—"
              }</span>
            </button>`;
          })
          .join("")}
      </div>
      <div class="semantic-detail-pane" id="semanticDetailPane"></div>
    </div>
    <p class="inline-note" style="margin-top:10px">共 ${columns.length} 个统一字段，覆盖 ${categories.length} 个字段组。</p>
  `;
  root.querySelectorAll(".semantic-field").forEach((button) => {
    button.addEventListener("click", () => {
      state.selectedField = button.dataset.fieldCode;
      root.querySelectorAll(".semantic-field").forEach((itemButton) => {
        itemButton.classList.toggle("active", itemButton === button);
      });
      renderSemanticField(documentRow, columns);
    });
  });
  renderSemanticField(documentRow, columns);
}

function renderSemanticField(documentRow, columns) {
  const pane = $("semanticDetailPane");
  if (!pane) return;
  const column = columns.find((item) => item.field_code === state.selectedField) || columns[0];
  if (!column) {
    pane.innerHTML = '<div class="empty-state">没有可显示的字段。</div>';
    return;
  }
  const field = documentRow.fields?.[column.field_code];
  const values = field?.values || [];
  const evidenceIds = [...new Set(values.flatMap((item) => item.evidence_block_ids || []))];
  pane.innerHTML = `
    <span class="eyebrow">${escapeHtml(column.category)}</span>
    <h3>${escapeHtml(column.field_name)}</h3>
    ${
      values.length
        ? values
            .map((value) => {
              const confidence = Number.isFinite(value.confidence)
                ? formatPercent(value.confidence * 100)
                : "未提供";
              return `<div class="semantic-value-card">${escapeHtml(value.value)}<small>置信度 ${confidence}${
                value.record_id ? ` · 记录 ${escapeHtml(value.record_id)}` : ""
              }</small></div>`;
            })
            .join("")
        : '<div class="empty-state"><strong>未抽取到此字段</strong><span>模型没有从原文中找到可验证的值。</span></div>'
    }
    ${
      evidenceIds.length
        ? `<h3 style="margin-top:16px">原文证据</h3>${evidenceIds
            .map((id) => {
              const evidence = documentRow.evidence?.[id];
              return `<div class="evidence-card"><b>${escapeHtml(id)}${
                evidence?.page_number ? ` · 第 ${escapeHtml(evidence.page_number)} 页` : ""
              }</b><pre>${escapeHtml(evidence?.text || "无法定位该证据区块。")}</pre></div>`;
            })
            .join("")}`
        : ""
    }
  `;
}

function taskResultMessage(task) {
  if (!Array.isArray(task?.result)) return task?.message || "";
  const succeeded = task.result.filter((item) => item.status === "complete").length;
  const partial = task.result.filter((item) => item.status === "partial").length;
  const failed = task.result.filter((item) => item.status === "failed").length;
  return `语义提取结束：成功 ${succeeded} 篇，部分完成 ${partial} 篇，失败 ${failed} 篇。`;
}

async function startSemantics(runId = null, all = false) {
  if (!all && !state.selectedRunId) {
    showToast("请先选择一个已解析文档。", "error");
    return;
  }
  const path = all
    ? `/api/v1/jobs/${state.job?.id}/semantics`
    : `/api/v1/runs/${runId || state.selectedRunId}/semantics`;
  if (all && !state.job?.id) {
    showToast("当前是历史单文档，请单独提取。", "error");
    return;
  }
  try {
    const task = await api(path, { method: "POST" });
    state.task = task;
    $("semanticBatchStatus").innerHTML =
      '<span class="status-dot processing"></span><span>语义提取已提交，正在处理。</span>';
    pollTask(task.id);
  } catch (error) {
    showToast(error.message, "error");
  }
}

async function pollTask(taskId) {
  while (true) {
    try {
      const task = await api(`/api/v1/tasks/${taskId}`);
      state.task = task;
      const statusClass =
        task.status === "complete" ? "success" : task.status === "failed" ? "failed" : "processing";
      $("semanticBatchStatus").innerHTML =
        `<span class="status-dot ${statusClass}"></span><span>${escapeHtml(task.message)}</span>`;
      if (!["queued", "running"].includes(task.status)) {
        showToast(taskResultMessage(task), task.status === "failed" ? "error" : "info");
        await refreshAfterSemantics();
        return;
      }
    } catch (error) {
      showToast(error.message, "error");
      return;
    }
    await new Promise((resolve) => setTimeout(resolve, 900));
  }
}

async function refreshAfterSemantics() {
  if (state.job?.id) {
    try {
      state.job = await api(`/api/v1/jobs/${state.job.id}`);
    } catch {
      // Historical single-document mode has no live job record.
    }
  }
  if (state.selectedRunId) {
    try {
      state.run = await api(`/api/v1/runs/${state.selectedRunId}`);
      state.details.set(state.selectedRunId, state.run);
    } catch {
      // Keep the last visible result if a refresh fails.
    }
  }
  renderDocumentLists();
  renderSemantic();
  renderVisual();
  loadHistory();
}

async function loadBatchDetails() {
  const items = (state.job?.items || []).filter((item) => item.run_id);
  if (!items.length) return;
  await Promise.all(
    items.map(async (item) => {
      if (state.details.has(item.run_id)) return;
      try {
        const detail = await api(`/api/v1/runs/${item.run_id}`);
        state.details.set(item.run_id, detail);
      } catch {
        // A single unavailable historical result should not block the batch table.
      }
    })
  );
  renderVisual();
}

function renderVisual() {
  renderVisualTable();
  renderGraph();
  renderDownloads();
}

function renderVisualTable() {
  const root = $("batchTableWrap");
  const items = (state.job?.items || []).filter((item) => item.run_id);
  const details = items
    .map((item) => state.details.get(item.run_id))
    .filter(Boolean);
  $("visualSummary").textContent = `${details.length} 份文档`;
  if (!details.length) {
    root.innerHTML = '<div class="empty-state"><strong>暂无数据</strong></div>';
    return;
  }
  const columns = [];
  const seen = new Set();
  details.forEach((detail) => {
    (detail.semantic_view?.columns || []).forEach((column) => {
      if (!seen.has(column.field_code)) {
        seen.add(column.field_code);
        columns.push(column);
      }
    });
  });
  if (!columns.length) {
    root.innerHTML = '<div class="empty-state"><strong>暂无字段列</strong></div>';
    return;
  }
  const documents = details.map((detail) => ({
    detail,
    row: detail.semantic_view?.documents?.[0] || {},
  }));
  root.innerHTML = `
    <table class="batch-table">
      <thead><tr>${columns
        .map((column) => `<th>${escapeHtml(column.field_name)}</th>`)
        .join("")}</tr></thead>
      <tbody>
        ${documents
          .map(
            ({ detail, row }) => `<tr>${columns
              .map((column) => {
                const values = row.fields?.[column.field_code]?.values || [];
                return `<td>${escapeHtml(values.map((value) => value.value).join("；") || "—")}</td>`;
              })
              .join("")}</tr>`
          )
          .join("")}
      </tbody>
    </table>
  `;
}

function renderDownloads() {
  const root = $("downloadActions");
  if (!state.run?.downloads?.length) {
    root.innerHTML = "";
    return;
  }
  root.innerHTML = state.run.downloads
    .map(
      (item) =>
        `<a class="button ghost compact" href="${escapeHtml(item.url)}" download>${escapeHtml(
          item.name
        )}</a>`
    )
    .join("");
}

function renderGraph() {
  const canvas = $("graphCanvas");
  const selection = $("graphSelection");
  const evidenceRoot = $("graphEvidence");
  $("graphTitle").textContent = state.run?.metadata?.filename || "尚无图谱";
  if (state.cy) {
    state.cy.destroy();
    state.cy = null;
  }
  const payload = state.run?.graph;
  if (!payload?.nodes?.length || !window.cytoscape) {
    canvas.innerHTML =
      '<div class="empty-state"><strong>暂无可展示图谱</strong><span>完成语义抽取后显示字段关系。</span></div>';
    selection.textContent = "点击节点或关系边查看详情。";
    evidenceRoot.textContent = "选择字段后显示原文证据。";
    return;
  }
  canvas.innerHTML = "";
  const layout = $("graphLayout").value || "cose";
  state.cy = window.cytoscape({
    container: canvas,
    elements: [
      ...payload.nodes.map((node) => ({ data: node })),
      ...payload.edges.map((edge) => ({ data: edge })),
    ],
    minZoom: 0.2,
    maxZoom: 3,
    style: [
      {
        selector: "node",
        style: {
          shape: "round-rectangle",
          width: 132,
          height: 62,
          "background-color": "data(color)",
          "border-color": "data(border_color)",
          "border-width": 2,
          label: "data(display_label)",
          "font-family": "Segoe UI, Microsoft YaHei, sans-serif",
          "font-size": 11,
          color: "#24324a",
          "text-wrap": "wrap",
          "text-max-width": 116,
          "text-valign": "center",
          "text-halign": "center",
        },
      },
      {
        selector: "node[empty]",
        style: {
          "background-color": "#f4f5f7",
          "border-color": "#c7ced9",
          color: "#7b8798",
        },
      },
      {
        selector: "edge",
        style: {
          "curve-style": "bezier",
          width: 1.6,
          "line-color": "#8d9bb8",
          "target-arrow-color": "#8d9bb8",
          "target-arrow-shape": "triangle",
          "arrow-scale": 0.8,
          label: "data(display_label)",
          "font-family": "Segoe UI, Microsoft YaHei, sans-serif",
          "font-size": 9,
          color: "#53617a",
          "text-rotation": "autorotate",
          "text-background-color": "#ffffff",
          "text-background-opacity": 0.9,
          "text-background-padding": 3,
        },
      },
      {
        selector: "edge[symmetric]",
        style: { "target-arrow-shape": "none" },
      },
      {
        selector: ":selected",
        style: {
          "border-color": "#d58a2d",
          "border-width": 4,
          "line-color": "#d58a2d",
          "target-arrow-color": "#d58a2d",
        },
      },
    ],
    layout: {
      name: layout,
      animate: false,
      fit: true,
      padding: 36,
      nodeRepulsion: 650000,
      idealEdgeLength: 140,
    },
  });
  state.cy.on("tap", "node", (event) => showGraphNode(event.target.data(), payload, selection, evidenceRoot));
  state.cy.on("tap", "edge", (event) => showGraphEdge(event.target.data(), payload, selection, evidenceRoot));
}

function showGraphEvidence(ids, payload, root) {
  const unique = [...new Set(ids || [])];
  root.innerHTML = unique.length
    ? unique
        .map((id) => {
          const evidence = payload.evidence?.[id];
          return `<div class="graph-evidence-block"><b>${escapeHtml(id)}${
            evidence?.page_number ? ` · 第 ${escapeHtml(evidence.page_number)} 页` : ""
          }</b><pre>${escapeHtml(evidence?.text || "无法定位原文证据。")}</pre></div>`;
        })
        .join("")
    : "无原文证据。";
}

function showGraphNode(data, payload, selection, evidence) {
  const values = data.values || [];
  selection.innerHTML = values.length
    ? `<strong>${escapeHtml(data.name)}</strong><p class="inline-note">${escapeHtml(
        data.category
      )}</p>${values
        .map(
          (value) =>
            `<div class="graph-evidence-block"><b>${escapeHtml(value.value)}</b><span>置信度 ${
              Number.isFinite(value.confidence)
                ? formatPercent(value.confidence * 100)
                : "未提供"
            }</span></div>`
        )
        .join("")}`
    : `<strong>${escapeHtml(data.name)}</strong><p>无抽取值。</p>`;
  showGraphEvidence(values.flatMap((value) => value.evidence_block_ids || []), payload, evidence);
}

function showGraphEdge(data, payload, selection, evidence) {
  selection.innerHTML = `<strong>${escapeHtml(data.source_name)} → ${escapeHtml(
    data.display_label || data.relation_type
  )} → ${escapeHtml(data.target_name)}</strong>
    ${Number.isFinite(data.confidence) ? `<p>置信度：${formatPercent(data.confidence * 100)}</p>` : ""}`;
  showGraphEvidence(data.evidence_block_ids || [], payload, evidence);
}

async function loadHistory() {
  try {
    const payload = await api("/api/v1/history?limit=50");
    state.history = payload.items || [];
    const root = $("historyList");
    if (!state.history.length) {
      root.innerHTML = '<div class="empty-state"><strong>暂无历史文档</strong><span>解析完成的文档会显示在这里。</span></div>';
      return;
    }
    root.innerHTML = state.history
      .map(
        (record) => `
        <div class="history-card">
          <div class="history-info">
            <span class="history-icon">DOC</span>
            <div>
              <strong title="${escapeHtml(record.filename)}">${escapeHtml(record.filename)}</strong>
              <small>${escapeHtml(record.time)} · ${escapeHtml(record.status)}</small>
            </div>
          </div>
          <div class="history-actions">
            <button class="button ghost compact" type="button" data-history-open="${escapeHtml(
              record.id
            )}">查看</button>
            <button class="button ghost compact" type="button" data-history-hide="${escapeHtml(
              record.id
            )}">移除</button>
          </div>
        </div>`
      )
      .join("");
    root.querySelectorAll("[data-history-open]").forEach((button) => {
      button.addEventListener("click", () => openHistory(button.dataset.historyOpen));
    });
    root.querySelectorAll("[data-history-hide]").forEach((button) => {
      button.addEventListener("click", () => hideHistory(button.dataset.historyHide));
    });
  } catch (error) {
    showToast(error.message, "error");
  }
}

async function openHistory(runId) {
  try {
    const run = await api(`/api/v1/runs/${runId}`);
    state.job = {
      id: null,
      status: "complete",
      stage: "历史结果",
      message: "已恢复历史解析结果",
      progress: 100,
      items: [
        {
          filename: run.metadata.filename,
          relative_path: run.metadata.filename,
          file_type: String(run.metadata.filename).split(".").pop().toUpperCase(),
          document_type: classificationLabel(run),
          status: "success",
          run_id: runId,
          semantic_status: run.semantic_status,
        },
      ],
    };
    state.details.clear();
    state.details.set(runId, run);
    state.run = run;
    state.selectedRunId = runId;
    renderJobStatus(state.job);
    renderDocumentLists();
    renderParseDetail();
    renderSemantic();
    renderVisual();
    updateNavAvailability();
    setPage("parse");
  } catch (error) {
    showToast(error.message, "error");
  }
}

async function openJob(jobId) {
  const job = await api(`/api/v1/jobs/${jobId}`);
  state.job = job;
  state.selectedRunId = null;
  state.run = null;
  state.details.clear();
  $("uploadRunLabel").textContent = job.id;
  renderJobStatus(job);
  renderDocumentLists();
  updateNavAvailability();
  if (job.status === "running" || job.status === "queued") {
    setPage("parse");
    pollJob(job.id);
    return;
  }
  const first = (job.items || []).find((item) => item.status === "success" && item.run_id);
  if (first) await selectRun(first.run_id);
  setPage("parse");
}

async function hideHistory(runId) {
  if (!window.confirm("移除此历史记录？原始文档和解析结果不会被删除。")) return;
  try {
    await api(`/api/v1/history/${runId}/hide`, { method: "POST" });
    loadHistory();
  } catch (error) {
    showToast(error.message, "error");
  }
}

function openSettings() {
  $("settingsModal").classList.remove("hidden");
  if (state.meta?.model) renderModelState(state.meta.model);
}

function closeSettings() {
  $("settingsModal").classList.add("hidden");
}

async function testSettings(save = false) {
  const payload = {
    base_url: $("settingsBaseUrl").value.trim(),
    model: $("settingsModel").value.trim(),
    api_key: $("settingsApiKey").value.trim(),
  };
  const path = save ? "/api/v1/settings/model/save" : "/api/v1/settings/model/test";
  try {
    const result = await postJSON(path, payload);
    $("settingsStatus").textContent = `连接成功：${result.message}`;
    showToast(result.message);
    if (save) {
      const model = await api("/api/v1/settings/model");
      state.meta.model = model;
      renderModelState(model);
      loadHealth();
      setTimeout(closeSettings, 500);
    }
  } catch (error) {
    $("settingsStatus").textContent = `操作失败：${error.message}`;
    showToast(error.message, "error");
  }
}

function bindEvents() {
  document.querySelectorAll(".nav-step[data-page]").forEach((button) => {
    button.addEventListener("click", () => setPage(button.dataset.page));
  });
  document.querySelectorAll("[data-page].button").forEach((button) => {
    button.addEventListener("click", () => setPage(button.dataset.page));
  });
  document.querySelectorAll(".source-mode").forEach((button) => {
    button.addEventListener("click", () => setSource(button.dataset.source));
  });
  $("chooseFilesButton").addEventListener("click", () => {
    (state.source === "folder" ? $("folderInput") : $("fileInput")).click();
  });
  $("fileInput").addEventListener("change", (event) => updateSelectedFiles(event.target.files));
  $("folderInput").addEventListener("change", (event) => updateSelectedFiles(event.target.files));
  $("startButton").addEventListener("click", startParse);
  $("refreshHistoryButton").addEventListener("click", loadHistory);
  $("toSemanticButton").addEventListener("click", () => {
    if (!state.run) return;
    setPage("semantic");
  });
  $("toVisualButton").addEventListener("click", () => {
    if (!state.run) return;
    setPage("visual");
  });
  $("extractCurrentButton").addEventListener("click", () => startSemantics());
  $("extractAllButton").addEventListener("click", () => startSemantics(null, true));
  $("openSettingsButton").addEventListener("click", openSettings);
  $("closeSettingsButton").addEventListener("click", closeSettings);
  $("testSettingsButton").addEventListener("click", () => testSettings(false));
  $("saveSettingsButton").addEventListener("click", () => testSettings(true));
  $("settingsModal").addEventListener("click", (event) => {
    if (event.target === $("settingsModal")) closeSettings();
  });
  $("graphLayout").addEventListener("change", renderGraph);
  $("fitGraphButton").addEventListener("click", () => state.cy?.fit(undefined, 36));
}

(async function init() {
  if (new URLSearchParams(window.location.search).get("embedded") === "1") {
    document.body.classList.add("embedded");
  }
  bindEvents();
  setSource("files");
  renderJobStatus(null);
  try {
    await Promise.all([loadMeta(), loadHealth(), loadHistory()]);
    const params = new URLSearchParams(window.location.search);
    const jobId = params.get("job_id");
    const runId = params.get("run_id");
    if (jobId) {
      await openJob(jobId);
    } else if (runId) {
      await openHistory(runId);
    }
  } catch (error) {
    showToast(error.message || "页面初始化失败", "error");
  }
})();
