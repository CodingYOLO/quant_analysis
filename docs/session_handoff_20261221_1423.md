# astock-agent Handoff — 2026-12-21 14:23 北京时间

## 本轮目标与证据

- 完整读取九章 `MCP_REAL_WORLD_ACCEPTANCE_TASK.md` 并以 UTF-8 原样保存为 `docs/MCP_REAL_WORLD_ACCEPTANCE_TASK.md`，12,166 bytes，SHA-256 `0096fb5e6562feb43faeb40c14d5c5fe6ac9db2f5ca6211d36d6da23969fe6c5`；原附件与保存文件字节一致。它补充此前任务，不解除生产、凭据、授权与 GitHub 约束。
- 实际 `astock_real` 仍只开放单股快照及静态能力目录。生产 `/api/mcp/status`、`/api/mcp/research` 返回 404；新候选路由未部署。生产只读元数据：`data_cache/factor_table` 有 181 个 v45 文件，最近 `20261218_v45.parquet`，Parquet 元数据为 5578 行、189 列；本轮未读取生产因子行或凭据，也未修改生产文件/服务。
- 真实用户八个投研问题目前均未通过。单股自然语言报价有历史验证；它不等于市场、板块或候选筛选能力。普通 ChatGPT 对话直连继续作为独立任务。

## 本地开发与路线图

- `mcp_server/research_preview.py` 使用新鲜的 Web A 股内存行与已有行业/概念映射、板块历史，复用网站 `sector_board`、`concept_flow_ranking`、`fund_ranking`、`trajectory_label`；返回有限排名、覆盖、时间跨度、概念重叠及 L1 主动资金估算说明。不回源、不读私人自选、不返回全市场明细。
- `mcp_server/factor_screen_preview.py` 只读取已存在、七日内的 `*_v45.parquet` 投影列，复用 `_FACTOR_INDEX` / `_apply_condition`；前收盘因子筛选与新鲜快照回踩观察均最多 10 行，不调用会写历史或冷回源的 `/api/screen`。缺缓存/列/概念映射则显式不可用。候选只是观察线索，不是交易指令。
- `app/web/mcp_readonly.py` 增 `/research`、`/screen` 候选，10/30 秒锁与缓存、参数上限及既有鉴权；`mcp_server/real_access.py` 增固定路径候选读取方法。**`enable_data_routes=False` 默认关闭全部金融数据新路由，`astock_real` 未注册新 Tool。**
- AGENTS、运维手册、MCP README/能力目录/发布方案已记录真实场景验收和状态区分。能力审计新增能力—接口—八场景矩阵：第一批市场/板块/只读选股，第二批批量行情与多周期，第三批完整复盘，分钟线单列条件性第四批。幕数据独立接口审计继续，不阻塞已授权网站数据的本地实现。

## 测试与风险

- `.venv/bin/python -m pytest -q tests/test_factor_screen_preview.py tests/test_research_preview.py tests/test_mcp_readonly.py mcp_server/tests/test_p0_preview.py tests/test_mcp_p1_local.py --disable-warnings`：**24 passed, 2 warnings**；`.venv-mcp/bin/python -m pytest -q mcp_server/tests --disable-warnings`：**15 passed**。使用合成 MOCK 数据验证板块函数口径、过期行情排除、历史缺口、只读缓存筛选、默认 404、鉴权及并发缓存；没有把 MOCK 当真实验收。独立 `.venv-mcp` 原不含 pandas，故两组网站候选模块测试移入 `tests/`，不安装依赖。旧网站 4 个已知基线失败未改测试预期。
- 先前开发机合成负载：5400 行研究汇总均值 90.8 ms、最大 106.3 ms；5578 行因子缓存筛选初测均值 137.4 ms、最大 178 ms，优化后未重测。并非生产 CPU 或真实数据质量证据。
- 待办：供应商 AI 数据转传/调用额度许可、真实覆盖和单位、板块映射与因子表时效、ETF 历史、复权/除权、生产鉴权和低负载验收。生产改动及重启须收盘后另获单独批准；不因仅有状态接口可用而部署。发布前按 `MCP_P0_DEPLOY_PLAN_20261221.md` 逐文件差异/哈希/备份/回滚，禁止覆盖生产 `.env`。

## GitHub 与下一步

- 生产部署：**无**。本地 `main` 和 135 个未推历史提交保持原状；GitHub main 远端 `4174f3bb9d6cbf90697f3c61adb39dfde7f7f3bf`。本轮增量备份仅从独立 worktree 的 `codex/backup` 提交安全审查文件，不从本地 main 派生、不触发生产部署。首个本轮提交 `604854a9ecb32f0127b07691cd3aaa4960a0b3f3` 已 Push，并用 `git ls-remote` 核实远端 SHA 与 14 文件清单，远端 main 不变；本 Handoff 的结果补记将再做一次文档增量提交并核对远端。
- 运维手册 `docs/Codex接管与运维手册.md` 已在本机更新，但含生产主机地址与具体 SSH 操作示例，沿用既有安全边界**不纳入 GitHub 增量备份**；AGENTS 与本 Handoff 记录可备份的通用规范。附件和本次候选代码经凭据模式与清单审查，无真实 Token、原始付费行情、用户数据或缓存文件。
- 后续先做真实数据许可与安全验收，批准后非交易时段发布具投研价值的组合包；再用**全新 Codex 会话**逐项问八个自然语言问题，记录真实工具、行情时间、覆盖、缺失和是否通过。未通过的场景不可写为完成。
