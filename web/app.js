const state = {
  view: "chat",
  status: null,
  documents: [],
  sessions: [],
  sessionId: null,
  sending: false,
  uploading: false,
  rebuilding: false,
  deleting: false,
  savingSettings: false,
  testingSettings: false,
  settings: null,
  // Bumped whenever the visible session changes, so an answer that arrives late is not
  // rendered into (or retargeted at) the session the user has moved on to.
  epoch: 0,
  scopedIds: new Set(),
  selectedDocIds: new Set(),
  scopeQuery: "",
  docQuery: "",
  docFilterExt: "",
  docSort: "newest",
  turnRecords: [],
  activeTurnId: null,
  activeDetailIndex: null,
  notesCollapsed: false,
  turnSeq: 0,
  activeReveal: null,
};

const $ = (selector) => document.querySelector(selector);
const esc = (value) => String(value ?? "").replace(/[&<>"']/g, (ch) => ({
  "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
}[ch]));

async function api(path, options = {}) {
  const response = await fetch(path, {
    ...options,
    headers: { "X-RAG-Lite": "1", ...(options.headers || {}) },
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || "请求失败");
  return data;
}

function toast(text, duration = 2600) {
  const node = $("#toast");
  node.textContent = text;
  node.classList.add("show");
  window.clearTimeout(toast.timer);
  toast.timer = window.setTimeout(() => node.classList.remove("show"), duration);
}

function fmtSize(bytes) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

// Appearance: an explicit "light" / "dark" choice wins, otherwise follow the system.
const THEME_KEY = "rag_lite_theme";
const PALETTE_KEY = "rag_lite_palette";
const PALETTES = [
  { id: "pine", name: "松烟朱批", desc: "深松绿 · 素宣 · 朱砂印", swatches: ["#17322B", "#F4F5F1", "#B6311F"] },
  { id: "qinghua", name: "青花蓝印", desc: "石青黛 · 月白宣 · 花青印", swatches: ["#1A2C3E", "#F2F5F8", "#245685"] },
  { id: "songban", name: "宋版檀香", desc: "紫檀褐 · 熟宣米 · 赭红印", swatches: ["#2E221B", "#F6F1E6", "#A63A22"] },
  { id: "mushan", name: "暮山烟雨", desc: "暮山黛 · 藕白笺 · 胭脂印", swatches: ["#292131", "#F5F3F6", "#9A3852"] },
];

function applyPalette(paletteId) {
  const found = PALETTES.find((item) => item.id === paletteId) || PALETTES[0];
  const root = document.documentElement;
  if (found.id === "pine") delete root.dataset.palette;
  else root.dataset.palette = found.id;
  const label = $("#paletteLabel");
  if (label) label.textContent = found.name;
  document.querySelectorAll("#paletteMenu .palette-option").forEach((btn) => {
    const active = btn.dataset.palette === found.id;
    btn.classList.toggle("is-active", active);
    btn.setAttribute("aria-selected", String(active));
  });
}

function closePaletteMenu() {
  const menu = $("#paletteMenu");
  const trigger = $("#paletteTrigger");
  if (menu) menu.classList.add("hidden");
  if (trigger) trigger.setAttribute("aria-expanded", "false");
}

function initPalette() {
  const menu = $("#paletteMenu");
  const trigger = $("#paletteTrigger");
  let saved = "pine";
  try {
    saved = window.localStorage.getItem(PALETTE_KEY) || "pine";
  } catch (error) {
    saved = "pine";
  }
  if (menu) {
    menu.innerHTML = PALETTES.map((p) => `
      <button class="palette-option" type="button" role="option" data-palette="${p.id}" aria-selected="false">
        <span class="palette-swatches" aria-hidden="true">${p.swatches.map((c) => `<i style="background:${c}"></i>`).join("")}</span>
        <span class="palette-info">
          <span class="palette-name">${esc(p.name)}</span>
          <span class="palette-desc">${esc(p.desc)}</span>
        </span>
      </button>`).join("");
    menu.querySelectorAll(".palette-option").forEach((btn) => {
      btn.addEventListener("click", () => {
        const next = btn.dataset.palette;
        try {
          window.localStorage.setItem(PALETTE_KEY, next);
        } catch (error) { /* private mode */ }
        applyPalette(next);
        closePaletteMenu();
      });
    });
  }
  applyPalette(saved);
  trigger?.addEventListener("click", (event) => {
    event.stopPropagation();
    if (!menu) return;
    const willOpen = menu.classList.contains("hidden");
    closeScopeMenu();
    menu.classList.toggle("hidden", !willOpen);
    trigger.setAttribute("aria-expanded", String(willOpen));
  });
}

function systemTheme() {
  return window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}

function applyTheme(theme) {
  const root = document.documentElement;
  if (theme === "light" || theme === "dark") root.dataset.theme = theme;
  else delete root.dataset.theme;
  const toggle = $("#themeToggle");
  if (!toggle) return;
  const effective = theme === "light" || theme === "dark" ? theme : systemTheme();
  toggle.dataset.theme = effective;
  toggle.textContent = effective === "dark" ? "昼读" : "夜读";
  const label = effective === "dark" ? "切换到浅色外观" : "切换到深色外观";
  toggle.setAttribute("aria-label", label);
  toggle.title = label;
}

function initTheme() {
  let saved = null;
  try {
    saved = window.localStorage.getItem(THEME_KEY);
  } catch (error) {
    saved = null;
  }
  applyTheme(saved === "light" || saved === "dark" ? saved : null);
  const toggle = $("#themeToggle");
  if (toggle) {
    toggle.addEventListener("click", () => {
      const current = document.documentElement.dataset.theme || systemTheme();
      const next = current === "dark" ? "light" : "dark";
      try {
        window.localStorage.setItem(THEME_KEY, next);
      } catch (error) {
        // Storage unavailable (private mode): the choice still applies to this page.
      }
      applyTheme(next);
    });
  }
  window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => {
    if (!document.documentElement.dataset.theme) applyTheme(null);
  });
}

function switchView(view) {
  if (view !== "chat") finishActiveReveal();
  state.view = view;
  closeDrawer();
  closeScopeMenu();
  closePaletteMenu();
  document.querySelectorAll(".nav-item").forEach((item) => {
    item.classList.toggle("active", item.dataset.view === view);
  });
  $("#chatView").classList.toggle("hidden", view !== "chat");
  $("#libraryView").classList.toggle("hidden", view !== "library");
  $("#settingsView")?.classList.toggle("hidden", view !== "settings");
  const titles = { chat: "知识问答", library: "资料库", settings: "模型设置" };
  $("#viewTitle").textContent = titles[view] || "知识问答";
  if (view === "library") loadDocuments();
  else if (view === "settings") loadSettings();
  syncNotesReopenBtn();
}

async function loadStatus() {
  try {
    const status = await api("/api/status");
    state.status = status;
    $("#docPill").textContent = status.documents;
    $("#chunkPill").textContent = status.chunks;
    const needsRebuild = status.index_status === "incompatible" || status.index_status === "corrupt";
    $("#sideStatus").textContent = needsRebuild
      ? "索引需重建"
      : (status.documents ? `${status.documents} 篇 · ${status.chunks} 片段` : "知识库为空");
    $("#sideDot").classList.toggle("ok", status.documents > 0 && !needsRebuild);
    const modelName = status.llm_model || "DeepSeek";
    $("#modelHint").textContent = status.has_api_key
      ? `${modelName} + BGE-small-zh · 配置`
      : "BGE-small-zh · 本地检索（配置 API Key）";
    $("#emptyState").dataset.hasDocs = status.documents > 0 ? "1" : "0";
    const banner = $("#indexBanner");
    if (banner) {
      banner.classList.toggle("hidden", !needsRebuild);
      if (needsRebuild && $("#indexBannerText")) {
        $("#indexBannerText").textContent = status.error || "当前索引与新版本模型或分块规则不兼容，点击右侧按钮重建索引即可恢复检索。";
      }
    }
    if (!state.turnRecords.length) renderNotesPane();
  } catch (error) {
    $("#sideStatus").textContent = "连接失败";
  }
}

const PROVIDER_PRESETS = {
  deepseek: { baseUrl: "https://api.deepseek.com", model: "deepseek-flash", deepseekMode: true },
  openai: { baseUrl: "https://api.openai.com/v1", model: "gpt-4o-mini", deepseekMode: false },
  qwen: { baseUrl: "https://dashscope.aliyuncs.com/compatible-mode/v1", model: "qwen-plus", deepseekMode: false },
  ollama: { baseUrl: "http://127.0.0.1:11434/v1", model: "qwen2.5:7b", deepseekMode: false, defaultKey: "ollama" },
};

function syncPresetHighlight() {
  const url = ($("#settingBaseUrl")?.value || "").trim().replace(/\/+$/, "").toLowerCase();
  document.querySelectorAll("#providerPresets .preset-btn").forEach((btn) => {
    const preset = PROVIDER_PRESETS[btn.dataset.preset];
    const match = preset && url === preset.baseUrl.replace(/\/+$/, "").toLowerCase();
    btn.classList.toggle("is-active", Boolean(match));
  });
}

function renderSettings(data) {
  state.settings = data;
  const hasKey = Boolean(data?.has_api_key);
  const tag = $("#settingsModeTag");
  if (tag) {
    tag.textContent = hasKey ? "生成式问答已启用" : "纯本地摘录";
    tag.className = `mode-tag ${hasKey ? "is-grounded" : "is-extractive"}`;
  }
  const badge = $("#settingKeyBadge");
  if (badge) {
    badge.textContent = hasKey ? `已保存：${data.api_key_masked || "••••"}` : "未配置";
    badge.classList.toggle("is-set", hasKey);
  }
  const keyInput = $("#settingApiKey");
  if (keyInput) {
    keyInput.value = "";
    keyInput.type = "password";
    keyInput.placeholder = hasKey
      ? `已配置（${data.api_key_masked || "••••"}），留空则保持不变`
      : "粘贴 API Key，例如 sk-...";
  }
  if ($("#toggleKeyVis")) $("#toggleKeyVis").textContent = "显示";
  if ($("#settingBaseUrl")) $("#settingBaseUrl").value = data?.llm_base_url || "https://api.deepseek.com";
  if ($("#settingModel")) $("#settingModel").value = data?.llm_model || "deepseek-flash";
  if ($("#settingAllowGeneral")) $("#settingAllowGeneral").checked = Boolean(data?.allow_general);
  if ($("#settingDeepseekMode")) $("#settingDeepseekMode").checked = Boolean(data?.deepseek_mode);
  $("#clearKeyBtn")?.classList.toggle("hidden", !hasKey);
  syncPresetHighlight();
}

function showSettingsResult(ok, text) {
  const box = $("#settingsTestResult");
  if (!box) return;
  if (!text) {
    box.classList.add("hidden");
    box.textContent = "";
    return;
  }
  box.textContent = text;
  box.className = `settings-test-result ${ok ? "is-ok" : "is-err"}`;
}

async function loadSettings() {
  showSettingsResult(true, "");
  try {
    const data = await api("/api/settings");
    renderSettings(data);
  } catch (error) {
    toast(error.message);
  }
}

function readSettingsForm({ clearApiKey = false } = {}) {
  return {
    api_key: clearApiKey ? "" : ($("#settingApiKey")?.value || "").trim(),
    clear_api_key: clearApiKey,
    llm_base_url: ($("#settingBaseUrl")?.value || "").trim(),
    llm_model: ($("#settingModel")?.value || "").trim(),
    allow_general: Boolean($("#settingAllowGeneral")?.checked),
    deepseek_mode: Boolean($("#settingDeepseekMode")?.checked),
  };
}

