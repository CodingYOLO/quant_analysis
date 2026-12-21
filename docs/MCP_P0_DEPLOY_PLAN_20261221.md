# P0 收盘后稳定版部署方案（待单独批准）

> 2026-12-21 真实场景优先级调整：以下五文件「仅状态接口」方案保留为历史备选，**不因本地状态接口可发布就默认重启生产**。收盘后优先提交有实际投研价值的市场/板块/只读筛选组合包；在供应商 AI 转传许可、同源真实数据口径、鉴权与负载验收均完成并获得单独部署批准前，不发布这个组合包。交易时段生产零修改。

## 真实场景组合包候选（未获部署批准）

| 能力 | 本地候选与复用来源 | 发布阻塞 |
| --- | --- | --- |
| 市场/板块研究 | 新 `mcp_server/research_preview.py`；`/api/mcp/research` 复用 Web 内存快照、缓存行业/概念映射、已有 `sector_board`、`concept_flow_ranking`、`fund_ranking`、`trajectory_label`，10 秒结果缓存 | 真实全市场覆盖、概念映射、L1 主动资金估算与网站同源核对；CPU/并发、字段单位、供应商 AI 转传许可 |
| 因子/回踩筛选 | 新 `mcp_server/factor_screen_preview.py`；`/api/mcp/screen` 仅投影读取已有 v45 Parquet，复用 `_FACTOR_INDEX` 与 `_apply_condition`；盘中回踩再接新鲜快照，30 秒结果缓存、最多 10 行 | 因子日期与交易日、停牌/ST/除权、复权/MA 口径、真实产出和负载；不能调用会写历史和冷回源的 `/api/screen` |
| 市场、历史、批量 | 既有 `/api/mcp/market`、`/history`、`/quotes` 本地候选 | 真实质量、ETF 覆盖、分钟历史缺口、鉴权与负载、转传许可 |

组合包涉及的**精确候选生产文件**为下文原五文件，加 `mcp_server/research_preview.py`、`mcp_server/factor_screen_preview.py`；Mac 本地 `mcp_server/real_access.py` 与 `mcp_server/capabilities.json` 随本机客户端发布，**不属于生产同步文件**。生产实际差异、依赖、哈希和逐文件备份须在获批发布前重新核对，不能直接照此表 rsync。数据路由由 `enable_data_routes=False` 默认关闭；若获批开放，需显式改开关并重新测试所有一起开启的路由，不能只验收一个路由。当前尚无真实 MCP 新 Tool，八项自然语言场景均未通过。旧状态接口单独部署会重启单进程 Web，却不能解决用户盘中市场分析问题，因此暂不建议单独发布。

本地 MOCK 相关回归 24 passed；5400 行/120 行业/200 概念/64 历史帧研究汇总五次均值约 90.8 毫秒、最大约 106.3 毫秒；5578 行合成因子缓存筛选初测五次均值约 137.4 毫秒、最大约 178 毫秒，后续优化后需重测。上述为开发机合成数据，**不是生产负载证明**。收盘后若获批准，先低频只读核对 Web 实际行业/概念、因子缓存日期和样本覆盖，再做单并发/受限并发负载、无凭据 401/有效凭据 200、缺缓存与断流故障、旧页面/采集回归、10/30 秒缓存效果，最后按逐文件备份及哈希回滚。发布版本记录本地源码哈希和 GitHub 备份 SHA 映射；生产 Git HEAD 不作发布凭据。

## 本次范围与业务基线

本次候选仅发布**市场/数据源状态元信息**：`GET /api/mcp/status`。`make_router()` 默认 `enable_data_routes=False`，网站 `main.py` 未传启用参数；`/api/mcp/market`、`/api/mcp/history`、`/api/mcp/quotes` **不注册（404）**，新 `astock_real` MCP Tools 也不注册。未确认 AI 转传授权或数据质量的金融能力保持关闭。状态接口只读现有 Web 内存元信息与已加载交易日历；日历未加载返回 `unknown`，不冷回源。未来开放数据路由须另审授权、质量、负载并单独批准代码变更。

生产业务版本以当前运行文件为基线，不能以生产 Git HEAD 或 GitHub `main` 代替。GitHub `codex/backup` 只作增量备份，**不是生产部署来源**。部署记录必须包含北京时间、生产实际文件 SHA-256、候选文件 SHA-256、备份目录、服务 PID、部署后 SHA-256、验证与回滚结果。

## 精确文件与 API

