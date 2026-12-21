# astock-agent 会话交接 · 2026-12-21 13:22（北京时间）

## 本轮目标与生产边界

用户要求幕数据审计形成阶段性数量结论，核查此前所谓“35 秒延迟”，盘点所有本地未部署成果，优先准备收盘后 P0 稳定版发布，另建网站功能需求清单，并将普通 ChatGPT 对话接入 MCP 留作独立研发。交易时段仅本地开发与低风险只读核验；**没有修改、部署或重启生产网站**，生产变更仍须收盘后用户单独批准。

## 实测与结论

- `docs/MUSHUJU_API_COVERAGE_AUDIT.md` 的官方相关接口矩阵有 **38 行、40 个不同文档 URL**。已证实项目使用的账号路径仅现有沪深 L1 → Web 快照，其他 37 行未有账号权益实测；官网接口存在不代表已购或需另购。第 37 项分时均价在代码未映射，是否在正式原始流实际到达仍待脱敏计数。已解析五档、换手、量比、内外盘等在网站部分利用，但尚未扩大到真实 MCP 白名单；标准分钟 K、供应商事件和独立资金/指标接口未接入。权限/费用/AI 转传仍待供应商书面或控制台证据。
- 对先前“35 秒”做测量口径复核：第一次只记录上游 `ts=13:04:53`，**没有同时记录请求服务器时间**；35 秒是后续工具结束后才推算，不能作为行情延迟数据，已在审计报告纠正。13:16:45、13:16:53、13:17:01 北京时间，通过现有受保护 `/api/realtime/raw` 对 `600000.SH`、`600519.SH`、`000001.SZ`、`300750.SZ` 作三次低频只读时间戳采样，服务器同钟计算年龄 0.5–5.5 秒且各股时间戳推进。上午 `600519.SH` 约 1.3–2 秒，数量级相同；没有持续全局迟滞证据，但不能确定先前单点成因或供应商精度。
- 另查 `510300.SH`、`159915.SZ` 两只 ETF，现有快照存在且年龄约 1.5/2.5 秒。先前 `510300` 无后缀被解析成 `510300.SZ`，不能据此判断 ETF 缺失。均只输出存在性、字段数或时间，不输出价格、凭据、付费原始数据；未新建正式行情连接，未知收费 HTTP 接口请求数 0。官网公共测试端不再重试。

## 本地文件与发布状态

- 调整 `app/web/mcp_readonly.py`：`make_router()` 默认只注册已鉴权 `/api/mcp/status`；市场、历史、批量行情必须显式 `enable_data_routes=True` 才注册。`app/web/main.py` 使用默认值，因此收盘候选仅状态元信息，真实金融数据新工具仍关闭。`tests/test_mcp_readonly.py` 新增默认关闭与主 App 404 验证，保留显式启用时的 MOCK 参数/并发测试。
- 更新 `docs/MCP_P0_DEPLOY_PLAN_20261221.md`：精确五个网站文件、生产哈希/备份、rsync dry-run、一次非交易时段重启、原页面/API 与新状态接口验收、失败回滚；**此方案不是部署许可**。`docs/LOCAL_RELEASE_READINESS_20261221.md` 区分状态接口本地候选与其余 P0/P1 阻塞项；新增 `docs/WEBSITE_FEATURE_BACKLOG_20261221.md` 等待用户具体网站需求。更新 `AGENTS.md`、README、Codex 运维手册及 `docs/CHATGPT_DESKTOP_MCP_20261221.md`，把 ChatGPT 普通对话连接列为独立研发任务。
- 本地测试：`.venv/bin/python -m pytest -q tests/test_mcp_readonly.py mcp_server/tests/test_p0_preview.py tests/test_fullpush_parser.py tests/test_trade_calendar.py` 在最终主 App 404 断言加入后为 **30 passed**；`.venv/bin/python -m pytest -q tests/test_mcp_p1_local.py` 为 **5 passed**；`.venv-mcp/bin/python -m pytest -q mcp_server/tests/test_catalog.py mcp_server/tests/test_real_access.py` 为 **8 passed**。一次误用网站 `.venv` 跑 MCP 测试出现 `ModuleNotFoundError: mcp`，换用项目既有 `.venv-mcp` 后通过；未安装依赖。旧四项基线失败原样保留，未改测试预期。
- 生产状态：仅既有鉴权 Web API 的轻量只读采样；无生产文件、服务、配置、cron、数据源连接变更。P0 真正市场/历史/批量工具、P1 实际分钟/ETF历史与普通 ChatGPT 接入均未发布。

## 版本与下一步

主工作区 `main` 原有未提交成果及本地领先 135 提交保持不动。按既有独立 worktree `codex/backup` 方案，仅将本轮经审查的最小文件/补丁与技术文档单独 Commit、Push，并核对远端 SHA、文件清单和 `origin/main` 不变；本 Handoff 在 GitHub 备份完成后补记最终 SHA。完成本地测试/安全审查后，等待用户在收盘后对**状态接口精确部署**的单独批准；市场、历史、批量路由及新 REAL MCP Tool 不随之开放。

运维手册在本地已同步本轮状态接口发布规范；其历史全文含生产主机定位及大量既有记录，按“只备份本轮安全审查成果”原则不将整份历史手册复制到独立备份分支。本轮可公开的具体发布步骤已完整写入 P0 部署方案和本 Handoff。

备份 worktree 基于较旧远端 `main`，原先尚无 P0 的 `snapshot.read_status()`、`cached_trading_day()` 和 `main.py` 路由注册补丁；本轮仅将这三处最小补丁及 `.venv-mcp/` 忽略规则补齐，**没有复制本地主工作区整份历史网站文件**。隔离 worktree 在其远端基线上运行对应 P0/解析器/日历测试为 **28 passed**，而主工作区最终相应测试为 **30 passed**；两者旧基线测试数量不同，备份分支仍不是生产部署来源。

## GitHub 增量备份核验

本轮独立 worktree Commit 信息为 `Gate P0 data routes and document release readiness`，SHA `3eb16baf285892af7c7eae0879b15bdf7086110f`；提交共 15 个经审查的技术文件，包括最小 P0 补丁、测试、审计/发布/需求文档及本 Handoff。`git push origin HEAD:refs/heads/codex/backup` 成功，`git ls-remote` 核对远端 `codex/backup` 与该 SHA 相同，远端 `main` 仍为 `4174f3bb9d6cbf90697f3c61adb39dfde7f7f3bf`。备份分支自远端 main 起仅有 12 个独立备份提交，没有携带本地领先的 135 个历史提交；未触发生产部署。本段备份验证记录将在后续单独文档提交中保存，最终远端 SHA 以再次 `git ls-remote` 的结果为准。