async function saveSettings(event, { clearApiKey = false } = {}) {
  if (event) event.preventDefault();
  if (state.savingSettings) return;
  state.savingSettings = true;
  const saveBtn = $("#saveSettingsBtn");
  const clearBtn = $("#clearKeyBtn");
  if (saveBtn) saveBtn.disabled = true;
  if (clearBtn) clearBtn.disabled = true;
  try {
    const updated = await api("/api/settings", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(readSettingsForm({ clearApiKey })),
    });
    renderSettings(updated);
    await loadStatus();
    const msg = clearApiKey
      ? "已清除 API Key，切回纯本地摘录模式"
      : (updated.has_api_key ? `配置已保存并立即生效（${updated.llm_model}）` : "配置已保存（当前仍为纯本地摘录模式）");
    showSettingsResult(true, msg);
    toast(msg);
  } catch (error) {
    showSettingsResult(false, error.message);
    toast(error.message, 4000);
  } finally {
    state.savingSettings = false;
    if (saveBtn) saveBtn.disabled = false;
    if (clearBtn) clearBtn.disabled = false;
  }
}

async function testSettingsConnection() {
  if (state.testingSettings) return;
  state.testingSettings = true;
  const btn = $("#testSettingsBtn");
  if (btn) btn.disabled = true;
  showSettingsResult(true, "正在测试模型连接…");
  try {
    const res = await api("/api/settings/test", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(readSettingsForm()),
    });
    const msg = `连接成功 · ${res.latency_ms} ms · 模型 ${res.model}`;
    showSettingsResult(true, msg);
    toast(msg);
  } catch (error) {
    showSettingsResult(false, `连接失败：${error.message}`);
  } finally {
    state.testingSettings = false;
    if (btn) btn.disabled = false;
  }
}