| 生产文件（相对 `/home/ubuntu/astock-agent`） | 本地改动与必要性 |
| --- | --- |
| `app/data/fullpush/snapshot.py` | 新增受锁保护的 `read_status()`；不改接收流程 |
| `app/strategy/trade_calendar.py` | 新增 `cached_trading_day()`；未加载即未知，不调用供应商 |
| `mcp_server/p0_preview.py` | 候选路由依赖的纯函数状态/新鲜度计算；无网络 |
| `app/web/mcp_readonly.py` | 新窄路由；默认仅注册 `/status`，其余数据路由关闭 |
| `app/web/main.py` | 注册默认关闭数据路由的 `make_router(require_auth)`；原网站页面/API 不变 |

仅同步这 **5 个文件**。禁止仓库根目录批量 rsync、`--delete`，禁止同步 `.env`、`.env.*`、虚拟环境、`data_cache/`、数据库、日志、用户文件和 Git 历史。`app/web/mcp_readonly.py` 与 `mcp_server/p0_preview.py` 为新增文件，回滚时按发布前不存在状态删除；其余恢复各自生产备份。Mac 侧 `mcp_server/real_access.py` 不部署；不改 systemd、cron、供应商连接配置。

旧 `/api/realtime/raw` 继续复用现有采集内存；本轮不新增供应商 API、TCP/NATS 登录、HTTP 回源、付费调用或金融数据外传。状态接口用现有 Web Basic/Cookie 鉴权；未配置密码时拒绝匿名（503）。已有真实 MCP 工具维持原单股范围。

## 本地验收与未完成的生产验收

- 2026-12-21 本地 MOCK/回归：`tests/test_mcp_readonly.py`、`mcp_server/tests/test_p0_preview.py`、`tests/test_fullpush_parser.py`、`tests/test_trade_calendar.py` 共 **30 passed**；主 App `TestClient` 验证无凭据 401、模拟凭据状态 200、市场/批量数据路由 404；独立路由显式启用时的参数上限、五秒市场缓存及 8 并发只复制一次快照。此前 5400 行 MOCK 市场聚合 10 次均值约 18.4 毫秒、最大约 21.8 毫秒，**该数据路由本次关闭**。P1 测试另有 5 passed，不属于本次部署。旧基线四项失败按历史记录，不改预期。
- **状态接口满足本地候选发布条件**；生产鉴权、日历未知、全推/新浪兜底状态、重启后采集恢复、单进程负载与回滚尚未实测，不能称生产验收完成。市场概览/广度、板块资金、滚动历史、股票/ETF 批量仅有 MOCK 与少量快照覆盖验证，**未满足真实数据开放条件**。
- 状态接口只返回来源、全推/任意来源更新时间和年龄、运行标志、快照证券数及交易时钟阶段；不含行情价格、原始明细或个人数据。部署前再次审阅响应键、源码 diff、候选哈希和依赖可导入性。

## 收盘执行步骤（均须用户单独批准）

1. 北京时间收盘且后台扫描/定时任务空闲时，核对 `astock-web.service`、PID、首页与旧单股 API、采集状态、近时错误日志；记录目标文件存在性与 SHA-256。生产 `.env` 仅原地保留，**不读取、复制或覆盖其值**。如生产文件有额外人工改动，停止发布并重做差异审查。
2. 在服务器本地建带时间戳的本次备份目录，逐文件备份并存“新增/原有”清单及 SHA-256。对五文件逐项 `rsync --dry-run`，核对源/目标/数量；然后精准同步，不传目录根或附加文件。同步后核对哈希及 Python 语法/导入。
3. 路由代码需**一次**非交易时段 `astock-web.service` 重启生效。确认服务 active、PID 更新、`/login`/首页、原有页面/API、行情采集重新就绪；观察 CPU、内存、响应、错误日志与后台任务。现有业务退化即回滚。
4. 以已有鉴权低频验收：`/api/mcp/status` 无凭据 401、有效凭据 200，包含 `source`、`fullpush_age_seconds`、`snapshot_age_seconds`、`clock_phase`、`trade_day_confirmed` 等且不含行情值/个人数据；日历未加载显示 `unknown`。确认 `/api/mcp/market`、`/api/mcp/history`、`/api/mcp/quotes` 为 404，旧 `/api/realtime/raw` 单股和核心页面正常。休市快照陈旧属预期，不写为 live。
5. 任一项失败，按备份清单恢复原有三文件、删除本次新增两文件，非交易时段重启并复验旧页面/API、采集与日志。记录回滚前后哈希、服务状态、异常原因。成功则更新最新 Handoff：实际文件清单及哈希、重启时间、验证、已知限制、回滚目录与 GitHub 备份 SHA。

**当前仅授权本地准备与安全只读核验；本文件不是部署许可。交易时段不修改、同步或重启生产网站。**
