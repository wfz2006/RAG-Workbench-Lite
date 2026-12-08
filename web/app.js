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
  // Bumped whenever the visible session changes, so an answer that arrives late is not
  // rendered into (or retargeted at) the session the user has moved on to.
  epoch: 0,
  scopedIds: new Set(),
  selectedDocIds: new Set(),
  scopeQuery: "",
  docQuery: "",
  docFilterExt: "",
  docSort: "newest",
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
  state.view = view;
  closeDrawer();
  closeScopeMenu();
  closePaletteMenu();
  document.querySelectorAll(".nav-item").forEach((item) => {
    item.classList.toggle("active", item.dataset.view === view);
  });
  $("#chatView").classList.toggle("hidden", view !== "chat");
  $("#libraryView").classList.toggle("hidden", view !== "library");
  $("#viewTitle").textContent = view === "chat" ? "知识问答" : "资料库";
  if (view === "library") loadDocuments();
  else window.requestAnimationFrame(layoutAllRails);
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
    $("#modelHint").textContent = status.has_api_key ? "DeepSeek + BGE-small-zh" : "BGE-small-zh · 本地检索";
    $("#emptyState").dataset.hasDocs = status.documents > 0 ? "1" : "0";
    const banner = $("#indexBanner");
    if (banner) {
      banner.classList.toggle("hidden", !needsRebuild);
      if (needsRebuild && $("#indexBannerText")) {
        $("#indexBannerText").textContent = status.error || "当前索引与新版本模型或分块规则不兼容，点击右侧按钮重建索引即可恢复检索。";
      }
    }
  } catch (error) {
    $("#sideStatus").textContent = "连接失败";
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
  try {
    const data = await api("/api/sessions", { method: "POST" });
    state.sessionId = data.id;
    $("#messages").innerHTML = "";
    $("#emptyState").classList.remove("hidden");
    closeDrawer();
    switchView("chat");
    await loadSessions();
  } catch (error) { toast(error.message); }
}

async function openSession(id) {
  state.epoch += 1;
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
    for (const message of messages) {
      if (message.role === "user") {
        list.insertAdjacentHTML("beforeend", messageHtml("user", message.content));
      } else {
        appendAssistant(message.content, message.results || [], message, { scroll: false, fresh: false });
      }
    }
    layoutAllRails();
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
  text = text.replace(/\[([0-9a-f]{64})\]/g, (match, id) => citeFn(id));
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
    `<p class="extractive-intro">已从知识库定位到 ${cards.length} 处最相关原文摘录（配置 API Key 后可自动综合生成回答）：</p>`
    + `<div class="answer-block extractive-list">${cards.join("")}</div>`
  );
}

// 朱批：每条依据对齐到引用它的那一行/块，依次向下排，不重叠。
const RAIL_QUERY = "(min-width: 981px)";
const RAIL_GAP = 10;

function layoutRail(message) {
  const rail = message.querySelector(".zhu-rail");
  if (!rail) return;
  const slips = [...rail.querySelectorAll(".source-card")];
  if (!slips.length) return;
  const cited = new Set([...message.querySelectorAll(".citation")].map((chip) => chip.dataset.index));
  slips.forEach((slip) => slip.classList.toggle("is-cited", cited.has(slip.dataset.index)));
  const wide = window.matchMedia(RAIL_QUERY).matches;
  if (!wide || !message.offsetWidth) {
    rail.style.height = "";
    slips.forEach((slip) => { slip.style.top = ""; });
    return;
  }
  const railTop = rail.getBoundingClientRect().top;
  const placed = slips.map((slip, order) => {
    const chip = message.querySelector(`.citation[data-index="${slip.dataset.index}"]`);
    const anchor = chip
      ? (chip.closest("tr, li, .extractive-item, .answer-block, .md-p, .line") || chip)
      : null;
    const isCited = Boolean(anchor);
    const top = isCited ? Math.max(0, anchor.getBoundingClientRect().top - railTop) : Number.POSITIVE_INFINITY;
    return { slip, isCited, top, order };
  }).sort((a, b) => {
    if (a.isCited !== b.isCited) return a.isCited ? -1 : 1;
    if (a.top !== b.top) return a.top - b.top;
    return a.order - b.order;
  });
  let cursor = 0;
  let orderChanged = false;
  for (let i = 0; i < placed.length; i += 1) {
    const item = placed[i];
    if (item.slip !== slips[i]) orderChanged = true;
    const targetTop = item.isCited ? item.top : cursor;
    const top = Math.max(targetTop, cursor);
    item.slip.style.top = `${Math.round(top)}px`;
    cursor = top + item.slip.offsetHeight + RAIL_GAP;
  }
  if (orderChanged) {
    placed.forEach((item) => rail.appendChild(item.slip));
  }
  rail.style.height = `${Math.ceil(Math.max(cursor - RAIL_GAP, 0))}px`;
}

