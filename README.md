<div align="center">

# RAG Workbench · 知识库轻量版

**开箱即用的纯本地 RAG 知识库问答工作台 — 无需联网、无需 GPU、句句可溯原文**

[![Release](https://img.shields.io/github/v/release/wfz2006/RAG-Workbench-Lite?style=flat-square&color=B6311F&label=Release)](https://github.com/wfz2006/RAG-Workbench-Lite/releases)
[![Python](https://img.shields.io/badge/Python-3.11%2B-17322B?style=flat-square&logo=python&logoColor=white)](https://www.python.org/)
[![Embedding](https://img.shields.io/badge/ONNX-BGE--small--zh--v1.5-245685?style=flat-square)](https://huggingface.co/BAAI/bge-small-zh-v1.5)
[![Local-First](https://img.shields.io/badge/Privacy-100%25%20Local-2E7D32?style=flat-square)](#核心亮点)
[![Platform](https://img.shields.io/badge/Platform-Win%20%7C%20macOS%20%7C%20Linux-555555?style=flat-square)](#快速开始)

[核心亮点](#核心亮点) · [界面预览](#界面预览) · [系统架构](#系统架构与检索链路) · [快速开始](#快速开始) · [解析能力](#多格式解析能力) · [接入大模型](#可选接入大模型) · [常见问题](#常见问题)

<br />

<img src="docs/screenshots/hero-chat-light.png" alt="RAG Workbench Lite 主界面 · 松烟朱批" width="96%" />

*松烟朱批（默认浅色）— 答案中的朱色编号与右侧「朱批旁注」逐行对齐，悬停联动高亮，点击展开原文对照。*

</div>

---

## 核心亮点

<table>
  <tr>
    <td width="50%" valign="top">
      <h3>🔍 混合检索与精准溯源</h3>
      <ul>
        <li><b>ONNX 稠密向量 + 倒排 BM25</b>：内置量化 <code>BAAI/bge-small-zh-v1.5</code>，搭配中英双语停用词倒排索引，万级片段热查询中位延迟 <b>~55 ms</b>。</li>
        <li><b>精确编号与化学式通道</b>：独立识别 <code>RPT-041</code>、<code>BMS1701A</code>、<code>FeCoCrNi</code>、<code>Al₂O₃</code> 等代码与分子式，不再被通用词淹没。</li>
        <li><b>RRF 融合 + 单文档多样性</b>：防止超长白皮书或合集垄断全部 Top-K 槽位；自动核验本地拒答门槛，杜绝无中生有。</li>
      </ul>
    </td>
    <td width="50%" valign="top">
      <h3>📄 深度多格式解析</h3>
      <ul>
        <li>原生支持 <b>PDF / DOCX / EPUB / HTML / Markdown / TXT</b>。</li>
        <li><b>PDF 清洗</b>：自动去除跨页重复页眉页脚、展开连字（<code>ﬁ/ﬂ</code>）、修复行内连字符断词与 CNKI 空格粘连。</li>
        <li><b>DOCX 完整保真</b>：同时提取正文、页眉、页脚、脚注、尾注、批注、文本框（避免 <code>AlternateContent</code> 重复）及嵌套表格。</li>
        <li><b>多编码自动识别</b>：兼容 UTF-8、GB18030 及有/无 BOM 中文 UTF-16LE/BE。</li>
      </ul>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <h3>🎨 古风雅色与朱批交互</h3>
      <ul>
        <li>内置 <b>松烟朱批 / 青花蓝印 / 宋版檀香 / 暮山烟雨</b> 4 套古风雅色，支持昼读/夜读深浅色一键切换与本地持久化。</li>
        <li><b>多选限定范围 & 自动精读</b>：支持在范围框搜索并多选文档，或在提问中直接提及文件名（容错空格/连字符/下划线）自动触发精读。</li>
        <li><b>移动端自适应</b>：窄屏自动切换脚注排版，并提供「历史」侧滑会话抽屉。</li>
      </ul>
    </td>
    <td width="50%" valign="top">
      <h3>⚡ 轻量零依赖 · 隐私可控</h3>
      <ul>
        <li><b>无 PyTorch / 无 FAISS / 无 Rust 依赖</b>：纯 NumPy 向量检索 + 纯 Python WordPiece 分词器 + 标准库 HTTP 客户端，Windows 便携包压缩仅 <b>~57 MB</b>。</li>
        <li><b>大规模资料库运维</b>：支持搜索、按格式/失败状态筛选、排序、勾选批量删除，大批量上传自动按 35 篇 / 55 MB 分批并输出完整成功/重复/失败清单。</li>
        <li><b>读写解耦 + 自动索引清理</b>：原子 WAL 快照无锁读取，发布后自动清理旧代索引，避免磁盘膨胀。</li>
      </ul>
    </td>
  </tr>
</table>

---

## 界面预览

### 1. 深色夜读模式与「原文对照」抽屉 & 多选范围「宋版檀香」

<table>
  <tr>
    <td width="50%" align="center">
      <img src="docs/screenshots/drawer-dark.png" alt="青花蓝印夜读模式与原文对照抽屉" />
      <br />
      <sub><b>青花蓝印 · 夜读（深色）</b> — 点击朱色编号或右侧旁注卡片，滑出完整原文对照抽屉（支持 <code>Esc</code> 关闭）</sub>
    </td>
    <td width="50%" align="center">
      <img src="docs/screenshots/scope-multi-songban.png" alt="宋版檀香与多选范围检索" />
      <br />
      <sub><b>宋版檀香 · 多选限定范围</b> — 实时搜索文档并支持多选，已选文档自动置顶、随时一键「恢复全部」</sub>
    </td>
  </tr>
</table>

### 2. 资料库批量管理 & 移动端自适应

<table>
  <tr>
    <td width="68%" align="center" valign="top">
      <img src="docs/screenshots/library-manage.png" alt="资料库搜索筛选与批量删除" />
      <br />
      <sub><b>资料库管理</b> — 支持拖拽/批量分片上传、按格式或失败状态筛选、排序、勾选全选与原子批量删除</sub>
    </td>
    <td width="32%" align="center" valign="top">
      <img src="docs/screenshots/mobile-chat.png" alt="移动端窄屏自适应界面" />
      <br />
      <sub><b>窄屏 / 移动端（390px）</b> — 朱批自动落为文末脚注，顶栏提供「历史」会话抽屉</sub>
    </td>
  </tr>
</table>

---

## 系统架构与检索链路

```mermaid
flowchart LR
    subgraph Ingest["1. 文档入库与索引构建"]
        A["多格式文件<br/>PDF / DOCX / EPUB<br/>HTML / MD / TXT"] --> B["解析与清洗<br/>页眉页脚去重 · 脚注文本框<br/>断词重排 · 编码探测"]
        B --> C["安全切块<br/>400字/60重叠<br/>510-token 二分窗口"]
        C --> D1["ONNX 嵌入<br/>bge-small-zh-v1.5<br/>512 维归一化向量"]
        C --> D2["倒排索引 BM25<br/>中英停用词过滤<br/>原子快照持久化"]
    end

    subgraph Retrieve["2. 多路混合检索"]
        Q["用户提问"] --> M{"提及文件名或<br/>限定范围?"}
        M -- "是" --> S["限定文档精读<br/>全量直读 / 导航选段"]
        M -- "否" --> R1["全量稠密向量检索"]
        M -- "否" --> R2["倒排 BM25 + 尖峰保护"]
        M -- "否" --> R3["精确编号 / 化学式匹配"]
        R1 & R2 & R3 --> F["RRF 融合 + 单文档多样性上限"]
    end

    subgraph Answer["3. 可信生成与溯源"]
        S & F --> G{"已配置<br/>LLM API Key?"}
        G -- "否（纯本地）" --> L["本地证据门槛核验<br/>高质量原文句摘录"]
        G -- "是（生成式）" --> P["跨语种检索 + 证据审查器<br/>严格 chunk_id 引用校验"]
        L & P --> UI["朱批旁注界面<br/>行级编号联动 + 原文抽屉"]
    end
```

---

## 快速开始

### 方式一：Windows 便携包（免安装，推荐）

1. 前往本仓库 [**Releases**](https://github.com/wfz2006/RAG-Workbench-Lite/releases) 页面下载 `RAG-Workbench-Lite-v1.0.0-win64.zip` 并解压到任意目录（路径支持中文）。
2. 双击 **`Start-RAG-Lite.cmd`**。
3. 服务就绪后浏览器自动打开 <http://127.0.0.1:7860>。
4. 在 **「资料库」** 拖入文档，回到 **「知识问答」** 即可开始检索提问。

> 无需安装 Python、无需联网、无需 GPU；压缩包约 57 MB，解压后约 145 MB，首次启动约 5–10 秒。

### 方式二：从源码运行（Windows / macOS / Linux）

仓库已内置 `models/`（约 23 MB 量化 ONNX 模型），克隆后仅需安装轻量 Python 依赖（Python 3.11+）：

```bash
git clone https://github.com/wfz2006/RAG-Workbench-Lite.git
cd RAG-Workbench-Lite
pip install -r requirements.txt
python app.py
```

启动后访问 <http://127.0.0.1:7860>（可通过环境变量 `RAG_LITE_NO_BROWSER=1` 禁止自动打开浏览器）。

---

## 可选：接入大模型

不配置 API Key 时，应用以 **纯本地摘录模式** 运行：自动完成语义+词法检索、相关性与证据门槛过滤，并以原文摘录卡片呈现出处。

如需启用生成式综合回答、长文档精读导航与中英跨语种检索，复制 `.env.example` 为根目录 `.env` 并填写密钥：

```env
DEEPSEEK_API_KEY=你的密钥
# 可选：自定义端口（默认 7860）
# RAG_LITE_PORT=7870
```

保存后重启服务即可。默认对接 DeepSeek（`https://api.deepseek.com`，模型 `deepseek-flash`），也支持任意 OpenAI 兼容接口（配置 `RAG_LLM_BASE_URL` 与 `RAG_LLM_MODEL`）。

<details>
<summary><b>展开查看常用环境变量配置项</b></summary>

| 变量名 | 默认值 | 说明 |
|---|---|---|
| `DEEPSEEK_API_KEY` | 空（本地摘录模式） | 配置后启用生成式精读与证据审查链路 |
| `RAG_LLM_BASE_URL` | `https://api.deepseek.com` | OpenAI 兼容接口地址（须为 HTTPS 或本机 HTTP） |
| `RAG_LLM_MODEL` | `deepseek-flash` | 对话模型名称 |
| `RAG_LITE_PORT` | `7860` | 本地 Web 服务监听端口（环境变量优先于 `.env`） |
| `RAG_LITE_HOST` | `127.0.0.1` | 监听地址 |
| `RAG_LITE_NO_BROWSER` | 空 | 设为 `1` 时启动不自动弹出浏览器 |
| `RAG_ALLOW_GENERAL` | `true` | 知识库无充分依据时是否允许通用知识兜底（前端会显式警示） |
| `RAG_TOP_K` | `5` | 整库检索默认返回片段数（1–20） |

</details>

---

## 多格式解析能力

| 格式 | 解析引擎 | 核心保真与容错处理 |
|---|---|---|
| **PDF** | `pypdf` | 跨页重复页眉/页脚自动剔除；`ﬁ/ﬂ/ﬀ` 连字还原；行内断词重连（如 `ef- ficient → efficient`，保留 `short- and`）；CNKI 中文字符间距还原与标题/摘要换行；自动拦截加密件与无文字扫描件 |
| **DOCX** | 原生 ZIP/XML | 完整提取正文、标题层级、列表、`header*.xml`、`footer*.xml`、`footnotes.xml`、`endnotes.xml`、`comments.xml`、文本框（跳过 `mc:Fallback` 防重复）及嵌套表格；防 ZIP 路径穿越与 XXE 注入 |
| **EPUB** | 原生 ZIP/OPF | 按 spine 顺序解析 XHTML 章节，支持 URL 编码路径，跳过导航目录页并校验压缩包安全边界 |
| **HTML / HTM** | 标准库 `HTMLParser` | 过滤 `script/style/nav/svg` 等噪声，保留正文与 `<aside>` 侧栏补充信息，转换标题与表格 |
| **TXT / Markdown** | 自动编码探测 | 自动识别 UTF-8（含 BOM）、GB18030、有/无 BOM UTF-16LE/BE，拦截伪装文本的二进制文件 |

---

## 目录结构与接口速查

<details>
<summary><b>项目目录说明</b></summary>

```text
RAG-Workbench-Lite/
├── app.py                  # Flask + Waitress 本地 Web 服务与本地摘录问答入口
├── Start-RAG-Lite.cmd      # Windows 便携版一键启动脚本
├── requirements.txt        # 源码运行依赖清单
├── .env.example            # 环境变量模板
├── core/rag_workbench/     # 核心检索、解析、切块、存储与生成管线
│   ├── application/        # KnowledgeService、RagPipeline、跨语种与查询特征
│   ├── domain/             # 数据模型、化学式匹配与错误定义
│   └── infrastructure/     # 解析器、倒排 BM25、ONNX 嵌入、NumPy 向量索引、SQLite 仓储
├── models/                 # 量化 ONNX 模型（BAAI/bge-small-zh-v1.5）与词表
├── web/                    # 无框架前端页面（index.html / app.js / style.css）
├── docs/screenshots/       # README 预览截图
└── user-data/              # 运行时自动生成：原件、SQLite 元数据、索引代与回收站（已加入 .gitignore）
```

</details>

<details>
<summary><b>本地 HTTP API 速查（写操作需携带请求头 <code>X-RAG-Lite: 1</code>）</b></summary>

| 方法 | 路径 | 说明 |
|---|---|---|
| `GET` | `/api/status` | 获取文档数、片段数、索引状态与模型信息 |
| `GET` | `/api/documents` | 获取按上传时间倒序排列的文档列表 |
| `POST` | `/api/documents` | 上传一个或多个文档（`multipart/form-data`，字段 `files`），返回逐篇状态与重复标记 |
| `DELETE` | `/api/documents/<id>` | 删除单篇文档并将原件移入 `user-data/trash` |
| `POST` | `/api/documents/batch-delete` | 单次索引发布原子批量删除多篇文档（`{"document_ids": [...]}`） |
| `POST` | `/api/rebuild` | 基于原件全量重建向量索引 |
| `POST` | `/api/search` | 执行混合检索（支持可选 `document_ids` 限定范围） |
| `POST` | `/api/ask` | 发起问答并持久化到会话记录（支持可选 `session_id`、`document_ids`） |
| `GET / POST` | `/api/sessions` | 获取会话列表 / 新建空白会话 |
| `GET` | `/api/sessions/<id>` | 读取指定会话的历史问答与引用快照 |

</details>

---

## 常见问题

- **端口被占用怎么办？**
  在 `.env` 里添加 `RAG_LITE_PORT=7870`，或在终端设置环境变量 `set RAG_LITE_PORT=7870` 后启动（环境变量优先）。
- **想迁移或备份知识库？**
  直接复制整个 `user-data/` 目录即可。删除的文档原件会先移入 `user-data/trash/`，不会立刻物理销毁。
- **PDF 是纯图片扫描件？**
  轻量版不包含 OCR 引擎，扫描版 PDF 会提示无法提取文本，建议先做 OCR 处理后再导入。
- **单次上传文件大小限制？**
  单文件上限 `20 MB`，接口单次请求上限 `80 MB`；通过网页界面一次选中大量文件时会自动按 **35 篇 / 55 MB** 分批上传，并在顶部汇总新增、重复与失败明细。
- **升级模型或版本后提示「索引需重建」？**
  点击页面顶部黄色提醒条右侧的 **「立即重建索引」** 按钮，系统会直接基于 `user-data/originals/` 原件升级索引，无需重新上传。

---

## 致谢与第三方许可

本项目依赖 Python、ONNX Runtime、NumPy、Flask、Waitress、Pydantic、pypdf 及 `BAAI/bge-small-zh-v1.5` 等优秀开源项目与模型，完整许可说明见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
