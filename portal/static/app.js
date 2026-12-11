const state = {
  modules: [],
  health: new Map(),
  overview: null,
  currentModule: null,
  taskModuleFilter: "",
  taskStatusFilter: "",
};

const homeView = document.getElementById("homeView");
const moduleView = document.getElementById("moduleView");
const tasksView = document.getElementById("tasksView");
const moduleGrid = document.getElementById("moduleGrid");
const moduleFrame = document.getElementById("moduleFrame");
const frameLoading = document.getElementById("frameLoading");
const overallStatusDot = document.getElementById("overallStatusDot");
const overallStatusText = document.getElementById("overallStatusText");
const onlineMetric = document.getElementById("onlineMetric");
const recentTaskMetric = document.getElementById("recentTaskMetric");
const recentTaskList = document.getElementById("recentTaskList");
const taskCenterList = document.getElementById("taskCenterList");
const taskModuleFilter = document.getElementById("taskModuleFilter");
const taskStatusFilter = document.getElementById("taskStatusFilter");
const taskFilterCount = document.getElementById("taskFilterCount");
const toast = document.getElementById("toast");

const moduleAccent = {
  cax: ["#203a66", "#edf2f8"],
  document: ["#0f766e", "#e8f6f3"],
  timeseries: ["#8a5a13", "#fff5e4"],
};

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

function showToast(message) {
  toast.textContent = message;
  toast.classList.add("show");
  window.clearTimeout(showToast.timer);
  showToast.timer = window.setTimeout(() => toast.classList.remove("show"), 2600);
}

async function loadConfig() {
  const response = await fetch("/api/portal/config", { cache: "no-store" });
  if (!response.ok) throw new Error("无法读取门户配置");
  const payload = await response.json();
  state.modules = payload.modules || [];
  taskModuleFilter.innerHTML = [
    '<option value="">全部模块</option>',
    ...state.modules.map(
      (module) =>
        `<option value="${escapeHtml(module.id)}">${escapeHtml(module.name)}</option>`,
    ),
  ].join("");
}

function moduleById(id) {
  return state.modules.find((item) => item.id === id);
}

function moduleHealth(id) {
  return state.health.get(id) || { status: "offline" };
}

function statusLabel(status) {
  return status === "online" ? "服务正常" : status === "loading" ? "检查中" : "服务异常";
}

function taskStatusLabel(status) {
  return {
    completed: "已完成",
    complete: "已完成",
    running: "运行中",
    queued: "排队中",
    failed: "失败",
    cancelled: "已取消",
  }[status] || status || "未知";
}

function taskStatusClass(status) {
  if (["completed", "complete"].includes(status)) return "online";
  if (["running", "queued"].includes(status)) return "degraded";
  if (status === "failed") return "offline";
  return "loading";
}