function layoutAllRails() {
  document.querySelectorAll("#messages .msg").forEach(layoutRail);
}

let railTimer = null;
window.addEventListener("resize", () => {
  window.clearTimeout(railTimer);
  railTimer = window.setTimeout(layoutAllRails, 120);
});
if (document.fonts && document.fonts.ready) document.fonts.ready.then(layoutAllRails);

function setActive(container, index, on) {
  container.querySelectorAll(`[data-index="${index}"]`).forEach((node) => node.classList.toggle("is-active", on));
}

function focusSource(container, index) {
  const card = container.querySelector(`.source-card[data-index="${index}"]`);
  if (!card) return;
  container.querySelectorAll(".is-active").forEach((node) => node.classList.remove("is-active"));
  setActive(container, index, true);
  card.scrollIntoView({ behavior: "smooth", block: "nearest" });
  window.clearTimeout(focusSource.timer);
  focusSource.timer = window.setTimeout(() => setActive(container, index, false), 2400);
}

function buildSourceCardHtml(item, index, cited, railOrder = 0) {
  return `
    <button class="source-card ${cited ? "is-cited" : ""}" type="button" data-index="${index}" style="--i:${railOrder}" title="点击查看原文">
      <div class="source-head">
        <span class="source-index">${index + 1}</span>
        <span class="source-name">${esc(item.document_name)}${item.page ? ` · 第 ${item.page} 页` : ""}</span>
        <span class="source-score">${Number(item.score).toFixed(2)}</span>
      </div>
      <div class="source-text">${esc(cleanSnippet(item.text))}</div>
      <div class="source-foot">点击查看原文片段 →</div>
    </button>`;
}

