# 拾微（Shiwei）· 文献助手独立分发版

面向科研人员的本地优先文献简报与阅读助手。按自定义课题从 PubMed 定时收集文献，结合期刊指标分级，用本地或在线模型生成结构化摘要与相关性评分，输出可离线打开的单文件 HTML 简报，并提供全文内嵌阅读、标注、翻译、AI 问答与跨设备同步。

**拾微是独立分发版**：面向普通用户，带首次向导、设置中心与用户级 NSIS 安装包；不预置任何课题，默认数据根位于 `%LOCALAPPDATA%\ShiweiData`，与程序目录完全分离。当前版本 `1.5.2`。

> 数据默认保存在本机，不依赖云端服务；无需配置 AI 模型即可完成收集、阅读、标注与非 AI 翻译。

## 安装（Windows）

从 [Releases](https://github.com/stardustFFF/shiwei/releases) 下载 `v1.5.2` 的发布资产：

| 资产 | 说明 |
|---|---|
| `Shiwei-Setup-1.5.2.exe` | 用户级 NSIS 安装包（约 16 MB），无需管理员权限，默认安装到 `%LOCALAPPDATA%\Shiwei`，创建桌面与开始菜单快捷方式；卸载默认保留用户数据 |
| `Shiwei-1.5.2-portable-win64.zip` | 免安装便携版（约 21 MB），解压后运行 `Shiwei\Shiwei.exe` |
| `SHA256SUMS.txt` | 上述两个资产的 SHA-256 校验值 |

静默安装参数：`/S`（静默）、`/CLEARDATA`（清空旧数据）；静默卸载参数：`/S /DELETEUSERDATA`（同时删除用户数据）。默认卸载与覆盖安装均保留原有课题、文献库、简报与标注。

首次启动会弹出五步向导，配置数据目录、课题、AI 模型、云同步与 Zotero；不配置 AI 也可直接使用。

## 核心功能

- **课题驱动的文献流水线**：在界面或 `config.json` 中定义主课题与补充课题（PubMed 检索式、时间窗口、结果上限），按影响因子 / JCR 分区 / 中科院分区自动分为主要解读、补充阅读、低相关三档。
- **课题助手**：在中文表单中填写主要内容并点选限定项，自动转换中英关键词并生成 PubMed 检索式；支持搜索预览与随时中止收集。
- **AI 摘要与问答**：支持任意 OpenAI 兼容接口；翻译支持 AI 模型或微软翻译 / CNKI / MyMemory 非 AI 引擎；内置阅读助手划线翻译。
- **单文件 HTML 简报**：无外部资源依赖，含实时搜索、筛选、阅读标记（已读 / 值得读 / 不相关 / 收藏）、1–5 分评分、标记导入导出与 A4 打印样式。
- **全文阅读与标注**：内嵌出版商原网页窗口（系统 Edge `--app` + CDP 桥接，绕过 iframe 限制），支持选区标注、PDF 选区读取、导航控制与「纳入 Zotero」。
- **桌面与移动访问**：桌面端为独立 Edge 应用窗口；本地 HTTP 服务（`127.0.0.1:8766`）提供局域网 / Tailscale 访问与扫码授权，电脑与手机标记自动同步。
- **网盘云同步**：通过网盘目录在两台电脑间同步配置、文献库、简报与标注，采用 LWW 合并与 SHA-1 校验。
- **首次向导与设置中心**：五步引导（数据目录 / 主课题 / AI 模型 / 云同步 / Zotero），设置中心可修改数据根、管理课题、配置模型与同步、检测 Zotero 连接。

## 技术栈

| 层 | 实现 |
|---|---|
| 后端 | Python 3.11+，SQLite（`lit.db`），本地 HTTP 服务（默认端口 8766） |
| 前端 | 单文件 HTML / CSS / JavaScript，无构建步骤 |
| 桌面 | 系统 Microsoft Edge `--app` 模式 + CDP 桥接（Windows） |
| AI | OpenAI 兼容 API（可选）；API Key 加密保存在本机 `data/settings.json` |
| 数据源 | PubMed E-utilities、Europe PMC、journalcompass.com 期刊指标 |

## 目录结构

```
.
├── src/                 # 后端与前端生成器（核心代码）
│   ├── lit_app.py       # 桌面程序、--service / --pipeline 入口与 CDP 桥接
│   ├── product.py       # 应用标识、引导配置、数据根解析与 seed 初始化
│   ├── console_ui.py    # 首次向导与设置中心前端注入
│   ├── run_pipeline.py  # 完整流水线入口
│   ├── fetch_pubmed.py  # PubMed 检索与分级
│   ├── summarize.py     # 摘要与相关性评分
│   ├── generate_html.py # 单文件 HTML 简报生成器
│   ├── serve_digest.py  # 本地 HTTP 服务与手机访问
│   ├── ai_assistant.py  # AI 问答、翻译与课题方案
│   ├── cloud_sync.py    # 网盘目录同步
│   └── static/          # PWA 图标与 Service Worker
├── packaging/           # NSIS 用户级安装器模板
├── prompts/             # 摘要提示词
├── seed/                # 首次运行示例配置与期刊指标缓存
├── assets/              # 应用图标
└── Shiwei.spec          # PyInstaller 打包配置
```

## 快速开始

```bash
# 1. 安装依赖（Python 3.11+）
pip install -r requirements.txt

# 2. 准备示例配置（首次运行时也会自动从 seed 补齐）
cp seed/config.json ./config.json

# 3. 编辑 config.json，填入你自己的课题检索式与筛选条件

# 4. 运行完整流水线（抓取 PubMed → 摘要评分 → 生成简报）
python src/run_pipeline.py

# 5. 启动本地 Web 服务（浏览器打开 http://127.0.0.1:8766）
python src/serve_digest.py
```

生成的 `reports/digest_YYYYMMDD.html` 可直接双击离线打开，或发送至手机浏览器使用。

可选：在设置中心填入任意 OpenAI 兼容接口以启用 AI 摘要与问答；不配置时仍可使用关键词检索、非 AI 翻译、阅读与标注。

## 数据根与配置

优先级：`LITASSISTANT_BASE` 环境变量 > 源码运行时的项目根 > `%APPDATA%\Shiwei\bootstrap.json` 中的 `data_root` > `%LOCALAPPDATA%\ShiweiData`（冻结版默认）。

数据根下包含：`config.json`（课题与筛选规则）、`data/lit.db`（文献库）、`data/marks.json` / `reading.json`（标记与标注）、`reports/`（简报）、`prompts/`、`logs/`、`backups/`。运行时生成的 `data/token.txt`、`bridge_info.json` 与浏览器 profile 均含凭据或登录态，已加入 `.gitignore`，请勿提交。

`seed/config.json` 不含任何预置课题，仅提供筛选与模型默认参数。

## 打包（Windows）

```bat
:: 1) 冻结程序（PyInstaller）
python -m PyInstaller --noconfirm --clean Shiwei.spec

:: 2) 编译用户级安装包（NSIS 3.x，需将 PROJECT_ROOT 指向仓库根目录）
makensis /DPROJECT_ROOT=<仓库绝对路径> packaging\installer.nsi
```

安装包默认输出 `<PROJECT_ROOT>\installer\Shiwei-Setup-1.5.2.exe`，程序文件取自 `<PROJECT_ROOT>\dist\Shiwei\*.*`。

安装器支持静默参数：`/S`（默认保留旧数据）、`/S /CLEARDATA`（清空旧数据）；卸载器支持 `/S`（保留数据）、`/S /DELETEUSERDATA`（同时删除配置与用户数据）。升级覆盖安装默认沿用旧配置与旧数据目录。

构建注意：覆盖安装前先退出运行中的 `Shiwei.exe`，否则文件占用会导致 `--clean` 失败或旧文件残留。冻结版由服务进程拉起自身 exe 时，个别环境下子进程会立即以退出码 5 退出；`start_pipeline` 会依次尝试多种启动策略，全部失败时回退到服务进程内守护线程直接执行 `run_pipeline.main()`，诊断见 `logs/pipeline_spawn.log`。

## 数据来源

文献元数据来自 PubMed E-utilities（NCBI）与 Europe PMC；期刊指标来自 journalcompass.com（LetPub / Clarivate 与中科院分区数据）。外部服务的使用条款不受本项目许可证覆盖。

## 许可证

本项目以 [MIT License](LICENSE) 开源，Copyright (c) 2026 stardustFFF。