function formatTaskTime(value) {
  if (!value) return "时间未知";
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return value;
  return parsed.toLocaleString("zh-CN", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function taskRowMarkup(task) {
  return `
    <a class="recent-task" href="${escapeHtml(task.route)}" data-route="${escapeHtml(task.route)}">
      <span class="task-module-code">${escapeHtml(task.short_name)}</span>
      <span class="task-copy">
        <strong title="${escapeHtml(task.title)}">${escapeHtml(task.title)}</strong>
        <small>${escapeHtml(task.summary)} · ${escapeHtml(formatTaskTime(task.created_at))}</small>
      </span>
      <span class="task-status">
        <span class="status-dot ${taskStatusClass(task.status)}"></span>
        ${taskStatusLabel(task.status)}
      </span>
      <span class="task-arrow">→</span>
    </a>
  `;
}

function renderModuleCards() {
  moduleGrid.innerHTML = "";
  for (const module of state.modules) {
    const [accent, soft] = moduleAccent[module.id] || ["#203a66", "#edf2f8"];
    const health = moduleHealth(module.id);
    const overview = state.overview?.modules?.find((item) => item.id === module.id);
    const card = document.createElement("a");
    card.className = "module-card";
    card.href = `/${module.id}`;
    card.dataset.route = `/${module.id}`;
    card.style.setProperty("--card-accent", accent);
    card.style.setProperty("--card-soft", soft);
    card.innerHTML = `
      <div>
        <div class="module-card-head">
          <span class="module-card-code">${module.short_name}</span>
          <span class="module-card-state">
            <span class="status-dot ${health.status}"></span>
            <span>${statusLabel(health.status)}</span>
          </span>
        </div>
        <h3>${module.name}</h3>
        <p>${module.description}</p>
        <div class="module-card-overview">
          <span class="module-model-state">
            <span class="status-dot ${overview?.model_configured ? "online" : "degraded"}"></span>
            <span>${overview ? (overview.model_configured ? "模型已配置" : "模型未配置") : "模型状态检查中"}</span>
          </span>
          <span>· 近期 ${overview?.task_count ?? "—"} 项</span>
        </div>
      </div>
      <span></span>
      <span class="module-card-link">
        <span>进入解析流程</span>
        <span class="module-card-arrow">→</span>
      </span>
    `;
    moduleGrid.appendChild(card);
  }
}

function renderOverview() {
  const overview = state.overview;
  if (!overview) {
    recentTaskList.innerHTML = '<div class="activity-empty">暂时无法读取任务记录</div>';
    recentTaskMetric.textContent = "—";
    return;
  }
  recentTaskMetric.textContent = String(overview.task_count ?? overview.tasks?.length ?? 0);
  renderModuleCards();
  if (!overview.tasks?.length) {
    recentTaskList.innerHTML = '<div class="activity-empty">暂无解析任务</div>';
    return;
  }
  recentTaskList.innerHTML = overview.tasks.slice(0, 8).map(taskRowMarkup).join("");
  renderTaskCenter();
}

function renderTaskCenter() {
  if (!state.overview) {
    taskCenterList.innerHTML = '<div class="activity-empty">暂时无法读取任务记录</div>';
    taskFilterCount.textContent = "0 项任务";
    return;
  }
  const tasks = (state.overview.tasks || []).filter((task) => {
    const moduleMatch = !state.taskModuleFilter || task.module === state.taskModuleFilter;
    const status = task.status === "complete" ? "completed" : task.status;
    const statusMatch = !state.taskStatusFilter || status === state.taskStatusFilter;
    return moduleMatch && statusMatch;
  });
  taskFilterCount.textContent = `${tasks.length} 项任务`;
  taskCenterList.innerHTML = tasks.length
    ? tasks.map(taskRowMarkup).join("")
    : '<div class="activity-empty">当前筛选条件下没有任务</div>';
}

async function loadOverview() {
  try {
    const response = await fetch("/api/portal/overview?limit=20", {
      cache: "no-store",
    });
    if (!response.ok) throw new Error("无法读取任务概览");
    state.overview = await response.json();
    renderOverview();
  } catch {
    state.overview = null;
    renderOverview();
    renderTaskCenter();
  }
}

async function loadModelSettings() {
  const modal = document.getElementById("modelSettingsModal");
  const grid = document.getElementById("modelModuleGrid");
  grid.innerHTML = '<div class="activity-empty">正在读取模型配置</div>';
  modal.classList.remove("hidden");
  try {
    const response = await fetch("/api/portal/model-settings", { cache: "no-store" });
    if (!response.ok) throw new Error("无法读取模型配置");
    const payload = await response.json();
    grid.innerHTML = payload.modules
      .map(
        (module) => `
          <article class="model-module-card">
            <div class="model-module-card-head">
              <strong>${escapeHtml(module.name)}</strong>
              <span class="model-state-label">
                <span class="status-dot ${module.configured ? "online" : "degraded"}"></span>
                ${module.configured ? "已配置" : "未配置"}
              </span>
            </div>
            <p>${escapeHtml(module.model || "未设置模型")}</p>
            <p>${escapeHtml(module.base_url || "未设置接口地址")}</p>
          </article>
        `,
      )
      .join("");
    const preferred = payload.modules.find((module) => module.configured) || payload.modules[0];
    document.getElementById("portalModelBaseUrl").value =
      preferred?.base_url || "https://api.deepseek.com";
    document.getElementById("portalModelName").value =
      preferred?.model || "deepseek-flash";
    document.getElementById("portalModelApiKey").value = "";
    document.getElementById("portalModelApiKey").placeholder =
      payload.configured_count > 0 ? "已配置，留空时沿用各模块现有密钥" : "请输入 API 密钥";
    document.getElementById("modelTestResults").textContent = "尚未执行连接测试。";
  } catch (error) {
    grid.innerHTML = `<div class="activity-empty">${escapeHtml(error.message)}</div>`;
  }
}

function modelSettingsPayload() {
  return {
    base_url: document.getElementById("portalModelBaseUrl").value.trim(),
    model: document.getElementById("portalModelName").value.trim(),
    api_key: document.getElementById("portalModelApiKey").value.trim() || null,
  };
}

function renderModelResults(results) {
  const root = document.getElementById("modelTestResults");
  root.innerHTML = results
    .map(
      (item) => `
        <div class="model-result-row ${item.success ? "success" : "failure"}">
          <strong>${escapeHtml(item.name)}</strong>
          <span>${escapeHtml(item.message)}</span>
        </div>
      `,
    )
    .join("");
}

async function testAllModels() {
  const button = document.getElementById("testAllModelsButton");
  button.disabled = true;
  document.getElementById("modelTestResults").textContent = "正在测试三个模块的连接…";
  try {
    const response = await fetch("/api/portal/model-settings/test", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(modelSettingsPayload()),
    });
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.detail || "连接测试失败");
    renderModelResults(payload.results);
    return payload.status === "ok";
  } catch (error) {
    document.getElementById("modelTestResults").textContent = error.message;
    return false;
  } finally {
    button.disabled = false;
  }
}