function appendAssistant(answer, results, meta = {}, { scroll = true, fresh = true } = {}) {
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
      return `\u00a0<button class="citation" type="button" data-index="${index}" title="查看依据 ${index + 1}">${index + 1}</button>`;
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

  const railTitle = citedIndices.size > 0
    ? `朱批旁注 · ${citedList.length} 处实引`
    : (citedList.length ? `相关依据 · ${citedList.length} 条` : "");

  container.innerHTML = `
    <div class="msg-head">
      <div class="msg-head-left">
        <span class="msg-label">答</span>
        ${modeLabel ? `<span class="mode-tag ${modeClass}" title="${esc(modeLabel)}">${esc(modeLabel)}</span>` : ""}
      </div>
      <div class="msg-actions">
        <button class="mini-btn" type="button" data-copy-answer>复制回答</button>
      </div>
    </div>
    ${railTitle ? `<div class="rail-caption">${railTitle}</div>` : ""}
    <div class="bubble">${bodyHtml}</div>
  `;

  if (citedList.length) {
    const rail = document.createElement("div");
    rail.className = "sources zhu-rail";
    rail.innerHTML = citedList.map(({ item, index, cited }, railOrder) => buildSourceCardHtml(item, index, cited, railOrder)).join("");
    rail.querySelectorAll(".source-card").forEach((card) => {
      const index = Number(card.dataset.index);
      card.addEventListener("click", () => openDrawer(list[index], card));
      card.addEventListener("mouseenter", () => setActive(container, index, true));
      card.addEventListener("mouseleave", () => setActive(container, index, false));
    });
    container.appendChild(rail);
  }

  if (extraList.length) {
    const extra = document.createElement("div");
    extra.className = "extra-sources";
    extra.innerHTML = `
      <button class="extra-toggle" type="button" aria-expanded="false">
        <span class="extra-arrow" aria-hidden="true">▸</span>
        <span class="extra-label">延伸参考 · ${extraList.length} 条相关片段（未直接引用，点击展开）</span>
      </button>
      <div class="extra-collapse">
        <div class="extra-collapse-inner">
          <div class="extra-grid">
            ${extraList.map(({ item, index }) => `
              <button class="extra-card" type="button" data-extra="${index}" title="点击查看原文">
                <div class="source-head">
                  <span class="source-index" style="color:var(--graphite)">${index + 1}</span>
                  <span class="source-name">${esc(item.document_name)}${item.page ? ` · 第 ${item.page} 页` : ""}</span>
                  <span class="source-score">${Number(item.score).toFixed(2)}</span>
                </div>
                <div class="source-text">${esc(cleanSnippet(item.text))}</div>
              </button>`).join("")}
          </div>
        </div>
      </div>`;
    const toggle = extra.querySelector(".extra-toggle");
    const labelEl = extra.querySelector(".extra-label");
    toggle.addEventListener("click", () => {
      const open = extra.classList.toggle("is-open");
      toggle.setAttribute("aria-expanded", String(open));
      labelEl.textContent = open
        ? `延伸参考 · ${extraList.length} 条相关片段（点击收起）`
        : `延伸参考 · ${extraList.length} 条相关片段（未直接引用，点击展开）`;
    });
    extra.querySelectorAll(".extra-card").forEach((card) => {
      const index = Number(card.dataset.extra);
      card.addEventListener("click", () => openDrawer(list[index], card));
    });
    container.appendChild(extra);
  }

  container.querySelectorAll(".citation").forEach((chip) => {
    const index = Number(chip.dataset.index);
    chip.addEventListener("mouseenter", () => setActive(container, index, true));
    chip.addEventListener("mouseleave", () => setActive(container, index, false));
    chip.addEventListener("click", () => {
      focusSource(container, index);
      if (list[index]) openDrawer(list[index], chip);
    });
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

  container.querySelectorAll(".md-pre-copy").forEach((btn) => {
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

  container.querySelector('[data-action="go-library"]')?.addEventListener("click", () => switchView("library"));
  container.querySelector('[data-action="clear-scope"]')?.addEventListener("click", () => {
    state.scopedIds.clear();
    const select = $("#sourceScope");
    if (select) select.value = "";
    updateScopeUi();
    toast("已切换为全部资料");
  });

  $("#messages").appendChild(container);
  layoutRail(container);
  window.requestAnimationFrame(() => layoutRail(container));
  if (scroll) scrollBottom();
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
  state.sending = true;
  const epoch = state.epoch;
  $("#send").disabled = true;
  input.value = "";
  autoResize();
  $("#emptyState").classList.add("hidden");
  $("#messages").insertAdjacentHTML("beforeend", messageHtml("user", question, { fresh: true }));
  const typing = document.createElement("div");
  typing.className = "msg msg-assistant typing";
  typing.innerHTML = '<div class="msg-label">答</div><div class="bubble"><span class="typing-dot" aria-hidden="true"></span><span>正在检索知识库…</span></div>';
  $("#messages").appendChild(typing);
  scrollBottom();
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
    typing.remove();
    if (epoch !== state.epoch) {
      // The user switched sessions while this answer was in flight: it is already saved
      // under its own session, so only refresh the list instead of retargeting the view.
      await loadSessions();
      return;
    }
    state.sessionId = data.session_id;
    appendAssistant(data.answer, data.results, data);
    await loadSessions();
    await loadStatus();
  } catch (error) {
    typing.remove();
    if (epoch === state.epoch) appendAssistant(`回答失败：${error.message}`, []);
  } finally {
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
  }
});

initTheme();
initPalette();
loadStatus();
loadDocuments();
loadSessions();