function getFilteredDocuments() {
  const q = state.docQuery.trim().toLowerCase();
  const extFilter = state.docFilterExt;
  const filtered = state.documents.filter((doc) => {
    if (extFilter === "__failed__") {
      if (doc.status !== "failed") return false;
    } else if (extFilter) {
      const ext = (doc.extension || "").toLowerCase();
      if (extFilter === ".html" ? (ext !== ".html" && ext !== ".htm") : ext !== extFilter) return false;
    }
    if (q) {
      const hay = `${doc.name || ""} ${doc.extension || ""} ${doc.error || ""}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });
  return filtered.sort((a, b) => {
    if (state.docSort === "name") return String(a.name || "").localeCompare(String(b.name || ""), "zh-CN");
    if (state.docSort === "size") return Number(b.size || 0) - Number(a.size || 0);
    return String(b.created_at || "").localeCompare(String(a.created_at || ""));
  });
}

function syncBatchDeleteUi(filtered = null) {
  const rows = filtered || getFilteredDocuments();
  const count = state.selectedDocIds.size;
  const btn = $("#batchDeleteBtn");
  if (btn) {
    btn.classList.toggle("hidden", count === 0);
    btn.textContent = count > 0 ? `删除所选 (${count})` : "删除所选";
    btn.disabled = state.deleting || count === 0;
  }
  const selectAll = $("#selectAllDocs");
  if (selectAll) {
    const visibleSelected = rows.filter((doc) => state.selectedDocIds.has(doc.id)).length;
    selectAll.disabled = rows.length === 0;
    selectAll.checked = rows.length > 0 && visibleSelected === rows.length;
    selectAll.indeterminate = visibleSelected > 0 && visibleSelected < rows.length;
  }
}

function renderDocuments() {
  const list = $("#docList");
  if (!list) return;
  if (!state.documents.length) {
    state.selectedDocIds.clear();
    syncBatchDeleteUi([]);
    list.innerHTML = '<div class="empty-docs">还没有文档，先在上方添加一份资料。</div>';
    $("#librarySub").textContent = "还没有文档，先添加一份资料。";
    return;
  }
  const filtered = getFilteredDocuments();
  const total = state.documents.length;
  $("#librarySub").textContent = filtered.length === total
    ? `${total} 篇文档，内容已在本机建立索引。`
    : `共 ${total} 篇文档，当前筛选显示 ${filtered.length} 篇。`;
  syncBatchDeleteUi(filtered);
  if (!filtered.length) {
    list.innerHTML = '<div class="empty-docs">没有匹配当前搜索或筛选条件的文档。<div style="margin-top:10px"><button class="mini-btn" type="button" id="resetDocFilter">重置筛选</button></div></div>';
    $("#resetDocFilter")?.addEventListener("click", () => {
      state.docQuery = "";
      state.docFilterExt = "";
      if ($("#docSearch")) $("#docSearch").value = "";
      if ($("#docFilterExt")) $("#docFilterExt").value = "";
      renderDocuments();
    });
    return;
  }
  const statusText = { ready: "已索引", failed: "失败" };
  list.innerHTML = filtered.map((doc) => {
    const stateClass = doc.status === "ready" ? "" : doc.status === "failed" ? "failed" : "pending";
    const reason = doc.status === "failed" && doc.error ? ` · ${esc(doc.error)}` : "";
    const ext = doc.extension.replace(".", "").toLowerCase();
    const checked = state.selectedDocIds.has(doc.id);
    return `
    <div class="doc-row ${checked ? "is-selected" : ""}">
      <input type="checkbox" class="doc-check" data-id="${esc(doc.id)}" ${checked ? "checked" : ""} aria-label="选择 ${esc(doc.name)}" />
      <div class="doc-icon" data-ext="${esc(ext)}">${esc(ext)}</div>
      <div class="doc-info">
        <div class="doc-name" title="${esc(doc.name)}">${esc(doc.name)}</div>
        <div class="doc-meta" title="${esc(doc.error || "")}">${fmtSize(doc.size)} · ${new Date(doc.created_at).toLocaleString("zh-CN")}${reason}</div>
      </div>
      <span class="doc-status ${stateClass}" title="${esc(doc.error || "")}">${esc(statusText[doc.status] || "处理中")}</span>
      <button class="doc-delete" type="button" data-id="${esc(doc.id)}" title="删除" aria-label="删除 ${esc(doc.name)}">删除</button>
    </div>`;
  }).join("");
  list.querySelectorAll(".doc-check").forEach((box) => {
    box.addEventListener("change", () => {
      const id = box.dataset.id;
      if (box.checked) state.selectedDocIds.add(id);
      else state.selectedDocIds.delete(id);
      box.closest(".doc-row")?.classList.toggle("is-selected", box.checked);
      syncBatchDeleteUi();
    });
  });
  list.querySelectorAll(".doc-delete").forEach((button) => {
    button.addEventListener("click", () => deleteDocument(button.dataset.id, button));
  });
}

async function loadDocuments() {
  try {
    state.documents = await api("/api/documents");
    const existing = new Set(state.documents.map((doc) => doc.id));
    for (const id of [...state.selectedDocIds]) {
      if (!existing.has(id)) state.selectedDocIds.delete(id);
    }
    renderDocuments();
    syncSourceScope();
  } catch (error) {
    toast(error.message);
  }
}

const DEFAULT_SCOPE_LABEL = "全部资料";
const DEFAULT_SCOPE_HINT = "提问提到文件名时自动精读";

function closeScopeMenu() {
  const menu = $("#scopeMenu");
  const trigger = $("#scopeTrigger");
  if (!menu || menu.classList.contains("hidden")) return;
  menu.classList.add("hidden");
  trigger?.setAttribute("aria-expanded", "false");
}

function renderScopeOptions() {
  const listWrap = $("#scopeOptionsList");
  if (!listWrap) return;
  const ready = state.documents.filter((doc) => doc.status === "ready");
  const q = state.scopeQuery.trim().toLowerCase();
  const filtered = (q ? ready.filter((doc) => (doc.name || "").toLowerCase().includes(q)) : ready)
    .slice()
    .sort((a, b) => Number(state.scopedIds.has(b.id)) - Number(state.scopedIds.has(a.id)));
  const rows = [];
  if (!q) {
    const allSelected = state.scopedIds.size === 0;
    rows.push(`<button class="scope-option ${allSelected ? "selected" : ""}" type="button" role="option" aria-selected="${allSelected}" data-id="" title="${DEFAULT_SCOPE_LABEL}">
      <span class="scope-check" aria-hidden="true">${allSelected ? "✓" : ""}</span>
      <span class="scope-option-label">${DEFAULT_SCOPE_LABEL}<span class="scope-option-hint">${DEFAULT_SCOPE_HINT}</span></span>
    </button>`);
  }
  for (const doc of filtered) {
    const selected = state.scopedIds.has(doc.id);
    rows.push(`<button class="scope-option ${selected ? "selected" : ""}" type="button" role="option" aria-selected="${selected}" data-id="${esc(doc.id)}" title="${esc(doc.name)}">
      <span class="scope-check" aria-hidden="true">${selected ? "✓" : ""}</span>
      <span class="scope-option-label">${esc(doc.name)}</span>
    </button>`);
  }
  listWrap.innerHTML = rows.length ? rows.join("") : '<div class="scope-empty">未找到匹配的文档</div>';
  listWrap.querySelectorAll(".scope-option").forEach((option) => {
    option.addEventListener("click", (event) => {
      event.stopPropagation();
      const id = option.dataset.id || "";
      if (!id) {
        state.scopedIds.clear();
        state.scopeQuery = "";
        closeScopeMenu();
      } else if (state.scopedIds.has(id)) {
        state.scopedIds.delete(id);
      } else {
        state.scopedIds.add(id);
      }
      const select = $("#sourceScope");
      if (select) select.value = [...state.scopedIds][0] || "";
      updateScopeUi();
      renderScopeOptions();
    });
  });
}

function renderScopeMenu() {
  const menu = $("#scopeMenu");
  if (!menu) return;
  if (!menu.querySelector("#scopeSearch")) {
    menu.innerHTML = `
      <div class="scope-search-wrap">
        <input type="search" id="scopeSearch" class="scope-search" placeholder="搜索文档名称（支持多选）…" aria-label="搜索限定资料" />
      </div>
      <div class="scope-options-list" id="scopeOptionsList"></div>`;
    const searchInput = $("#scopeSearch");
    searchInput?.addEventListener("click", (event) => event.stopPropagation());
    searchInput?.addEventListener("input", () => {
      state.scopeQuery = searchInput.value;
      renderScopeOptions();
    });
  }
  const searchInput = $("#scopeSearch");
  if (searchInput && searchInput.value !== state.scopeQuery) searchInput.value = state.scopeQuery;
  renderScopeOptions();
}

function syncSourceScope() {
  const select = $("#sourceScope");
  if (!select) return;
  const ready = state.documents.filter((doc) => doc.status === "ready");
  const readySet = new Set(ready.map((doc) => doc.id));
  for (const id of [...state.scopedIds]) {
    if (!readySet.has(id)) state.scopedIds.delete(id);
  }
  select.innerHTML = [
    `<option value="">${DEFAULT_SCOPE_LABEL}</option>`,
    ...ready.map((doc) => `<option value="${esc(doc.id)}">${esc(doc.name)}</option>`),
  ].join("");
  const firstScoped = [...state.scopedIds][0] || "";
  select.value = firstScoped;
  updateScopeUi();
}

function updateScopeUi() {
  const select = $("#sourceScope");
  const readyById = new Map(state.documents.map((doc) => [doc.id, doc.name]));
  const ids = [...state.scopedIds];
  if (!ids.length && select?.value) {
    state.scopedIds.add(select.value);
    ids.push(select.value);
  }
  const scoped = ids.length > 0;
  const textNode = $("#scopeText");
  const trigger = $("#scopeTrigger");
  if (textNode) {
    if (!scoped) {
      textNode.textContent = DEFAULT_SCOPE_LABEL;
      trigger?.setAttribute("title", DEFAULT_SCOPE_LABEL);
    } else if (ids.length === 1) {
      const name = readyById.get(ids[0]) || select?.selectedOptions?.[0]?.textContent || DEFAULT_SCOPE_LABEL;
      textNode.textContent = name;
      trigger?.setAttribute("title", name);
    } else {
      const names = ids.map((id) => readyById.get(id) || id);
      textNode.textContent = `已选 ${ids.length} 篇资料`;
      trigger?.setAttribute("title", names.join("、"));
    }
  }
  $("#scopeBar")?.classList.toggle("is-scoped", scoped);
  $("#clearScope")?.classList.toggle("hidden", !scoped);
}

async function deleteDocument(id, button = null) {
  if (button?.disabled || state.deleting) return;
  if (!window.confirm("确定从知识库删除这份文档吗？原件会移入回收目录。")) return;
  state.deleting = true;
  if (button) button.disabled = true;
  try {
    await api(`/api/documents/${encodeURIComponent(id)}`, { method: "DELETE" });
    state.selectedDocIds.delete(id);
    toast("已删除并更新索引");
    await loadDocuments();
    await loadStatus();
  } catch (error) {
    if (button) button.disabled = false;
    toast(error.message);
  } finally {
    state.deleting = false;
    syncBatchDeleteUi();
  }
}

async function batchDeleteDocuments() {
  const ids = [...state.selectedDocIds];
  if (!ids.length || state.deleting) return;
  if (!window.confirm(`确定从知识库批量删除已选的 ${ids.length} 篇文档吗？原件会移入回收目录。`)) return;
  state.deleting = true;
  syncBatchDeleteUi();
  toast(`正在删除 ${ids.length} 篇文档并更新索引…`, 60000);
  try {
    const res = await api("/api/documents/batch-delete", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ document_ids: ids }),
    });
    state.selectedDocIds.clear();
    toast(`已批量删除 ${res.deleted ?? ids.length} 篇文档并更新索引`);
    await loadDocuments();
    await loadStatus();
  } catch (error) {
    toast(error.message, 5000);
  } finally {
    state.deleting = false;
    syncBatchDeleteUi();
  }
}

async function triggerRebuild() {
  if (state.rebuilding) return;
  state.rebuilding = true;
  const btn = $("#rebuildBtn");
  const bannerBtn = $("#bannerRebuildBtn");
  if (btn) btn.disabled = true;
  if (bannerBtn) bannerBtn.disabled = true;
  toast("正在重建索引，请稍候…", 180000);
  try {
    await api("/api/rebuild", { method: "POST" });
    toast("索引已重建");
    await loadStatus();
    await loadDocuments();
  } catch (error) {
    toast(error.message, 5000);
  } finally {
    state.rebuilding = false;
    if (btn) btn.disabled = false;
    if (bannerBtn) bannerBtn.disabled = false;
  }
}

function showUploadReport(summary, details) {
  const panel = $("#uploadReport");
  if (!panel) return;
  if (!details.length) {
    panel.classList.add("hidden");
    panel.innerHTML = "";
    return;
  }
  panel.innerHTML = `
    <div class="upload-report-head">
      <span>${esc(summary)}</span>
      <button type="button" class="upload-report-close" id="closeUploadReport">收起</button>
    </div>
    <ul class="upload-report-list">${details.map((line) => `<li>${esc(line)}</li>`).join("")}</ul>`;
  panel.classList.remove("hidden");
  $("#closeUploadReport")?.addEventListener("click", () => {
    panel.classList.add("hidden");
    panel.innerHTML = "";
  });
}

const MAX_SINGLE_FILE_BYTES = 20 * 1024 * 1024;
const MAX_BATCH_BYTES = 55 * 1024 * 1024;
const MAX_BATCH_FILES = 35;

async function uploadFiles(files) {
  if (!files || !files.length) return;
  if (state.uploading) {
    toast("正在导入上一批文件，请稍候…");
    return;
  }
  state.uploading = true;
  const chooseBtn = $("#chooseFiles");
  if (chooseBtn) chooseBtn.disabled = true;
  const list = [...files];
  const valid = [];
  const localFailures = [];
  for (const file of list) {
    if (file.size === 0) {
      localFailures.push(`${file.name} — 文件为空`);
    } else if (file.size > MAX_SINGLE_FILE_BYTES) {
      localFailures.push(`${file.name} — 超过单文件 20 MB 限制（${fmtSize(file.size)}）`);
    } else {
      valid.push(file);
    }
  }
  const batches = [];
  let current = [];
  let currentBytes = 0;
  for (const file of valid) {
    if (current.length && (current.length >= MAX_BATCH_FILES || currentBytes + file.size > MAX_BATCH_BYTES)) {
      batches.push(current);
      current = [];
      currentBytes = 0;
    }
    current.push(file);
    currentBytes += file.size;
  }
  if (current.length) batches.push(current);

  const importedAll = [];
  try {
    for (let i = 0; i < batches.length; i += 1) {
      const batch = batches[i];
      const form = new FormData();
      batch.forEach((file) => form.append("files", file));
      toast(
        batches.length > 1
          ? `正在导入第 ${i + 1} / ${batches.length} 批（共 ${valid.length} 篇）…`
          : "正在解析并建立索引…",
        60000
      );
      const imported = await api("/api/documents", { method: "POST", body: form });
      importedAll.push(...imported);
    }
    const serverFailures = importedAll
      .filter((item) => item.status !== "ready")
      .map((item) => `${item.uploaded_name || item.name || "未命名文件"} — ${item.error || "导入失败"}`);
    const duplicates = importedAll
      .filter((item) => item.status === "ready" && item.duplicate)
      .map((item) => {
        const up = item.uploaded_name || item.name;
        return up !== item.name
          ? `${up} — 与已有文档内容完全相同，已沿用「${item.name}」`
          : `${up} — 已存在相同文档，跳过重复索引`;
      });
    const okCount = importedAll.filter((item) => item.status === "ready" && !item.duplicate).length;
    const allNotes = [...localFailures, ...serverFailures, ...duplicates];
    const failCount = localFailures.length + serverFailures.length;
    if (allNotes.length) {
      const summary = `导入完成：新增 ${okCount} 篇${duplicates.length ? `，重复 ${duplicates.length} 篇` : ""}${failCount ? `，失败 ${failCount} 篇` : ""}`;
      toast(summary, 5000);
      showUploadReport(summary, allNotes);
    } else {
      showUploadReport("", []);
      toast(`已导入 ${okCount} 篇文档`);
    }
    await loadDocuments();
    await loadStatus();
  } catch (error) {
    toast(error.message, 5000);
  } finally {
    state.uploading = false;
    if (chooseBtn) chooseBtn.disabled = false;
    $("#fileInput").value = "";
  }
}

async function loadSessions() {
  try {
    state.sessions = await api("/api/sessions");
    const list = $("#sessionList");
    if (!state.sessions.length) {
      list.innerHTML = '<div class="session-empty">还没有会话</div>';
      return;
    }
    list.innerHTML = state.sessions.map((item) => {
      const title = item.title || "新会话";
      const count = Number(item.message_count || 0);
      return `
      <button class="session-item ${item.id === state.sessionId ? "active" : ""}" type="button" data-id="${esc(item.id)}" title="${esc(title)}">
        <span class="session-title">${esc(title)}</span>
        ${count ? `<span class="session-meta">${count} 条消息</span>` : ""}
      </button>`;
    }).join("");
    list.querySelectorAll(".session-item").forEach((button) => {
      button.addEventListener("click", () => openSession(button.dataset.id));
    });
  } catch (error) { /* keep quiet */ }
}

async function newChat() {
  state.epoch += 1;
  cancelActiveReveal();
  try {
    const data = await api("/api/sessions", { method: "POST" });
    state.sessionId = data.id;
    $("#messages").innerHTML = "";
    $("#emptyState").classList.remove("hidden");
    resetTurnRecords();
    closeDrawer();
    switchView("chat");
    await loadSessions();
  } catch (error) { toast(error.message); }
}

async function openSession(id) {
  state.epoch += 1;
  cancelActiveReveal();
  const epoch = state.epoch;
  try {
    state.sessionId = id;
    const messages = await api(`/api/sessions/${encodeURIComponent(id)}`);
    if (epoch !== state.epoch) return;
    closeMobileSidebar();
    closeDrawer();
    switchView("chat");
    $("#emptyState").classList.toggle("hidden", messages.length > 0);
    const list = $("#messages");
    list.innerHTML = "";
    resetTurnRecords();
    let lastUserQuestion = "";
    for (const message of messages) {
      if (message.role === "user") {
        lastUserQuestion = message.content || "";
        list.insertAdjacentHTML("beforeend", messageHtml("user", message.content));
      } else {
        appendAssistant(message.content, message.results || [], message, {
          scroll: false,
          fresh: false,
          question: lastUserQuestion,
          autoSelect: false,
        });
      }
    }
    if (state.turnRecords.length) {
      selectTurn(state.turnRecords[state.turnRecords.length - 1].id, { fresh: false });
    } else {
      renderNotesPane();
      syncNotesReopenBtn();
    }
    scrollBottom();
    await loadSessions();
  } catch (error) { toast(error.message); }
}

// Answers are rendered into structured blocks so each citation aligns to its own block/row.
function answerLines(html) {
  return html.split("\n").map((line) => (line.trim()
    ? `<p class="line">${line}</p>`
    : '<p class="line gap" aria-hidden="true"></p>')).join("");
}

function messageHtml(role, content, { fresh = false } = {}) {
  const label = role === "user" ? "问" : "答";
  return `<div class="msg msg-${role}${fresh ? " is-fresh" : ""}"><div class="msg-label">${label}</div><div class="bubble">${answerLines(esc(content))}</div></div>`;
}

function flashCopied(button, defaultLabel) {
  if (!button) return;
  button.classList.add("is-copied");
  button.textContent = "已复制 ✓";
  window.clearTimeout(button._copyTimer);
  button._copyTimer = window.setTimeout(() => {
    button.classList.remove("is-copied");
    button.textContent = defaultLabel;
  }, 1600);
}

function cleanSnippet(text) {
  return String(text || "")
    .replace(/!\[[^\]]*\]\([^)]*\)/g, "")
    .replace(/\[([^\]]+)\]\([^)]*\)/g, "$1")
    .replace(/(^|\n)\s*#{1,6}\s+/g, "$1")
    .replace(/[*`_~]+/g, "")
    .replace(/\s+/g, " ")
    .trim();
}

function renderInline(raw, citeFn) {
  const tokens = [];
  const stash = (html) => {
    const token = `\u0000TOK${tokens.length}\u0000`;
    tokens.push(html);
    return token;
  };
  let text = String(raw || "")
    .replace(/`([^`\n]+)`/g, (_, code) => stash(`<code class="md-code">${esc(code)}</code>`))
    .replace(/!\[([^\]]*)\]\([^)]*\)/g, (_, alt) => (alt.trim() ? stash(`<span class="md-code">图：${esc(alt.trim())}</span>`) : ""))
    .replace(/\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)/g, (_, label, url) => stash(`<a class="md-link" href="${esc(url)}" target="_blank" rel="noopener noreferrer">${esc(label)}</a>`))
    .replace(/\[([^\]]+)\]\([^)]*\)/g, "$1")
    .replace(/(?<!\\)\$(?!\s)([^$\n]+?)(?<!\s)\$/g, (full, expr) => {
      const trimmed = expr.trim();
      if (/^\d[\d,._]*(?:\s*[KMBTkmbt万亿元%])?(?:\)|\s|[，。、；：,;!！?？]|$)/.test(trimmed)) return full;
      if (/[\u4e00-\u9fff]/.test(trimmed)) return full;
      return stash(`<span class="md-math-inline">${esc(trimmed)}</span>`);
    });
  text = esc(text);
  text = text.replace(/\*\*([^*\n]+?)\*\*/g, "<strong>$1</strong>");
  text = text.replace(/(^|[^\w*])\*([^*\n]+?)\*(?!\*)/g, "$1<em>$2</em>");
  text = text.replace(/[ \t]*\[([0-9a-f]{64})\]/g, (match, id) => citeFn(id));
  text = text.replace(/\u0000TOK(\d+)\u0000/g, (_, idx) => tokens[Number(idx)] || "");
  return text;
}

function parseTableRow(line) {
  const trimmed = line.trim().replace(/^\|/, "").replace(/\|$/, "");
  return trimmed.split("|").map((cell) => cell.trim());
}

function isTableSeparator(line) {
  return /^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)+\|?\s*$/.test(line);
}

function renderMarkdown(raw, citeFn) {
  const lines = String(raw || "").replace(/\r\n/g, "\n").split("\n");
  const blocks = [];
  let i = 0;

  while (i < lines.length) {
    const line = lines[i];
    const trimmed = line.trim();
    if (!trimmed) { i += 1; continue; }

    // Fenced code block
    const fence = trimmed.match(/^```([A-Za-z0-9_+-]*)\s*$/);
    if (fence) {
      const lang = fence[1] || "code";
      const codeLines = [];
      i += 1;
      while (i < lines.length && !lines[i].trim().startsWith("```")) {
        codeLines.push(lines[i]);
        i += 1;
      }
      if (i < lines.length) i += 1;
      const codeText = codeLines.join("\n");
      blocks.push(
        `<div class="answer-block md-pre-wrap">`
        + `<div class="md-pre-bar"><span>${esc(lang)}</span>`
        + `<button class="md-pre-copy" type="button" data-copy="${esc(codeText)}">复制</button></div>`
        + `<pre class="md-pre">${esc(codeText)}</pre></div>`
      );
      continue;
    }

    // Markdown table
    if (line.includes("|") && i + 1 < lines.length && isTableSeparator(lines[i + 1])) {
      const headers = parseTableRow(line);
      i += 2;
      const rows = [];
      while (i < lines.length && lines[i].trim() && lines[i].includes("|")) {
        rows.push(parseTableRow(lines[i]));
        i += 1;
      }
      const thead = `<thead><tr>${headers.map((h) => `<th>${renderInline(h, citeFn)}</th>`).join("")}</tr></thead>`;
      const tbody = `<tbody>${rows.map((r) => `<tr>${headers.map((_, col) => `<td>${renderInline(r[col] || "", citeFn)}</td>`).join("")}</tr>`).join("")}</tbody>`;
      blocks.push(`<div class="answer-block md-table-wrap"><table class="md-table">${thead}${tbody}</table></div>`);
      continue;
    }

    // Display math block ($$ ... $$)
    if (trimmed.startsWith("$$")) {
      const singleLine = trimmed.match(/^\$\$(.+)\$\$$/);
      if (singleLine) {
        blocks.push(`<div class="answer-block md-math">${esc(singleLine[1].trim())}</div>`);
        i += 1;
        continue;
      }
      const mathLines = [];
      const firstRest = trimmed.slice(2).trim();
      if (firstRest) mathLines.push(firstRest);
      i += 1;
      while (i < lines.length && !lines[i].trim().endsWith("$$")) {
        mathLines.push(lines[i]);
        i += 1;
      }
      if (i < lines.length) {
        const lastPart = lines[i].trim().slice(0, -2).trim();
        if (lastPart) mathLines.push(lastPart);
        i += 1;
      }
      blocks.push(`<div class="answer-block md-math">${esc(mathLines.join("\n").trim())}</div>`);
      continue;
    }

    // Heading
    const heading = trimmed.match(/^#{1,6}\s+(.+)$/);
    if (heading) {
      blocks.push(`<h3 class="answer-block md-h3">${renderInline(heading[1], citeFn)}</h3>`);
      i += 1;
      continue;
    }

    // Blockquote
    if (trimmed.startsWith(">")) {
      const quoteLines = [];
      while (i < lines.length && lines[i].trim().startsWith(">")) {
        quoteLines.push(lines[i].trim().replace(/^>\s?/, ""));
        i += 1;
      }
      blocks.push(`<blockquote class="answer-block md-quote">${quoteLines.map((q) => renderInline(q, citeFn)).join("<br>")}</blockquote>`);
      continue;
    }

    // Unordered list
    if (/^[-*•·]\s+/.test(trimmed)) {
      const items = [];
      while (i < lines.length && /^[-*•·]\s+/.test(lines[i].trim())) {
        items.push(lines[i].trim().replace(/^[-*•·]\s+/, ""));
        i += 1;
      }
      blocks.push(`<ul class="answer-block md-list">${items.map((it) => `<li>${renderInline(it, citeFn)}</li>`).join("")}</ul>`);
      continue;
    }

    // Ordered list
    if (/^\d+\.\s+/.test(trimmed)) {
      const items = [];
      while (i < lines.length && /^\d+\.\s+/.test(lines[i].trim())) {
        items.push(lines[i].trim().replace(/^\d+\.\s+/, ""));
        i += 1;
      }
      blocks.push(`<ol class="answer-block md-list">${items.map((it) => `<li>${renderInline(it, citeFn)}</li>`).join("")}</ol>`);
      continue;
    }

    // Paragraph (also detects "核心结论：" / "结论：" lead block)
    const paraLines = [];
    while (
      i < lines.length
      && lines[i].trim()
      && !/^```/.test(lines[i].trim())
      && !lines[i].trim().startsWith("$$")
      && !/^#{1,6}\s+/.test(lines[i].trim())
      && !lines[i].trim().startsWith(">")
      && !/^[-*•·]\s+/.test(lines[i].trim())
      && !/^\d+\.\s+/.test(lines[i].trim())
      && !(lines[i].includes("|") && i + 1 < lines.length && isTableSeparator(lines[i + 1]))
    ) {
      paraLines.push(lines[i].trim());
      i += 1;
    }
    const paraText = paraLines.join("\n");
    const leadMatch = paraText.match(/^(核心结论|结论|总结)\s*[：:]\s*([\s\S]+)$/);
    if (leadMatch && blocks.length === 0) {
      blocks.push(
        `<div class="answer-block answer-lead"><span class="answer-lead-kicker">${esc(leadMatch[1])}</span>`
        + `${renderInline(leadMatch[2], citeFn).replace(/\n/g, "<br>")}</div>`
      );
    } else {
      blocks.push(`<p class="answer-block md-p">${renderInline(paraText, citeFn).replace(/\n/g, "<br>")}</p>`);
    }
  }

  return blocks.join("") || '<p class="answer-block md-p">没有生成回答。</p>';
}

function renderExtractive(raw, list, shown, citeFn) {
  const lines = String(raw || "").split("\n").map((l) => l.trim()).filter(Boolean);
  if (!lines.length || !lines[0].startsWith("根据知识库资料")) return null;
  const bullets = lines.slice(1).filter((l) => l.startsWith("· "));
  if (!bullets.length) return null;

  const cards = bullets.map((line) => {
    const bodyRaw = line.slice(2).trim();
    const idMatch = bodyRaw.match(/\[([0-9a-f]{64})\]\s*$/);
    const id = idMatch ? idMatch[1] : "";
    const idx = id ? list.findIndex((item) => item.chunk_id === id) : -1;
    const item = idx >= 0 && idx < shown.length ? shown[idx] : null;
    let sentence = idMatch ? bodyRaw.slice(0, idMatch.index).trim() : bodyRaw;
    if (item && item.document_name) {
      // Remove redundant trailing "（filename · 第X页）" even when filename contains full-width parens.
      const escapedName = item.document_name.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
      sentence = sentence
        .replace(new RegExp(`（${escapedName}(?:\\s*·\\s*第\\s*\\d+\\s*页)?）\\s*$`), "")
        .trim();
    } else if (item) {
      sentence = sentence.replace(/（[^（）]+）\s*$/, "").trim();
    }
    const metaText = item
      ? `${esc(item.document_name)}${item.page ? ` · 第 ${item.page} 页` : ""} · 相关度 ${Number(item.score).toFixed(2)}`
      : "知识库摘录";
    const chipHtml = id ? citeFn(id) : "";
    return (
      `<div class="extractive-item" ${idx >= 0 ? `data-index="${idx}"` : ""}>`
      + `<div class="extractive-meta"><span>${metaText}</span>${chipHtml}</div>`
      + `<div class="extractive-body">${renderInline(sentence, citeFn)}</div>`
      + `</div>`
    );
  });

  return (
    `<p class="extractive-intro">已从知识库定位到 ${cards.length} 处最相关原文摘录（<button class="inline-link-btn" type="button" data-action="go-settings">配置 API Key</button> 后可自动综合生成回答）：</p>`
    + `<div class="answer-block extractive-list">${cards.join("")}</div>`
  );
}

// 右侧独立朱批旁注栏（宽屏）与窄屏内联脚注联动
const NOTES_COLLAPSED_KEY = "rag_lite_notes_collapsed";
const NOTES_WIDE_QUERY = "(min-width: 1081px)";

function isWideNotesMode() {
  return window.matchMedia(NOTES_WIDE_QUERY).matches;
}

function getActiveTurn() {
  return state.turnRecords.find((record) => record.id === state.activeTurnId) || null;
}

function syncNotesReopenBtn() {
  const btn = $("#reopenNotesBtn");
  const label = $("#reopenNotesLabel");
  if (!btn) return;
  const show = state.view === "chat" && state.notesCollapsed;
  btn.classList.toggle("hidden", !show);
  const active = getActiveTurn();
  const count = active ? (active.citedList.length || active.list.length) : 0;
  btn.classList.toggle("has-notes", count > 0);
  if (label) {
    label.textContent = count > 0 ? `展开旁注 · ${count}` : "展开旁注";
  }
}

function setNotesCollapsed(collapsed, { persist = true } = {}) {
  state.notesCollapsed = Boolean(collapsed);
  $("#chatView")?.classList.toggle("is-notes-collapsed", state.notesCollapsed);
  if (persist) {
    try {
      window.localStorage.setItem(NOTES_COLLAPSED_KEY, state.notesCollapsed ? "1" : "0");
    } catch (error) { /* private mode */ }
  }
  syncNotesReopenBtn();
}

function initNotesPane() {
  let saved = false;
  try {
    saved = window.localStorage.getItem(NOTES_COLLAPSED_KEY) === "1";
  } catch (error) {
    saved = false;
  }
  setNotesCollapsed(saved, { persist: false });
  $("#collapseNotesBtn")?.addEventListener("click", () => setNotesCollapsed(true));
  $("#reopenNotesBtn")?.addEventListener("click", () => setNotesCollapsed(false));
  window.matchMedia(NOTES_WIDE_QUERY).addEventListener("change", (event) => {
    if (event.matches) closeDrawer();
    syncNotesReopenBtn();
  });
  renderNotesPane();
}

function bindCodeCopyButtons(root) {
  root.querySelectorAll(".md-pre-copy").forEach((btn) => {
    btn.addEventListener("click", () => {
      const code = btn.dataset.copy || "";
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(code).then(() => {
          flashCopied(btn, "复制");
          toast("已复制代码片段");
        }).catch(() => toast("复制失败"));
      }
    });
  });
}

function clearTurnHighlights() {
  document.querySelectorAll("#messages .is-active, #notesBody .is-active").forEach((node) => {
    node.classList.remove("is-active");
  });
}

function applyDetailHighlight() {
  const active = getActiveTurn();
  if (!active || state.activeDetailIndex === null) return;
  active.container
    .querySelectorAll(`.citation[data-index="${state.activeDetailIndex}"], .extractive-item[data-index="${state.activeDetailIndex}"]`)
    .forEach((node) => node.classList.add("is-active"));
}

function setActiveCross(turn, index, on) {
  if (!turn) return;
  const keepDetail = turn.id === state.activeTurnId && state.activeDetailIndex === index;
  const effective = on || keepDetail;
  turn.container
    .querySelectorAll(`[data-index="${index}"]`)
    .forEach((node) => node.classList.toggle("is-active", effective));
  if (turn.id === state.activeTurnId) {
    $("#notesBody")
      ?.querySelectorAll(`[data-index="${index}"]`)
      .forEach((node) => node.classList.toggle("is-active", effective));
  }
}

function focusInlineSource(container, index) {
  const card = container.querySelector(`.msg-inline-sources .source-card[data-index="${index}"]`);
  if (!card) return;
  container.querySelectorAll(".is-active").forEach((node) => node.classList.remove("is-active"));
  container.querySelectorAll(`[data-index="${index}"]`).forEach((node) => node.classList.add("is-active"));
  card.scrollIntoView({ behavior: "smooth", block: "nearest" });
  window.clearTimeout(focusInlineSource.timer);
  focusInlineSource.timer = window.setTimeout(() => {
    container.querySelectorAll(`[data-index="${index}"]`).forEach((node) => node.classList.remove("is-active"));
  }, 2400);
}

function syncTurnButtons() {
  state.turnRecords.forEach((record) => {
    const linked = record.id === state.activeTurnId;
    record.container.classList.toggle("is-focused-turn", linked && state.turnRecords.length > 1);
    const btn = record.container.querySelector(".notes-turn-btn");
    if (btn) {
      btn.classList.toggle("is-linked", linked);
      btn.setAttribute("aria-pressed", String(linked));
    }
  });
}

function resetTurnRecords() {
  state.turnRecords = [];
  state.activeTurnId = null;
  state.activeDetailIndex = null;
  renderNotesPane();
  syncNotesReopenBtn();
}

function selectTurn(turnId, { detailIndex = null, fresh = false, expand = false, scrollTurn = false } = {}) {
  const record = state.turnRecords.find((item) => item.id === turnId) || null;
  clearTurnHighlights();
  state.activeTurnId = record ? record.id : null;
  state.activeDetailIndex = (record && detailIndex !== null && record.list[detailIndex]) ? detailIndex : null;
  if (expand && state.notesCollapsed && isWideNotesMode()) {
    setNotesCollapsed(false);
  }
  syncTurnButtons();
  renderNotesPane({ fresh });
  applyDetailHighlight();
  syncNotesReopenBtn();
  if (scrollTurn && record) {
    record.container.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }
}

function openSourceInspect(record, index, trigger) {
  if (!record || !record.list[index]) return;
  if (isWideNotesMode()) {
    selectTurn(record.id, { detailIndex: index, expand: true });
    return;
  }
  focusInlineSource(record.container, index);
  openDrawer(record.list[index], trigger);
}

function buildSourceCardHtml(item, index, cited, railOrder = 0) {
  return `
    <button class="source-card ${cited ? "is-cited" : ""}" type="button" data-index="${index}" style="--i:${railOrder}" title="点击对照原文">
      <div class="source-head">
        <span class="source-index">${index + 1}</span>
        <span class="source-name">${esc(item.document_name)}${item.page ? ` · 第 ${item.page} 页` : ""}</span>
        <span class="source-score">${Number(item.score).toFixed(2)}</span>
      </div>
      <div class="source-text">${esc(cleanSnippet(item.text))}</div>
      <div class="source-foot">对照原文片段 →</div>
    </button>`;
}

function buildExtraSourcesHtml(extraList, open = false) {
  const label = open
    ? `延伸参考 · ${extraList.length} 条相关片段（点击收起）`
    : `延伸参考 · ${extraList.length} 条相关片段（未直接引用，点击展开）`;
  return `
    <div class="extra-sources${open ? " is-open" : ""}">
      <button class="extra-toggle" type="button" aria-expanded="${open ? "true" : "false"}">
        <span class="extra-arrow" aria-hidden="true">▸</span>
        <span class="extra-label">${label}</span>
      </button>
      <div class="extra-collapse">
        <div class="extra-collapse-inner">
          <div class="extra-grid">
            ${extraList.map(({ item, index }) => `
              <button class="extra-card" type="button" data-extra="${index}" title="点击对照原文">
                <div class="source-head">
                  <span class="source-index" style="color:var(--graphite)">${index + 1}</span>
                  <span class="source-name">${esc(item.document_name)}${item.page ? ` · 第 ${item.page} 页` : ""}</span>
                  <span class="source-score">${Number(item.score).toFixed(2)}</span>
                </div>
                <div class="source-text">${esc(cleanSnippet(item.text))}</div>
              </button>`).join("")}
          </div>
        </div>
      </div>
    </div>`;
}

function renderNotesPane({ fresh = false } = {}) {
  const titleEl = $("#notesTitle");
  const subEl = $("#notesSub");
  const bodyEl = $("#notesBody");
  if (!titleEl || !subEl || !bodyEl) return;

  const active = getActiveTurn();

  // State 1: 空闲 / 新会话
  if (!active) {
    const hasDocs = Number(state.status?.documents || 0) > 0;
    titleEl.textContent = "朱批旁注";
    subEl.textContent = hasDocs ? "出处批注与原文对照" : "等待导入资料";
    bodyEl.innerHTML = `
      <div class="notes-empty">
        <h3 class="notes-empty-title">旁注与原文对照</h3>
        <p class="notes-empty-desc">${
          hasDocs
            ? "在中间提问后，这里会集中列出答案的实引依据与延伸参考，方便与回答并排对照阅读。"
            : "请先在左侧「资料库」添加本地文档；提问后，这里会展示每条答案对应的朱批出处与原文片段。"
        }</p>
        <ul class="notes-tips">
          <li>点击回答中的朱色编号或右侧批注卡片，可在此直接阅读完整原文片段。</li>
          <li>多轮对话时，点击任意一轮回答或使用上方轮次按钮即可切换对应旁注。</li>
          <li>需要更宽敞的阅读空间时，可点右上角「收起」隐藏本栏。</li>
        </ul>
      </div>`;
    return;
  }

  // State 2: 原文对照详情视图
  if (state.activeDetailIndex !== null && active.list[state.activeDetailIndex]) {
    const idx = state.activeDetailIndex;
    const item = active.list[idx];
    const total = active.list.length;
    const isCited = active.citedSet.has(idx);
    const kindText = isCited
      ? "实引依据"
      : (active.citedSet.size > 0 ? "延伸参考" : "相关依据");
    const metaParts = [];
    if (item.page) metaParts.push(`第 ${item.page} 页`);
    metaParts.push(`相关度 ${Number(item.score).toFixed(2)}`);

    titleEl.textContent = "原文对照";
    subEl.textContent = `第 ${idx + 1} / ${total} 条 · ${item.document_name || "未命名文档"}`;
    bodyEl.innerHTML = `
      <div class="notes-detail">
        <div class="notes-detail-bar">
          <button class="notes-back-btn" id="notesBackBtn" type="button">← 返回批注</button>
          <div class="notes-pager">
            <button class="notes-nav-btn" id="notesPrevBtn" type="button" ${idx <= 0 ? "disabled" : ""} title="上一条原文" aria-label="上一条原文">‹</button>
            <span class="notes-pager-num">${idx + 1} / ${total}</span>
            <button class="notes-nav-btn" id="notesNextBtn" type="button" ${idx >= total - 1 ? "disabled" : ""} title="下一条原文" aria-label="下一条原文">›</button>
          </div>
        </div>
        <div class="notes-detail-head">
          <div class="notes-detail-badges">
            <span class="notes-detail-idx${isCited ? "" : " is-extra"}">${idx + 1}</span>
            <span class="notes-detail-kind">${kindText}</span>
          </div>
          <div class="notes-detail-title">${esc(item.document_name || "未命名文档")}</div>
          <div class="notes-detail-meta">${esc(metaParts.join(" · "))}</div>
        </div>
        <div class="notes-detail-excerpt">${renderMarkdown(item.text || "", () => "")}</div>
        <div class="notes-detail-note">${
          isCited
            ? "这是知识库中与问题最相关的一段原文，中间回答里的朱色编号指向此处。"
            : "这是本次检索命中的相关原文片段，可与中间回答并排核对。"
        }</div>
      </div>`;
    bodyEl.scrollTop = 0;
    bindCodeCopyButtons(bodyEl);
    $("#notesBackBtn")?.addEventListener("click", () => {
      selectTurn(active.id, { detailIndex: null, fresh: false });
    });
    $("#notesPrevBtn")?.addEventListener("click", () => {
      if (idx > 0) selectTurn(active.id, { detailIndex: idx - 1 });
    });
    $("#notesNextBtn")?.addEventListener("click", () => {
      if (idx < total - 1) selectTurn(active.id, { detailIndex: idx + 1 });
    });
    return;
  }

  // State 3: 朱批旁注列表视图
  titleEl.textContent = "朱批旁注";
  const citedCount = active.citedList.length;
  const extraCount = active.extraList.length;
  const primaryLabel = active.citedSet.size > 0 ? `${citedCount} 处实引` : `${citedCount} 条相关`;
  if (citedCount && extraCount) subEl.textContent = `${primaryLabel} · ${extraCount} 条延伸`;
  else if (citedCount) subEl.textContent = primaryLabel;
  else subEl.textContent = "本轮无引用片段";

  const turnPos = state.turnRecords.findIndex((record) => record.id === active.id);
  const totalTurns = state.turnRecords.length;
  const turnBarHtml = totalTurns > 1
    ? `
      <div class="notes-turn-bar">
        <div class="notes-turn-info">
          <div class="notes-turn-step">第 ${turnPos + 1} / ${totalTurns} 轮回答</div>
          ${active.questionPreview ? `<div class="notes-turn-q" title="${esc(active.questionPreview)}">${esc(active.questionPreview)}</div>` : ""}
        </div>
        <div class="notes-turn-nav">
          <button class="notes-nav-btn" id="notesPrevTurn" type="button" ${turnPos <= 0 ? "disabled" : ""} title="上一轮旁注" aria-label="上一轮旁注">‹</button>
          <button class="notes-nav-btn" id="notesNextTurn" type="button" ${turnPos >= totalTurns - 1 ? "disabled" : ""} title="下一轮旁注" aria-label="下一轮旁注">›</button>
        </div>
      </div>`
    : "";

  let contentHtml = "";
  if (!active.list.length) {
    let emptyDesc = "本轮回答未附带可对照的知识库原文片段。";
    if (active.isGeneral) emptyDesc = "本轮为大模型通用知识作答，未引用本机知识库资料。";
    else if (active.isInsufficient) emptyDesc = "本轮未检索到充分依据，可尝试换个问法、取消范围限定或在资料库补充相关文档。";
    contentHtml = `
      <div class="notes-empty">
        <h3 class="notes-empty-title">暂无引用片段</h3>
        <p class="notes-empty-desc">${emptyDesc}</p>
      </div>`;
  } else {
    const sectionHeading = active.citedSet.size > 0
      ? `实引依据 · ${citedCount} 处`
      : `相关依据 · ${citedCount} 条`;
    const cardsHtml = active.citedList
      .map(({ item, index, cited }, order) => buildSourceCardHtml(item, index, cited, order))
      .join("");
    contentHtml = `
      <div class="notes-section-head"><span>${sectionHeading}</span><span>点击看原文</span></div>
      <div class="notes-list${fresh ? " is-fresh" : ""}">${cardsHtml}</div>
      ${extraCount ? buildExtraSourcesHtml(active.extraList, active.extraOpen) : ""}
    `;
  }

  bodyEl.innerHTML = turnBarHtml + contentHtml;

  $("#notesPrevTurn")?.addEventListener("click", () => {
    if (turnPos > 0) selectTurn(state.turnRecords[turnPos - 1].id, { scrollTurn: true });
  });
  $("#notesNextTurn")?.addEventListener("click", () => {
    if (turnPos < totalTurns - 1) selectTurn(state.turnRecords[turnPos + 1].id, { scrollTurn: true });
  });

  bodyEl.querySelectorAll(".source-card").forEach((card) => {
    const index = Number(card.dataset.index);
    card.addEventListener("click", () => selectTurn(active.id, { detailIndex: index }));
    card.addEventListener("mouseenter", () => setActiveCross(active, index, true));
    card.addEventListener("mouseleave", () => setActiveCross(active, index, false));
  });

  const extraBox = bodyEl.querySelector(".extra-sources");
  if (extraBox) {
    const toggle = extraBox.querySelector(".extra-toggle");
    const labelEl = extraBox.querySelector(".extra-label");
    toggle?.addEventListener("click", () => {
      const open = extraBox.classList.toggle("is-open");
      active.extraOpen = open;
      toggle.setAttribute("aria-expanded", String(open));
      if (labelEl) {
        labelEl.textContent = open
          ? `延伸参考 · ${extraCount} 条相关片段（点击收起）`
          : `延伸参考 · ${extraCount} 条相关片段（未直接引用，点击展开）`;
      }
    });
    extraBox.querySelectorAll(".extra-card").forEach((card) => {
      const index = Number(card.dataset.extra);
      card.addEventListener("click", () => selectTurn(active.id, { detailIndex: index }));
    });
  }
}

function appendAssistant(answer, results, meta = {}, { scroll = true, fresh = true, question = "", autoSelect = true } = {}) {
  const container = document.createElement("div");
  container.className = "msg msg-assistant" + (fresh ? " is-fresh" : "");
  const list = results || [];
  const shown = list;
  const rawAnswer = String(answer || "没有生成回答。");
  const docs = Array.isArray(meta?.scoped_documents) ? meta.scoped_documents : [];
  const docText = docs.length ? ` · ${docs.join("、")}` : "";

  const isGeneral = meta?.mode === "general" || rawAnswer.startsWith("通用模式 · 本回答不是来自知识库");
  const isInsufficient = meta?.mode === "insufficient_evidence";
  const isExtractive = rawAnswer.startsWith("根据知识库资料：") || rawAnswer.startsWith("本地检索找到 ");

  let modeLabel = "";
  let modeClass = "is-grounded";
  if (isGeneral) {
    modeLabel = "通用模式 · 未引用本机资料";
    modeClass = "is-general";
  } else if (isInsufficient) {
    modeLabel = "知识库未命中充分依据";
    modeClass = "is-extractive";
  } else if (isExtractive) {
    modeLabel = `本地摘录${docText}`;
    modeClass = "is-extractive";
  } else if (meta?.read_strategy === "full_document") {
    modeLabel = `完整阅读原文${docText}`;
  } else if (meta?.read_strategy === "selective_document") {
    modeLabel = `选择性阅读原文${docText}`;
  } else if (docs.length) {
    modeLabel = `指定来源${docText}`;
  } else if (shown.length) {
    modeLabel = "知识库回答";
  }

  const citedIndices = new Set();
  const citeFn = (id) => {
    const index = list.findIndex((item) => item.chunk_id === id);
    if (index >= 0 && index < shown.length) {
      citedIndices.add(index);
      return `<button class="citation" type="button" data-index="${index}" title="对照依据 ${index + 1}">${index + 1}</button>`;
    }
    return "";
  };

  let bodyHtml = "";
  if (isInsufficient) {
    const hasScope = state.scopedIds.size > 0 || Boolean($("#sourceScope")?.value);
    bodyHtml = `
      <div class="answer-block notice-banner is-empty">
        <div>
          <div>${renderInline(rawAnswer, citeFn)}</div>
          <div class="empty-actions">
            <button class="mini-btn" type="button" data-action="go-library">上传相关资料</button>
            ${hasScope ? '<button class="mini-btn" type="button" data-action="clear-scope">切换为全部资料</button>' : ""}
          </div>
        </div>
      </div>`;
  } else if (isGeneral) {
    const cleaned = rawAnswer.replace(/^通用模式\s*·\s*本回答不是来自知识库[。.]?\s*/u, "");
    bodyHtml = `
      <div class="answer-block notice-banner">
        <span>提示：当前为<strong>通用模式</strong>，以下回答由大模型通用知识生成，<strong>并非来自你的本机知识库</strong>。</span>
      </div>
      ${renderMarkdown(cleaned, citeFn)}`;
  } else {
    bodyHtml = renderExtractive(rawAnswer, list, shown, citeFn) || renderMarkdown(rawAnswer, citeFn);
  }

  const citedList = [];
  const extraList = [];
  if (shown.length) {
    if (citedIndices.size > 0) {
      shown.forEach((item, index) => {
        if (citedIndices.has(index)) citedList.push({ item, index, cited: true });
        else extraList.push({ item, index });
      });
    } else {
      shown.forEach((item, index) => {
        if (index < 5) citedList.push({ item, index, cited: false });
        else extraList.push({ item, index });
      });
    }
  }

  const inlineTitle = citedIndices.size > 0
    ? `朱批旁注 · ${citedList.length} 处实引`
    : (citedList.length ? `相关依据 · ${citedList.length} 条` : "");
  const notesBadgeCount = citedList.length || list.length;

  container.innerHTML = `
    <div class="msg-head">
      <div class="msg-head-left">
        <span class="msg-label">答</span>
        ${modeLabel ? `<span class="mode-tag ${modeClass}" title="${esc(modeLabel)}">${esc(modeLabel)}</span>` : ""}
      </div>
      <div class="msg-actions">
        ${notesBadgeCount ? `<button class="mini-btn notes-turn-btn" type="button" aria-pressed="false" title="在右侧旁注栏查看本轮依据">旁注 · ${notesBadgeCount}</button>` : ""}
        <button class="mini-btn" type="button" data-copy-answer>复制回答</button>
      </div>
    </div>
    <div class="bubble">${bodyHtml}</div>
  `;

  state.turnSeq += 1;
  const record = {
    id: `turn_${state.turnSeq}`,
    container,
    list,
    citedList,
    extraList,
    citedSet: citedIndices,
    isGeneral,
    isInsufficient,
    questionPreview: String(question || "").trim(),
    extraOpen: false,
  };
  container.dataset.turnId = record.id;

  // 窄屏内联脚注（宽屏 CSS 自动隐藏，由右侧独立旁注栏承载）
  if (citedList.length || extraList.length) {
    const inlineWrap = document.createElement("div");
    inlineWrap.className = "msg-inline-sources";
    inlineWrap.innerHTML = `
      ${inlineTitle ? `<div class="msg-inline-head">${inlineTitle}</div>` : ""}
      ${citedList.length ? `<div class="msg-inline-list">${citedList.map(({ item, index, cited }, order) => buildSourceCardHtml(item, index, cited, order)).join("")}</div>` : ""}
      ${extraList.length ? buildExtraSourcesHtml(extraList, false) : ""}
    `;
    inlineWrap.querySelectorAll(".source-card").forEach((card) => {
      const index = Number(card.dataset.index);
      card.addEventListener("click", () => openDrawer(list[index], card));
      card.addEventListener("mouseenter", () => setActiveCross(record, index, true));
      card.addEventListener("mouseleave", () => setActiveCross(record, index, false));
    });
    const inlineExtra = inlineWrap.querySelector(".extra-sources");
    if (inlineExtra) {
      const toggle = inlineExtra.querySelector(".extra-toggle");
      const labelEl = inlineExtra.querySelector(".extra-label");
      toggle?.addEventListener("click", () => {
        const open = inlineExtra.classList.toggle("is-open");
        toggle.setAttribute("aria-expanded", String(open));
        if (labelEl) {
          labelEl.textContent = open
            ? `延伸参考 · ${extraList.length} 条相关片段（点击收起）`
            : `延伸参考 · ${extraList.length} 条相关片段（未直接引用，点击展开）`;
        }
      });
      inlineExtra.querySelectorAll(".extra-card").forEach((card) => {
        const index = Number(card.dataset.extra);
        card.addEventListener("click", () => openDrawer(list[index], card));
      });
    }
    container.appendChild(inlineWrap);
  }

  container.querySelector(".notes-turn-btn")?.addEventListener("click", (event) => {
    event.stopPropagation();
    selectTurn(record.id, { detailIndex: null, expand: true });
  });

  container.addEventListener("click", (event) => {
    if (!isWideNotesMode()) return;
    if (event.target.closest("button, a, pre, code")) return;
    const sel = window.getSelection ? window.getSelection().toString() : "";
    if (sel) return;
    if (state.activeTurnId !== record.id) {
      selectTurn(record.id, { detailIndex: null, fresh: false });
    }
  });

  container.querySelectorAll(".citation").forEach((chip) => {
    const index = Number(chip.dataset.index);
    chip.addEventListener("mouseenter", () => setActiveCross(record, index, true));
    chip.addEventListener("mouseleave", () => setActiveCross(record, index, false));
    chip.addEventListener("click", (event) => {
      event.stopPropagation();
      openSourceInspect(record, index, chip);
    });
  });

  container.querySelectorAll(".extractive-item[data-index]").forEach((card) => {
    const index = Number(card.dataset.index);
    card.addEventListener("mouseenter", () => setActiveCross(record, index, true));
    card.addEventListener("mouseleave", () => setActiveCross(record, index, false));
  });

  const copyBtn = container.querySelector("[data-copy-answer]");
  copyBtn?.addEventListener("click", () => {
    const plain = rawAnswer.replace(/\s*\[[0-9a-f]{64}\]/g, "").trim();
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(plain).then(() => {
        flashCopied(copyBtn, "复制回答");
        toast("已复制回答");
      }).catch(() => toast("复制失败"));
    } else {
      toast("当前浏览器不支持剪贴板写入");
    }
  });

  bindCodeCopyButtons(container);

  container.querySelector('[data-action="go-library"]')?.addEventListener("click", () => switchView("library"));
  container.querySelector('[data-action="go-settings"]')?.addEventListener("click", () => switchView("settings"));
  container.querySelector('[data-action="clear-scope"]')?.addEventListener("click", () => {
    state.scopedIds.clear();
    const select = $("#sourceScope");
    if (select) select.value = "";
    updateScopeUi();
    toast("已切换为全部资料");
  });

  state.turnRecords.push(record);
  $("#messages").appendChild(container);
  if (autoSelect) {
    selectTurn(record.id, { fresh });
  } else {
    syncTurnButtons();
  }
  const shouldReveal = fresh && !prefersReducedMotion();
  if (shouldReveal) {
    animateAssistantReveal(container, record, { autoScroll: scroll });
  } else if (scroll) {
    scrollBottom();
  }
}

// ── 落墨逐字与分块渐显引擎 ─────────────────────────────────
function prefersReducedMotion() {
  return window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

function finishActiveReveal() {
  if (state.activeReveal) state.activeReveal.finishNow();
}

function cancelActiveReveal() {
  if (state.activeReveal) state.activeReveal.cancel();
}

function pingRightNoteCard(record, indexStr) {
  if (!record || record.id !== state.activeTurnId || state.activeDetailIndex !== null) return;
  const card = $("#notesBody")?.querySelector(`.source-card[data-index="${indexStr}"]`);
  if (!card) return;
  card.classList.remove("is-stamped");
  void card.offsetWidth;
  card.classList.add("is-stamped");
  window.setTimeout(() => card.classList.remove("is-stamped"), 680);
}

function animateAssistantReveal(container, record, { autoScroll = true } = {}) {
  finishActiveReveal();
  const bubble = container.querySelector(".bubble");
  if (!bubble) return;

  const steps = [];
  const hiddenEls = [];
  const textRecords = [];
  const inlineSources = container.querySelector(".msg-inline-sources");

  const hideEl = (el, cls) => {
    el.classList.add(cls);
    hiddenEls.push({ el, cls });
  };

  const collectInline = (rootEl) => {
    for (const node of [...rootEl.childNodes]) {
      if (node.nodeType === Node.TEXT_NODE) {
        const raw = node.nodeValue || "";
        if (!raw.length) continue;
        if (/^\s+$/.test(raw) && !raw.includes("\u00a0")) continue;
        const chars = Array.from(raw);
        node.nodeValue = "";
        textRecords.push({ node, fullText: raw });
        steps.push({ type: "text", node, chars, idx: 0 });
      } else if (node.nodeType === Node.ELEMENT_NODE) {
        if (node.classList.contains("answer-lead-kicker")) continue;
        if (node.matches("button.citation, button.inline-link-btn, code.md-code, span.md-math-inline, br")) {
          hideEl(node, "reveal-atom-pending");
          steps.push({ type: "atom", el: node, cls: "reveal-atom-pending", isCitation: node.classList.contains("citation") });
        } else if (node.classList.contains("empty-actions")) {
          hideEl(node, "reveal-pending");
          steps.push({ type: "block", el: node, pauseAfter: 0 });
        } else {
          collectInline(node);
        }
      }
    }
  };

  for (const child of [...bubble.children]) {
    if (child.classList.contains("extractive-list")) {
      for (const item of [...child.querySelectorAll(":scope > .extractive-item")]) {
        hideEl(item, "reveal-pending");
        const chip = item.querySelector(".extractive-meta .citation");
        if (chip) hideEl(chip, "reveal-seal-pending");
        steps.push({ type: "block", el: item, pauseAfter: 35 });
        const body = item.querySelector(".extractive-body");
        if (body) collectInline(body);
        if (chip) steps.push({ type: "atom", el: chip, cls: "reveal-seal-pending", isCitation: true });
        steps.push({ type: "pause", ms: 75 });
      }
    } else if (child.matches("ul.md-list, ol.md-list")) {
      hideEl(child, "reveal-pending");
      steps.push({ type: "block", el: child, pauseAfter: 0 });
      for (const li of [...child.querySelectorAll(":scope > li")]) {
        hideEl(li, "reveal-pending");
        steps.push({ type: "block", el: li, pauseAfter: 20 });
        collectInline(li);
        steps.push({ type: "pause", ms: 50 });
      }
    } else if (child.classList.contains("md-pre-wrap")) {
      hideEl(child, "reveal-pending");
      steps.push({ type: "block", el: child, pauseAfter: 45 });
      const pre = child.querySelector("pre.md-pre");
      const codeNode = pre && pre.firstChild;
      if (codeNode && codeNode.nodeType === Node.TEXT_NODE) {
        const fullCode = codeNode.nodeValue || "";
        const lines = fullCode.split("\n");
        codeNode.nodeValue = "";
        textRecords.push({ node: codeNode, fullText: fullCode });
        steps.push({ type: "code", node: codeNode, lines, idx: 0 });
      }
    } else if (child.classList.contains("md-table-wrap")) {
      hideEl(child, "reveal-pending");
      steps.push({ type: "block", el: child, pauseAfter: 45 });
      for (const tr of [...child.querySelectorAll("tbody tr")]) {
        hideEl(tr, "reveal-pending");
        steps.push({ type: "block", el: tr, pauseAfter: 65 });
      }
    } else if (child.classList.contains("md-math") || child.classList.contains("extractive-intro")) {
      hideEl(child, "reveal-pending");
      steps.push({ type: "block", el: child, pauseAfter: child.classList.contains("extractive-intro") ? 55 : 80 });
    } else {
      hideEl(child, "reveal-pending");
      steps.push({ type: "block", el: child, pauseAfter: 25 });
      collectInline(child);
      steps.push({ type: "pause", ms: 65 });
    }
  }

  if (!steps.length) {
    if (autoScroll) scrollBottom();
    return;
  }

  if (inlineSources) hideEl(inlineSources, "reveal-pending");

  const totalChars = steps.reduce((acc, s) => acc + (s.type === "text" ? s.chars.length : 0), 0);
  let charsPerSec = 72;
  if (totalChars > 600) charsPerSec = Math.min(340, Math.max(175, totalChars / 4.2));
  else if (totalChars > 260) charsPerSec = 142;
  else if (totalChars > 110) charsPerSec = 94;
  const pauseScale = totalChars > 480 ? 0.42 : (totalChars > 220 ? 0.72 : 1.0);

  container.classList.add("is-revealing");
  const actionsEl = container.querySelector(".msg-actions");
  let skipBtn = null;
  if (actionsEl) {
    skipBtn = document.createElement("button");
    skipBtn.className = "mini-btn skip-reveal-btn";
    skipBtn.type = "button";
    skipBtn.textContent = "立即显示";
    skipBtn.addEventListener("click", (event) => {
      event.stopPropagation();
      finishNow();
    });
    actionsEl.prepend(skipBtn);
  }

  const cursorEl = document.createElement("span");
  cursorEl.className = "stream-cursor";
  cursorEl.setAttribute("aria-hidden", "true");

  const scroller = $("#chatScroll");
  let followScroll = autoScroll;
  const onWheel = (event) => {
    if (event.deltaY < 0) followScroll = false;
  };
  const onTouchStart = () => {
    followScroll = false;
  };
  const onScroll = () => {
    if (!scroller) return;
    if (scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight <= 36) {
      followScroll = true;
    }
  };
  if (scroller && autoScroll) {
    scroller.addEventListener("wheel", onWheel, { passive: true });
    scroller.addEventListener("touchstart", onTouchStart, { passive: true });
    scroller.addEventListener("scroll", onScroll, { passive: true });
  }

  const keepBottom = () => {
    if (followScroll && scroller) scroller.scrollTop = scroller.scrollHeight;
  };

  // Track rolling fade-in tokens per text node so they fold back cleanly without DOM bloat.
  const nodeQueues = new Map();
  const flushTokens = (now, forceAll = false) => {
    for (const [textNode, queue] of nodeQueues.entries()) {
      while (queue.length && (forceAll || queue.length > 6 || now - queue[0].bornAt >= 155)) {
        const tok = queue.shift();
        if (tok.span.parentNode) tok.span.remove();
        textNode.nodeValue += tok.text;
      }
      if (!queue.length) nodeQueues.delete(textNode);
    }
  };

  let rafId = 0;
  let stepIdx = 0;
  let lastTime = 0;
  let charBudget = 0;
  let waitMs = 0;
  let codeTimerMs = 0;
  let done = false;

  const cleanup = () => {
    if (rafId) {
      window.cancelAnimationFrame(rafId);
      rafId = 0;
    }
    if (scroller) {
      scroller.removeEventListener("wheel", onWheel);
      scroller.removeEventListener("touchstart", onTouchStart);
      scroller.removeEventListener("scroll", onScroll);
    }
    if (cursorEl.parentNode) cursorEl.remove();
    if (skipBtn && skipBtn.parentNode) skipBtn.remove();
    container.querySelectorAll(".reveal-enter, .reveal-atom-enter").forEach((el) => {
      el.classList.remove("reveal-enter", "reveal-atom-enter");
    });
    container.classList.remove("is-revealing");
    if (state.activeReveal && state.activeReveal.container === container) {
      state.activeReveal = null;
    }
  };

  const restoreAllDom = () => {
    flushTokens(performance.now(), true);
    for (const { el, cls } of hiddenEls) {
      el.classList.remove(cls);
    }
    for (const { node, fullText } of textRecords) {
      node.nodeValue = fullText;
    }
  };

  const finishNow = () => {
    if (done) return;
    done = true;
    restoreAllDom();
    cleanup();
    keepBottom();
  };

  const cancel = () => {
    if (done) return;
    done = true;
    cleanup();
  };

  const placeCursorAfter = (node) => {
    const queue = nodeQueues.get(node);
    const anchor = queue && queue.length ? queue[queue.length - 1].span : node;
    if (anchor && anchor.parentNode) {
      if (anchor.nextSibling !== cursorEl) anchor.after(cursorEl);
    }
  };

  const tick = (now) => {
    if (done) return;
    if (!lastTime) lastTime = now;
    const dt = Math.min(48, Math.max(4, now - lastTime));
    lastTime = now;

    flushTokens(now, false);

    if (waitMs > 0) {
      waitMs = Math.max(0, waitMs - dt);
      rafId = window.requestAnimationFrame(tick);
      return;
    }

    let progressed = false;
    while (stepIdx < steps.length && waitMs <= 0) {
      const step = steps[stepIdx];

      if (step.type === "pause") {
        waitMs = step.ms * pauseScale;
        stepIdx += 1;
        break;
      }

      if (step.type === "block") {
        step.el.classList.remove("reveal-pending");
        step.el.classList.add("reveal-enter");
        stepIdx += 1;
        progressed = true;
        if (step.pauseAfter) {
          waitMs = step.pauseAfter * pauseScale;
          break;
        }
        continue;
      }

      if (step.type === "atom") {
        step.el.classList.remove(step.cls);
        step.el.classList.add("reveal-atom-enter");
        if (step.el.tagName !== "BR" && step.cls === "reveal-atom-pending" && step.el.parentNode) {
          step.el.after(cursorEl);
        }
        if (step.isCitation && step.el.dataset.index != null) {
          pingRightNoteCard(record, step.el.dataset.index);
        }
        stepIdx += 1;
        progressed = true;
        waitMs = (step.isCitation ? 42 : 16) * pauseScale;
        break;
      }

      if (step.type === "code") {
        if (cursorEl.parentNode) cursorEl.remove();
        codeTimerMs += dt;
        const linesPerStep = step.lines.length > 45 ? 3 : (step.lines.length > 20 ? 2 : 1);
        const lineInterval = 18;
        let emitted = false;
        while (codeTimerMs >= lineInterval && step.idx < step.lines.length) {
          codeTimerMs -= lineInterval;
          const nextIdx = Math.min(step.lines.length, step.idx + linesPerStep);
          const chunk = step.lines.slice(step.idx, nextIdx).join("\n");
          step.node.nodeValue += (step.idx > 0 ? "\n" : "") + chunk;
          step.idx = nextIdx;
          emitted = true;
        }
        if (emitted) progressed = true;
        if (step.idx >= step.lines.length) {
          stepIdx += 1;
          waitMs = 50 * pauseScale;
        }
        break;
      }

      if (step.type === "text") {
        charBudget += (charsPerSec * dt) / 1000;
        const emitCount = Math.floor(charBudget);
        if (emitCount < 1) {
          placeCursorAfter(step.node);
          break;
        }
        const take = Math.min(emitCount, step.chars.length - step.idx);
        charBudget -= take;
        const chunk = step.chars.slice(step.idx, step.idx + take).join("");
        step.idx += take;

        const span = document.createElement("span");
        span.className = "ink-token";
        span.textContent = chunk;
        let queue = nodeQueues.get(step.node);
        if (!queue) {
          queue = [];
          nodeQueues.set(step.node, queue);
        }
        const anchor = queue.length ? queue[queue.length - 1].span : step.node;
        if (anchor && anchor.parentNode) {
          anchor.after(span);
          span.after(cursorEl);
          queue.push({ span, text: chunk, bornAt: now });
        } else {
          step.node.nodeValue += chunk;
        }
        progressed = true;

        const lastChar = chunk[chunk.length - 1] || "";
        if (/[。！？.!?]/.test(lastChar)) {
          waitMs = 52 * pauseScale;
        } else if (/[，、；：,;:]/.test(lastChar)) {
          waitMs = 20 * pauseScale;
        }

        if (step.idx >= step.chars.length) {
          stepIdx += 1;
          if (!chunk.trim()) continue;
        }
        break;
      }
    }

    if (progressed) keepBottom();

    if (stepIdx < steps.length) {
      rafId = window.requestAnimationFrame(tick);
      return;
    }

    // All steps emitted; keep flushing remaining trailing ink-fade tokens cleanly for 160ms.
    if (cursorEl.parentNode) cursorEl.remove();
    if (inlineSources && inlineSources.classList.contains("reveal-pending")) {
      inlineSources.classList.remove("reveal-pending");
      inlineSources.classList.add("reveal-enter");
      keepBottom();
    }
    if (nodeQueues.size > 0) {
      rafId = window.requestAnimationFrame(tick);
      return;
    }

    done = true;
    cleanup();
    keepBottom();
  };

  state.activeReveal = { container, finishNow, cancel };
  keepBottom();
  rafId = window.requestAnimationFrame(tick);
}

let drawerTrigger = null;

function openDrawer(item, trigger) {
  drawerTrigger = trigger || null;
  $("#drawerTitle").textContent = item.document_name || "未命名文档";
  const meta = [];
  if (item.page) meta.push(`第 ${item.page} 页`);
  meta.push(`相关度 ${Number(item.score).toFixed(2)}`);
  $("#drawerMeta").textContent = meta.join(" · ");
  const drawerBody = $("#drawerBody");
  drawerBody.innerHTML = renderMarkdown(item.text || "", () => "");
  drawerBody.querySelectorAll(".md-pre-copy").forEach((btn) => {
    btn.addEventListener("click", () => {
      const code = btn.dataset.copy || "";
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(code).then(() => {
          flashCopied(btn, "复制");
          toast("已复制代码片段");
        }).catch(() => toast("复制失败"));
      }
    });
  });
  const message = trigger && trigger.closest(".msg");
  const numbered = message ? message.querySelector(".citation") !== null : false;
  $("#drawerNote").textContent = numbered
    ? "这是知识库中与问题最相关的一段原文，答案里的朱色编号指向它。"
    : "这是知识库中与问题最相关的一段原文。";
  const drawer = $("#drawer");
  const backdrop = $("#drawerBackdrop");
  backdrop.hidden = false;
  window.requestAnimationFrame(() => {
    drawer.classList.add("show");
    backdrop.classList.add("show");
  });
  drawer.setAttribute("aria-hidden", "false");
  $("[data-close-drawer]").focus();
}

function closeDrawer() {
  const drawer = $("#drawer");
  if (!drawer.classList.contains("show")) return;
  drawer.classList.remove("show");
  const backdrop = $("#drawerBackdrop");
  backdrop.classList.remove("show");
  drawer.setAttribute("aria-hidden", "true");
  window.setTimeout(() => {
    if (!drawer.classList.contains("show")) backdrop.hidden = true;
  }, 220);
  if (drawerTrigger) {
    drawerTrigger.focus();
    drawerTrigger = null;
  }
}

function scrollBottom() {
  const area = $("#chatScroll");
  area.scrollTop = area.scrollHeight;
}

async function sendQuestion() {
  const input = $("#question");
  const question = input.value.trim();
  if (!question || state.sending) return;
  finishActiveReveal();
  state.sending = true;
  const epoch = state.epoch;
  $("#send").disabled = true;
  input.value = "";
  autoResize();
  $("#emptyState").classList.add("hidden");
  $("#messages").insertAdjacentHTML("beforeend", messageHtml("user", question, { fresh: true }));
  const typing = document.createElement("div");
  typing.className = "msg msg-assistant typing";
  typing.innerHTML = '<div class="msg-label">答</div><div class="bubble"><span class="typing-dots" aria-hidden="true"><i class="typing-dot"></i><i class="typing-dot"></i><i class="typing-dot"></i></span><span class="typing-status">正在检索知识库…</span></div>';
  $("#messages").appendChild(typing);
  scrollBottom();

  const statusNode = typing.querySelector(".typing-status");
  const statusTimers = [
    window.setTimeout(() => {
      if (statusNode && typing.isConnected) statusNode.textContent = "正在核对依据并组织回答…";
    }, 1100),
    window.setTimeout(() => {
      if (statusNode && typing.isConnected) statusNode.textContent = "正在校验出处编号，马上呈现…";
    }, 4200),
  ];
  const clearTypingTimers = () => statusTimers.forEach((id) => window.clearTimeout(id));

  const scopeIds = state.scopedIds.size
    ? [...state.scopedIds]
    : ($("#sourceScope")?.value ? [$("#sourceScope").value] : []);
  const requestBody = scopeIds.length
    ? { question, session_id: state.sessionId, document_ids: scopeIds }
    : { question, session_id: state.sessionId };
  try {
    const data = await api("/api/ask", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(requestBody),
    });
    clearTypingTimers();
    typing.remove();
    if (epoch !== state.epoch) {
      // The user switched sessions while this answer was in flight: it is already saved
      // under its own session, so only refresh the list instead of retargeting the view.
      await loadSessions();
      return;
    }
    state.sessionId = data.session_id;
    appendAssistant(data.answer, data.results, data, { question });
    await loadSessions();
    await loadStatus();
  } catch (error) {
    clearTypingTimers();
    typing.remove();
    if (epoch === state.epoch) appendAssistant(`回答失败：${error.message}`, [], {}, { question });
  } finally {
    clearTypingTimers();
    state.sending = false;
    $("#send").disabled = false;
    if (state.view === "chat") input.focus();
  }
}

function autoResize() {
  const input = $("#question");
  input.style.height = "auto";
  input.style.height = `${Math.min(input.scrollHeight, 160)}px`;
}

function closeMobileSidebar() {
  document.querySelector(".sidebar")?.classList.remove("is-mobile-open");
  const backdrop = $("#mobileSidebarBackdrop");
  if (backdrop) backdrop.hidden = true;
  $("#mobileHistoryBtn")?.setAttribute("aria-expanded", "false");
}

function toggleMobileSidebar() {
  const sidebar = document.querySelector(".sidebar");
  const backdrop = $("#mobileSidebarBackdrop");
  if (!sidebar) return;
  const open = sidebar.classList.toggle("is-mobile-open");
  if (backdrop) backdrop.hidden = !open;
  $("#mobileHistoryBtn")?.setAttribute("aria-expanded", String(open));
}

document.querySelectorAll(".nav-item").forEach((item) => {
  item.addEventListener("click", () => {
    closeMobileSidebar();
    switchView(item.dataset.view);
  });
});
$("#newChat").addEventListener("click", () => { closeMobileSidebar(); newChat(); });
$("#newChatMobile").addEventListener("click", () => { closeMobileSidebar(); newChat(); });
$("#mobileHistoryBtn")?.addEventListener("click", toggleMobileSidebar);
$("#mobileSidebarBackdrop")?.addEventListener("click", closeMobileSidebar);
$("#selectAllDocs")?.addEventListener("change", (event) => {
  const filtered = getFilteredDocuments();
  if (event.target.checked) filtered.forEach((doc) => state.selectedDocIds.add(doc.id));
  else filtered.forEach((doc) => state.selectedDocIds.delete(doc.id));
  renderDocuments();
});
$("#batchDeleteBtn")?.addEventListener("click", batchDeleteDocuments);
$("#docSearch")?.addEventListener("input", (event) => {
  state.docQuery = event.target.value;
  renderDocuments();
});
$("#docFilterExt")?.addEventListener("change", (event) => {
  state.docFilterExt = event.target.value;
  renderDocuments();
});
$("#docSort")?.addEventListener("change", (event) => {
  state.docSort = event.target.value;
  renderDocuments();
});
$("#sourceScope")?.addEventListener("change", (event) => {
  state.scopedIds.clear();
  if (event.target.value) state.scopedIds.add(event.target.value);
  updateScopeUi();
});
$("#scopeTrigger")?.addEventListener("click", (event) => {
  event.stopPropagation();
  const menu = $("#scopeMenu");
  const trigger = $("#scopeTrigger");
  if (!menu || !trigger) return;
  const willOpen = menu.classList.contains("hidden");
  if (willOpen) {
    closePaletteMenu();
    renderScopeMenu();
    window.requestAnimationFrame(() => $("#scopeSearch")?.focus());
  }
  menu.classList.toggle("hidden", !willOpen);
  trigger.setAttribute("aria-expanded", String(willOpen));
});
document.addEventListener("click", (event) => {
  if (!event.target.closest("#scopeBar")) closeScopeMenu();
  if (!event.target.closest("#palettePicker")) closePaletteMenu();
});
$("#clearScope")?.addEventListener("click", () => {
  state.scopedIds.clear();
  state.scopeQuery = "";
  const select = $("#sourceScope");
  if (select) select.value = "";
  closeScopeMenu();
  updateScopeUi();
  $("#question").focus();
});
$("#addDocs").addEventListener("click", () => switchView("library"));
$("#modelHint")?.addEventListener("click", () => switchView("settings"));
$("#settingsForm")?.addEventListener("submit", (event) => saveSettings(event));
$("#testSettingsBtn")?.addEventListener("click", testSettingsConnection);
$("#clearKeyBtn")?.addEventListener("click", () => {
  if (!window.confirm("确定清除已保存的 API Key 并切回纯本地摘录模式吗？")) return;
  saveSettings(null, { clearApiKey: true });
});
$("#toggleKeyVis")?.addEventListener("click", () => {
  const input = $("#settingApiKey");
  const btn = $("#toggleKeyVis");
  if (!input || !btn) return;
  const showing = input.type === "text";
  input.type = showing ? "password" : "text";
  btn.textContent = showing ? "显示" : "隐藏";
});
$("#settingBaseUrl")?.addEventListener("input", syncPresetHighlight);
document.querySelectorAll("#providerPresets .preset-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    const preset = PROVIDER_PRESETS[btn.dataset.preset];
    if (!preset) return;
    if ($("#settingBaseUrl")) $("#settingBaseUrl").value = preset.baseUrl;
    if ($("#settingModel")) $("#settingModel").value = preset.model;
    if ($("#settingDeepseekMode")) $("#settingDeepseekMode").checked = Boolean(preset.deepseekMode);
    if (preset.defaultKey && !state.settings?.has_api_key && $("#settingApiKey") && !$("#settingApiKey").value.trim()) {
      $("#settingApiKey").value = preset.defaultKey;
    }
    showSettingsResult(true, "");
    syncPresetHighlight();
  });
});
$("#send").addEventListener("click", sendQuestion);
$("#question").addEventListener("input", autoResize);
$("#question").addEventListener("keydown", (event) => {
  // Enter confirms an IME candidate; only a plain Enter sends.
  if (event.isComposing || event.keyCode === 229) return;
  if (event.key === "Enter" && !event.shiftKey) {
    event.preventDefault();
    sendQuestion();
  }
});
document.querySelectorAll(".suggestions button").forEach((button) => {
  button.addEventListener("click", () => {
    $("#question").value = button.dataset.q;
    sendQuestion();
  });
});
$("#chooseFiles").addEventListener("click", () => $("#fileInput").click());
$("#fileInput").addEventListener("change", (event) => uploadFiles(event.target.files));
$("#dropzone").addEventListener("dragover", (event) => {
  event.preventDefault();
  $("#dropzone").classList.add("dragover");
});
$("#dropzone").addEventListener("dragleave", () => $("#dropzone").classList.remove("dragover"));
$("#dropzone").addEventListener("drop", (event) => {
  event.preventDefault();
  $("#dropzone").classList.remove("dragover");
  uploadFiles(event.dataTransfer.files);
});
$("#rebuildBtn").addEventListener("click", triggerRebuild);
$("#bannerRebuildBtn")?.addEventListener("click", triggerRebuild);
$("[data-close-drawer]").addEventListener("click", closeDrawer);
$("#drawerBackdrop").addEventListener("click", closeDrawer);
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape") {
    closeScopeMenu();
    closePaletteMenu();
    closeDrawer();
    closeMobileSidebar();
    if (state.view === "chat" && state.activeDetailIndex !== null && isWideNotesMode()) {
      selectTurn(state.activeTurnId, { detailIndex: null, fresh: false });
    }
  }
});

initTheme();
initPalette();
initNotesPane();
loadStatus();
loadDocuments();
loadSessions();