async function saveAllModels() {
  const button = document.getElementById("saveAllModelsButton");
  button.disabled = true;
  try {
    const tested = await testAllModels();
    if (!tested) {
      showToast("存在未通过连接的模块，配置未同步。");
      return;
    }
    const response = await fetch("/api/portal/model-settings/save", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(modelSettingsPayload()),
    });
    const payload = await response.json();
    if (!response.ok) throw new Error(payload.detail || "配置同步失败");
    renderModelResults(payload.results);
    showToast(payload.status === "ok" ? "模型配置已同步到三个模块" : "部分模块同步失败");
    await Promise.all([loadOverview(), loadModelSettings()]);
  } catch (error) {
    document.getElementById("modelTestResults").textContent = error.message;
    showToast(error.message);
  } finally {
    button.disabled = false;
  }
}

async function loadHealth() {
  overallStatusDot.className = "status-dot loading";
  overallStatusText.textContent = "检查服务中";
  try {
    const response = await fetch("/api/portal/health", { cache: "no-store" });
    if (!response.ok) throw new Error("健康检查失败");
    const payload = await response.json();
    state.health = new Map(payload.modules.map((item) => [item.id, item]));
    const online = payload.online_count;
    onlineMetric.textContent = `${online}/3`;
    const overall = online === 3 ? "online" : online > 0 ? "degraded" : "offline";
    overallStatusDot.className = `status-dot ${overall}`;
    overallStatusText.textContent = online === 3 ? "服务运行正常" : `${online}/3 个服务可用`;
    renderModuleCards();
    updateCurrentModuleHealth();
  } catch (error) {
    state.health = new Map(state.modules.map((item) => [item.id, { status: "offline" }]));
    overallStatusDot.className = "status-dot offline";
    overallStatusText.textContent = "服务状态检查失败";
    onlineMetric.textContent = "0/3";
    renderModuleCards();
  }
}

function updateCurrentModuleHealth() {
  if (!state.currentModule) return;
  const health = moduleHealth(state.currentModule.id);
  const badge = document.getElementById("moduleHealth");
  badge.className = `module-health ${health.status}`;
  badge.querySelector("span:last-child").textContent = statusLabel(health.status);
}

function updateNav(path) {
  document.querySelectorAll("[data-route]").forEach((link) => {
    if (link.classList.contains("module-card")) return;
    const route = link.dataset.route;
    const active = route === "/" ? path === "/" : path === route;
    link.classList.toggle("active", active);
  });
}

function showHome(path = "/") {
  state.currentModule = null;
  homeView.classList.remove("hidden");
  moduleView.classList.add("hidden");
  tasksView.classList.add("hidden");
  moduleFrame.removeAttribute("src");
  updateNav(path);
}

