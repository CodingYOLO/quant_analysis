# astock-agent 会话交接 · 2026-12-21 10:21（北京时间）

## 本轮目标与边界

用户确认前一阶段盘中单股和基础 MCP 验证，要求 P0 候选真实访问层及最小生产只读接口本地开发、P1 设计、数据授权矩阵、独立 GitHub 增量备份与收盘部署方案。盘中禁止生产文件修改、部署、重启；实际生产部署仍需单独批准。用户已明确授权仅将审查过的本次成果备份到从远端 `main` 派生的独立 `codex/backup` worktree，不得携带本地领先 135 个提交、改 `main` 或触发自动部署。

## 本地成果与测试

- 网站候选代码：`MarketSnapshot.read_status()` 受锁保护元信息；`trade_calendar.cached_trading_day()` 只读已加载日历，不回源；`app/web/mcp_readonly.py` 提供继承 `require_auth` 的 `/api/mcp/status`、`/market`、`/history`、`/quotes`，本地在 `main.py` 注册。市场聚合每进程约 5 秒缓存、锁串行；历史最多 64 帧/5 个板块/60 分钟请求；批量最多 8 个规范代码。只读进程内快照与现有 deque；未调用 provider、LLM、自选/持仓、board/radar。概念映射仅已加载缓存命中才计算，否则明确缺失；交易日历未加载为 unknown；ETF 覆盖未证实。
- Mac 候选访问层 `P0RealAccess` 固定 GET 新路由、校验参数、5 秒超时和 64 KiB 响应上限；**未注册 astock_real 新工具，也未对生产新路由发请求**。原 `get_real_stock_snapshot` 的现有能力保留。
- `docs/MCP_P1_DESIGN_20261221.md` 审计 D/W/M K、分钟限制、指标、个股资金、筹码、只读筛选与多周期；`docs/MCP_DATA_AUTHORIZATION_MATRIX_20261221.md` 按供应商与 Tool 明确 AI 转传待核；`docs/MCP_P0_DEPLOY_PLAN_20261221.md` 给出文件、鉴权、负载、备份、回滚与验收清单。AGENTS、README、能力目录同步更新，新增工具仍列未开放。
- 本地 MCP 测试 **12 passed**，候选 Web 路由 **5 passed**，相关日历/全推解析/实时资金回归 **44 passed**；主 App 本机模拟鉴权实测未认证 401、MOCK 凭据 200、未配置密码 503；8 个并发模拟请求只复制一次市场快照（均未接生产），MOCK 5400 行市场+行业聚合十次均值约 14 毫秒，不等于真实 Web 负载。旧网站基线 4 失败未改预期、未重跑。`git diff --check` 通过；P0 候选补丁可对本地业务版本 `git apply --reverse --check`。

## GitHub 与生产状态

- `git ls-remote` 确认远端 `main` 为 `4174f3bb9d6cbf90697f3c61adb39dfde7f7f3bf`，与本地 `origin/main` 一致；远端未有 `codex/backup`。本地 `main` 为 `7fe9d398...`，比远端领先 135 提交，保持不变。
- 独立 worktree `/private/tmp/astock-codex-backup-20261221` 已从远端 SHA 创建 `codex/backup`。只拷入经审阅的新文件；原主分支已跟踪的五个文件仅保存最小 diff 补丁，不把整份含 135 提交后变化的网站文件复制到备份分支。未纳入任务附件、历史记录、缓存、虚拟环境、用户数据、凭据或包含生产 IP 的 SSH 启动脚本。此分支为技术增量备份，不是可直接部署的网站版本。
- 已在独立 worktree 提交 `91b73b3b9154c7761058c95f0713f8a66da71f90` 并精确 Push `refs/heads/codex/backup:refs/heads/codex/backup`。`git ls-remote` 复核远端备份分支 SHA 与本地提交一致，远端 `main` 仍为 `4174f3bb9d6cbf90697f3c61adb39dfde7f7f3bf`；初次提交文件清单为经审查的 21 个技术文件；此后已在同一备份分支增量补记 Handoff 和 P0 鉴权/并发安全测试，最终远端 SHA 应以 `git ls-remote origin refs/heads/codex/backup` 为准。当前环境无 `gh`，故未通过 GitHub REST 独立列取文件；远端 SHA 与本地内容寻址提交一致是文件清单核验依据。生产未修改、未部署、未重启；部署方案只是候选，收盘后仍需用户单独批准。

## 未完成的验收

供应商 AI 转传许可、交易日历缓存可用率、概念缓存覆盖、ETF 真实覆盖、完整路由负载/并发、真实响应单位及生产健康验收未完成。相应 REAL Tools 保持关闭。下阶段先完成上述本地及许可闸门，再申请非交易时段精准部署；部署后逐个启用并做自然语言端到端测试。