function showTaskCenter(path = "/tasks") {
  state.currentModule = null;
  homeView.classList.add("hidden");
  moduleView.classList.add("hidden");
  tasksView.classList.remove("hidden");
  moduleFrame.removeAttribute("src");
  updateNav(path);
  renderTaskCenter();
  if (!state.overview) loadOverview();
}

function showModule(module, path, { refresh = true } = {}) {
  state.currentModule = module;
  homeView.classList.add("hidden");
  moduleView.classList.remove("hidden");
  tasksView.classList.add("hidden");
  document.getElementById("moduleCode").textContent = module.short_name;
  document.getElementById("moduleTitle").textContent = module.name;
  document.getElementById("moduleDescription").textContent = module.description;
  const directButton = document.getElementById("openDirectButton");
  directButton.onclick = () => window.open(module.url, "_blank", "noopener");
  updateNav(path);
  updateCurrentModuleHealth();

  const nextUrl = new URL(`${module.url}/`);
  nextUrl.searchParams.set("embedded", "1");
  const outerParams = new URLSearchParams(window.location.search);
  for (const key of ["job_id", "run_id"]) {
    const value = outerParams.get(key);
    if (value) nextUrl.searchParams.set(key, value);
  }
  const nextSrc = nextUrl.toString();
  if (!refresh && moduleFrame.dataset.moduleId === module.id) return;
  moduleFrame.dataset.moduleId = module.id;
  frameLoading.classList.remove("hidden");
  moduleFrame.classList.remove("ready");
  moduleFrame.src = nextSrc;
}

function route(path = window.location.pathname) {
  const normalized = path.length > 1 ? path.replace(/\/+$/, "") : path;
  if (normalized === "/" || !normalized) {
    showHome("/");
    return;
  }
  if (normalized === "/tasks") {
    showTaskCenter("/tasks");
    return;
  }
  const id = normalized.slice(1);
  const module = moduleById(id);
  if (!module) {
    showToast("没有找到对应模块");
    history.replaceState({}, "", "/");
    showHome("/");
    return;
  }
  showModule(module, `/${id}`);
}

function navigate(path) {
  const target = new URL(path, window.location.origin);
  const nextLocation = `${target.pathname}${target.search}`;
  if (nextLocation === `${window.location.pathname}${window.location.search}`) {
    route(target.pathname);
    return;
  }
  history.pushState({}, "", nextLocation);
  route(target.pathname);
}

document.addEventListener("click", (event) => {
  const link = event.target.closest("[data-route]");
  if (!link || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
  event.preventDefault();
  navigate(link.dataset.route);
});

window.addEventListener("popstate", () => route(window.location.pathname));

moduleFrame.addEventListener("load", () => {
  frameLoading.classList.add("hidden");
  moduleFrame.classList.add("ready");
});

document.getElementById("refreshHealthButton").addEventListener("click", () => {
  loadHealth();
  loadOverview();
});
document.getElementById("refreshOverviewButton").addEventListener("click", loadOverview);
document.getElementById("refreshTaskCenterButton").addEventListener("click", loadOverview);
taskModuleFilter.addEventListener("change", () => {
  state.taskModuleFilter = taskModuleFilter.value;
  renderTaskCenter();
});
taskStatusFilter.addEventListener("change", () => {
  state.taskStatusFilter = taskStatusFilter.value;
  renderTaskCenter();
});
document.getElementById("openModelSettingsButton").addEventListener("click", loadModelSettings);
document.getElementById("closeModelSettingsButton").addEventListener("click", () => {
  document.getElementById("modelSettingsModal").classList.add("hidden");
});
document.getElementById("modelSettingsModal").addEventListener("click", (event) => {
  if (event.target.id === "modelSettingsModal") {
    event.currentTarget.classList.add("hidden");
  }
});
document.getElementById("testAllModelsButton").addEventListener("click", testAllModels);
document.getElementById("saveAllModelsButton").addEventListener("click", saveAllModels);
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") {
    document.getElementById("modelSettingsModal").classList.add("hidden");
  }
});

(async function init() {
  try {
    await loadConfig();
    renderModuleCards();
    route();
    await Promise.all([loadHealth(), loadOverview()]);
  } catch (error) {
    showToast(error.message || "门户初始化失败");
    overallStatusDot.className = "status-dot offline";
    overallStatusText.textContent = "初始化失败";
  }
})();
