# astock-agent MCP 金融数据能力审计与分阶段实施计划

> 2026-12-21 14:20 更新：以下「真实场景验收矩阵」优先于本文较早的待建设描述；旧记录保留作为阶段历史。`codex/backup` 已获批准并在使用，文末早期的“待确认方案”已过时。真实工具仍仅有单股快照，新增研究/筛选接口只是本地候选。

## 真实场景验收矩阵（附件九章补充）

依据 `MCP_REAL_WORLD_ACCEPTANCE_TASK.md`。状态含义：**线上**为当前真实 MCP 可调用；**本地候选**为代码和 MOCK 测试完成、生产未部署且 REAL Tool 未注册；**缺口**为尚无安全完整数据或授权。每项最终须在全新 Codex 会话自然语言验收，记录工具、来源、交易日和行情时点、覆盖、计算口径、缺失及失效条件。

| 用户场景 / 验收问题 | 现有网站数据与计算 | MCP 工具及生产只读接口 | 当前证据 / 状态 | 发布前置条件与批次 |
| --- | --- | --- | --- | --- |
| 1 今天市场整体强弱 | `MarketSnapshot` 内存、`realtime_fund.sector_board`、广度/成交聚合 | 本地候选 `P0RealAccess.market/research` → `/api/mcp/market`、`/research` | 本地 MOCK 汇总与网站纯函数排名一致；线上仅单股，**未通过** | 真实样本覆盖、量额单位、鉴权/负载、AI 转传许可；第一批 |
| 2 最强五板块 | 申万行业与缓存概念映射、`sector_board` / `concept_flow_ranking` | 候选 `/api/mcp/research` 返回限量强度与资金榜 | 本地 MOCK 通过；概念映射缓存缺失则无概念榜；**未通过** | 真实板块成分及覆盖核对、概念重叠说明；第一批 |
| 3 持续流入与兑现 | Web `_SECTOR_HISTORY` 最多 64 帧约 32 分钟、L1 内外盘估算 | 候选 `/api/mcp/history` 与 `/research` | MOCK 能保留时间点并提示缺口；不代表完整盘中连续性；**未通过** | 真实历史覆盖、重启缺口、估算口径校验；第一批 |
| 4 相对强势个股 | v45 因子表、RPS/涨幅；Web 内存快照 | 本地候选 `P0RealAccess.screen` → `/api/mcp/screen`，随后批量 `/quotes` | 生产现有缓存元数据 20261218、5578 行/189 列；未读生产行；MOCK 测试通过；**未通过** | 缓存时效与字段、全市场覆盖、只读筛选负载、授权；第一批 |
| 5 上升趋势回踩观察 | v45 RPS/MA 与实时价，复用 `_FACTOR_INDEX`/`_apply_condition` | 候选 `/api/mcp/screen?mode=pullback` + `/quotes` + P1 指标 | MOCK 排除过期快照/ST、限定 RPS 和 MA；缺历史指标和风险条件真实校验；**未通过** | 精确口径/复权、停牌/除权、失效条件与风险；第二批 |
| 6 创业板/科创50 ETF 多周期 | Web ETF 快照可能存在；P1 本地 D/W/M 指标计算 | 候选 `/quotes` + P1 K 线/指标（无生产安全 API） | ETF 两代码曾只读看到快照，历史来源/复权/覆盖未证；**未通过** | ETF 可信日线缓存与实际权限、交易时点、指标同源比对；第二批 |
| 7 板块内技术条件筛选 | 缓存概念成分、v45 因子表 | 候选 `/api/mcp/screen` 限条件/行数，P1 指标 | MOCK 可按缓存概念成员和因子过滤；概念缓存缺失返回缺口；**未通过** | 板块映射版本、真实筛选和网站同源比对；第二批 |
| 8 收盘完整复盘 | 广度、板块历史、收盘日线/因子与 P1 | 组合上述安全接口；尚无综合 REAL Tool | 能力未齐，**未通过** | 收盘状态、完整数据覆盖、盘中历史缺口、风险归因；第三批 |

当前线上 `get_real_stock_snapshot` 的单股自然语言链路有历史验证，只满足基础报价，不构成上述八项通过。`get_data_capabilities` 为静态目录。`/api/realtime/raw` 可复用单股；原 `/api/realtime/board` 会混入私人关注并触发外部/冷计算，`/api/screen` 会写选股历史和冷构建，因此综合场景使用窄只读候选接口。分钟 1/3/5/15/30/60 K 线与技术指标单列第四批，须核实幕数据原生分钟权限、历史覆盖、复权和质量；L1 采样不得冒充标准分钟线。筹码、龙虎榜、详细五档以及普通 ChatGPT 对话接入仍为独立缺口，不因本地代码存在而开放。

本轮本地增量：`research_preview.py` 复用现有板块纯函数，限新鲜内存快照、榜单和历史行数，说明概念重叠与主动资金估算；`factor_screen_preview.py` 仅投影读取现有 `*_v45.parquet`，复用网站因子条件，最多 10 条，支持前收盘因子筛选和盘中回踩观察，缺失或过期显式返回。`/research`、`/screen` 与已有数据路由同处默认关闭开关；真实 MCP Tool 未注册。MOCK/路由相关回归 **24 passed**（2026-12-21），不代表生产负载和真实场景验收。外部授权矩阵见 `MCP_DATA_AUTHORIZATION_MATRIX_20261221.md`；幕数据接口继续独立审计，不阻塞现有网站数据的安全本地开发。

审计日期：2026-12-21（北京时间）。依据：`docs/MCP_DATA_EXPANSION_TASK.md` 全部十八章、当前仓库代码、AGENTS、最新 Handoff、两份旧 MCP 方案，以及既有 CLI/SDK 测试记录。本报告区分**代码存在**、**生产运行**和 **MCP 已开放**。未在盘中或供应商后台实测的权限、时效和数据质量均标为待验证。

## 1. 当前真实链路及证据级别

`Codex STDIO → astock_real → ManagedRealAccess → Mac 127.0.0.1 临时 SSH 转发 → 生产 Web 127.0.0.1:8000 → HTTP Basic → GET /api/realtime/raw → Web 进程内 MarketSnapshot.get()`。SSH 转发随 MCP 进程启动/退出；访问器只接受一只 `NNNNNN.SH/SZ/BJ`、固定 GET 路径，5 秒 HTTP 超时、64 KiB 响应上限与字段白名单。它不 import 网站模块、不建立第二个全推连接。真实数据失败不会回退到 `astock_mock`。

当前已开放金融数据工具仅 `get_real_stock_snapshot`；`get_data_capabilities` 只返回本地静态能力目录，不访问金融数据。既有 CLI 和 MCP SDK 在独立新会话调用单股真实快照成功；此前 Handoff 未能直接验证桌面版 UI。附件第 1 章称桌面版已验证，但未附测试记录，本报告仍标为**待独立复核**。早先休市样本 `ts` 约 57 小时前，已正确标为非近期。**2026-12-21 09:50 盘中补验**：同一只股票 12 秒间隔三次，行情时间连续推进、样本年龄约 1.3–1.4 秒；原始 Web 接口与 MCP 适配字段一致，涨跌幅公式在显示精度内吻合；09:55 实际 MCP Tool 再读，年龄 2 秒。仅证明该单股链路，详见 `docs/MCP_P0_LOCAL_CONTRACT_20261221.md`。生产网站未因本阶段改动。

**P0b 本地进展**：`mcp_server/p0_preview.py` 已以 MOCK 输入实现交易时钟/日历未知、全推与兜底新鲜度、市场广度、L1 主动资金估算、板块聚合、有限 deque 历史和最多 8 只规范代码的批量字段白名单。11 项 MCP 测试通过。这些是**未开放的本地合同**，不代表真实市场、ETF 或供应商授权已经验收；能力目录仍列为 `not_enabled`。

## 2. 金融数据能力总表

状态说明：**开放**＝MCP 已实现；**可适配**＝网站已有功能但未获安全接口/许可验证；**待建设**＝仅模块或数据源可能具备；**不支持/未知**＝当前证据不足。任何「网站已有」都不等于 MCP 已开放。

| 能力 | 现有代码/数据源 | 当前状态与覆盖 | 时效/副作用/门槛 |
| --- | --- | --- | --- |
| A 股单股快照 | `app/data/fullpush/snapshot.py`、`/api/realtime/raw` | **开放**：规范代码单只查询；名称、价、昨收、涨跌%、OHLC、原始量额、上游 `ts` | Web 内存可能保留旧值；全推/新浪兜底的逐笔来源未暴露；幕数据 AI 传输授权待确认 |
| 多股批量快照 | 同一 `/api/realtime/raw?codes=` 已接受逗号列表 | **可适配**，MCP 当前故意限制为一只 | 要定义最大数量、请求率、返回字段、授权范围；生产端当前无数量上限 |
| 市场/广度/情绪 | `/api/realtime/board`、`/api/market/radar`、`/api/market/fund-pulse`、`/api/sentiment` | **可适配**：网站有盘中与日线两层 | board 混入个人 watch 且调用新浪指数/因子缓存；radar GET 会启后台全市场新浪扫描；fund-pulse 读取 Tushare 盘后主力；sentiment 可冷计算并写缓存 |
| 指数报价与 D/W/M K 线 | `app/strategy/index_board.py`、`/api/index-kline` | **可适配**：7 个内置指数；历史日线重采样周/月 | 指数实时源为新浪；历史源为 Tushare，缓存未命中可回源；当日追加 K 线的 `vol=0`，未收盘标记未显式返回 |
| 行业与概念 | `/api/industry`、`/api/concept`、`/api/sector/strength`、`/api/sector/radar`、`/api/sector/breadth` | **可适配**：申万二级行业、同花顺概念、日线资金/强度/广度 | 构建函数可读/写缓存并回源；`sector/radar` 会掺入自选行业；概念详情可联网/LLM；需逐项分离 |
| 盘中板块资金和轮动 | Web `_SECTOR_HISTORY` / board `sectors`、`traj`、`sectors_out` | **可适配**：内存 deque 64 帧约 32 分钟；board 仅对部分板块输出最近 16 帧趋势 | `sector_net` 为幕数据内外盘主动净买**估算**，不是交易所/东财「主力资金」；完整时间戳/全窗口未由安全 API 暴露 |
| 盘中广度历史 | `_BREADTH_HISTORY` | **待建设 MCP 接口**：64 帧约 32 分钟 | 仅 Web 内存；未暴露时间序列 API，重启丢失 |
| 个股价格/主动资金滚动历史 | `_HISTORY` 16 帧约 6–8 分钟、`_NET_HISTORY` 20 帧约 10 分钟 | **待建设 MCP 接口** | 数据只在 Web 内存，当前 API 没有参数化读窗口；不能声称 15/30/60 分钟全覆盖 |
| 选定股票 1 分钟采样库 | `app/data/minute_store.py` SQLite WAL | **暂不开放**：持仓、熟票池、自选约 ≤50 只，存储清理阈值 30 天；`load_bars` 默认读近 6 天 | 含个人关注对象；`load_bars` 会 `_ensure()` 建表/写 WAL；非全市场分钟 K，不能当完整 1 分钟 OHLC |
| 新浪分钟线 | `app/strategy/tplus_trainer.py`、`/api/tcoach/minute` | **不作为安全 P0**：约近 5 日、单股外部请求 | 会实时访问新浪且含训练/持仓链路；频控、覆盖和许可需验证 |
| 单股日线/技术/复权 | `app/data/kline_loader.py`、`app/strategy/stock_profile.py`、`app/strategy/screener.py` | **可适配 P1**：日线、MA、MACD/RSI 等部分因子；周/月重采样 | `load_kline` 支持 `qfq`/`none`，未实现 `hfq`；复权因子缺失会回退原价，需显式质量告警；冷缓存会 Tushare 回源 |
| 选股/因子表 | `app/strategy/screener.py`、`POST /api/screen`、`/api/sector/strength` | **可适配 P1**，目前不能称只读 MCP | `/api/screen` 调 `log_screen()` 写历史；因子表缺失会昂贵冷建；仅允许经审查的已存在表或新只读接口 |
| 筹码/成本/股东 | `/api/chips`、`/api/stock/chipcost`、`get_cyq_perf*`、`get_holder_number*` | **可适配 P1/P2** | 部分是 Tushare `cyq_perf`，部分为自有模型估算；需区分原始数据、估算与具体权限 |
| 龙虎榜/融资融券/财报/估值 | `/api/lhb/*`、`/api/stock/margin`、`/api/stock/financials`、`/api/stock/profile` | **可适配 P2** | Tushare/其他源，可能冷回源、写缓存；财报应标报告期与公告日 |
| ETF 实时/历史/份额 | 当前 `CompositeProvider` 未见专用 ETF 方法；`stock_df()` 明确剔除 ETF | **未知/待建设** | 不能因为原始全推可能含 ETF 就声称已覆盖；ETF 份额/申赎权限未核实，不购买新增权限 |
| 新闻/宏观/AI 解读 | `/api/market/news`、`/api/macro/panel`、多处 `*/ai` | **可适配 P2 或关闭** | 新闻可能有版权/调用成本；AI 路由会触发 LLM；MCP 不默认调用 |
| 用户自选/持仓/日记/计划 | `/api/watch/*`、`/api/portfolio/*`、`/api/diary/*`、`/api/plan/*` | **禁止开放** | 个人敏感信息，部分 GET 可间接读取并外传；无本阶段授权 |

已购买但尚未充分开放的 Tushare `stk_factor`、`moneyflow_dc`、`forecast/express` 等以 `CLAUDE.md` 及 provider 实现为线索；每项实际权限仍须以账号当前授权和供应商条款确认。Tushare 历史分钟数据为**单独权限**，本阶段不购买、不假定可用。内部盘中分钟采样与供应商正式分钟 K 线不可混同。

## 3. 现有 API → 候选 MCP Tool 映射及调用链风险

| 候选 Tool / 优先级 | 候选现有接口 | 结论 | 关键风险与下一步 |
| --- | --- | --- | --- |
| `get_data_capabilities` / P0 | 本地静态目录 | **本阶段可开放** | 不访问生产；只列已实现工具及真实限制 |
| `get_data_status`、`get_market_status` / P0 | board 状态、`market_session()`、交易日历缓存 | **待接口** | board 夹个人数据且会触发新浪/因子逻辑；`market_session()` 仅看工作日与时钟，节假日会误判；需要独立、只读、带绝对时间戳的状态端点或经核实的本地日历 |
| `get_stock_quote` / P0 | `/api/realtime/raw` | **已开放为 `get_real_stock_snapshot`** | 单股规范代码；上游 `ts` 判陈旧；原始股名保留，XD/XR/DR 不用于身份匹配 |
| `get_stock_quotes_batch` / P0 | `/api/realtime/raw?codes=` | **待授权与限流** | 现网端点无上限、返回全部原始字段；本地需 ≤5/10 只、字段白名单、单次请求、限流与许可核实 |
| `get_market_overview`、`get_market_breadth` / P0 | `/api/realtime/board`、`/api/market/radar`、`/api/market/fund-pulse` | **不直接代理** | board 含 watch 且每 ~1.5 秒可重算 5400 只；radar 缓存失效会发起新浪全市场扫描；fund-pulse 可能 Tushare 回源。建议单独生产轻量内存只读聚合端点，需批准 |
| `get_index_quote` / P0 | board `indices`、`/api/index-kline` | **待适配** | 两者均可能访问新浪；K 线另需 Tushare。需缓存隔离/时效与单位验证 |
| `get_sector_money_flow`、`get_intraday_history` / P0 | board `sectors/traj`、Web 内存 deque | **待接口** | board 含个人数据与额外调用；历史 deque 的绝对时间戳没有专用 API；需只读窄接口并限制板块数/窗口 |
| `get_etf_quote` / P0 | raw 快照可能覆盖但未证实 | **待验证** | 当前 provider/页面未证明 ETF 实际覆盖；不可把缺失数据合成 |
| `get_kline`、`get_technical_indicators` / P1 | `/api/index-kline`、`/api/stock/profile`、`kline_loader`、因子表 | **待适配** | 日/W/M 与分钟混合风险；缓存未命中、复权缺失、未收盘 K 线、指标口径 |
| `screen_stocks` / P1 | `POST /api/screen` | **禁止直接开放** | 写筛选历史并可能冷建因子表；需只读已建表路径或获批新 API |
| `get_stock_money_flow`、`get_chip_distribution` / P1 | `/api/stock/fund`、`/api/chips`、`/api/stock/chipcost` | **待适配** | 盘中估算与盘后主力口径不同；筹码数据/模型估算必须分开 |
| `get_dragon_tiger_list`、`get_margin_trading`、`get_stock_fundamentals` / P2 | `/api/lhb/*`、`/api/stock/margin`、`/api/stock/financials` | **待适配** | 冷缓存/供应商权限、历史日期及报告期；限制输出行数 |
| `get_market_research_snapshot` / P2 | 组合上述已批准工具 | **待建设** | 只能组合已开放且同日同口径的数据，禁止静默补齐缺失 |

以上审计依据为代码路径分析，尚未对每个候选端点执行生产请求。GET 语义不保证无副作用：`app/data/cache.py::cached_daily` 在未命中时会访问供应商并写 parquet；`app/data/tushare_provider.py::TushareProvider.__init__` 初始化 API；`/api/market/radar` 会后台扫描；`/api/screen` 会写历史。生产 API 修改前先提交最小差异、负载评估、回滚方案，另请用户批准。

## 4. P0–P3 顺序、修改范围与生产接口需求

| 阶段 | 可交付范围 | 预计本地修改 | 是否需要生产修改 |
| --- | --- | --- | --- |
| P0a（本阶段） | 完整能力审计、静态能力清单与 `get_data_capabilities`；保留现有单股工具；无新增金融数据暴露 | `docs/MCP_DATA_EXPANSION_TASK.md`、本审计、`mcp_server/capabilities.json`、`catalog.py`、`real_server.py`、测试、README、Handoff | **否** |
| P0b | 数据源健康、交易状态、市场/广度、指数、板块资金/滚动历史、受限批量个股；先完成授权与盘中验收 | MCP 的白名单适配、元信息、缓存/限流/批量、协议测试 | **大概率需要**独立轻量内存只读状态/聚合/历史 API；现有 raw 批量可复用但需客户端限量与授权；不改现有页面逻辑 |
| P0c | ETF 覆盖验证、若现有流含 ETF 则单只/小批量读取；盘中连续验证 | ETF 类型识别、字段/单位校验、测试 | 视生产快照覆盖与授权结果；若不覆盖则先报告，不新建行情连接 |
| P1 | 日/W/M K 线与参数化指标、复权一致性、已建因子表只读筛选 | 本地指标服务、数据访问层、测试；必要时新只读端点 | 可能需要只读 K 线/因子查询 API；禁止复用会写历史的 `/api/screen` |
| P2 | 筹码、资金、财报、龙虎榜、两融及研究快照 | 分来源适配、口径/许可元信息、回归测试 | 取决于冷缓存、许可、个人数据隔离审计 |
| P3 | 并发与返回上限、重连、观测、桌面/CLI 稳定性；主动监控仅评估 | MCP 本地可靠性与测试 | 按需；常驻盯盘另行授权 |

**拟新增的生产 API（尚未获准）**：`GET /api/mcp/status`（全推健康、绝对更新时间、交易状态，不含用户信息）、`GET /api/mcp/market`（只用已有内存快照的有限市场聚合）、`GET /api/mcp/sector-history`（现有 deque 的限量时间点/板块）、`GET /api/mcp/breadth-history`、必要时 `GET /api/mcp/stock-history`；这些是候选名称，需设计审查与授权后才修改网站。各端点必须继承现有鉴权、固定字段、请求限额、无回源、无线程启动、无缓存写入、无 LLM，并核对单进程 Web 负载。生产现有版本不因 Git 对齐而重部署。

### P0b 生产改动审批前的具体边界

| 最小端点 | 必要性与建议输出 | 预计影响、替代方案与风险 |
| --- | --- | --- |
| `GET /api/mcp/status` | 当前安全接口不提供绝对源更新时间、交易日历或来源健康；仅返回 Web 内存的 feed running/source/last update epoch/股票数，交易日历状态若无可靠已缓存日历则 `unknown` | O(1) 内存读；不调用 `ensure_started()` 或 provider。替代为 board `status`，但 board 会触发指数报价、个人 watch 与全市场计算；风险是单进程 Web 路由新增后需发布/重启，必须非交易时段和可回滚 |
| `GET /api/mcp/market` | 返回有限个市场宽度与资金估算聚合，带样本数/时点；不含自选、持仓或逐股全市场结果 | 可复用现有内存 `stock_df()` 的纯读取，但构造 DataFrame 有 CPU/内存成本；需要短 TTL 与单请求并发限制。替代为本地解析 board，再过滤个人字段，仍会给生产带来不受控计算和外部访问，暂不采用 |
| `GET /api/mcp/sector-history`、`breadth-history` | 将现有 64 帧 deque 的绝对时间点与最多 5 个板块的聚合值限定返回，最大约 32 分钟；不足窗口返回实际覆盖 | 小规模内存复制，禁止重建历史、调用 `sector_board()` 或 provider。替代为 board 的 16 帧趋势，但缺绝对时间戳且只覆盖部分榜单；风险是模型把估算资金误当官方主力流，须显式口径 |
| `GET /api/mcp/stock-history`（后置） | 仅在需要时暴露现有 `_HISTORY`、`_NET_HISTORY` 的单股限量序列，分别约 6–8/10 分钟 | O(20) 内存读取；不补造 15/30/60 分钟；如果要求完整日内历史，需要另审保存范围、个人名单来源及资源，不默认扩大 |

以上端点均只是**待审批合同**。实际实现前需提交准确响应字段、负载上限、鉴权测试、对现有 Web 的差异和回滚清单；用户未批准时不修改或部署生产网站。P0b 也可先用本地 MOCK 响应实现 MCP 协议与聚合测试，但 MOCK 与 REAL 工具名称和输出必须明确隔离，不能把模拟结果作为正式行情。

## 5. 统一元信息与数据质量

每个工具按需返回：`data_kind`（REAL/MOCK）、`source` 及上游接口、`symbol`/交易所、原始名称与可核实的标准名称、`quote_time_utc`、`trade_date`、`observed_at_utc`、`market_session`、`freshness`、`snapshot_age_seconds`、`is_cached`、`is_estimate`、`units`、`adjustment`、`bar_closed`、`record_count`、`coverage`、`missing_fields`、`warnings`。无证据的值返回 `null`/`unknown`，不能用当前查询时间代替行情时间。盘中快照应以真实 `ts` 与源健康为准；日线以交易日和收盘确认状态为准；财报以报告期/公告日为准，不用统一五分钟阈值。

证券身份以规范代码+交易所为主；保留 `XD/XR/DR` 原始名称，仅在有可信证券基础表时提供标准名称。实时价为不复权口径；`kline_loader` 当前只支持 `qfq` 与 `none`，并可能在复权因子缺失时退回原价。未来指标必须声明统一的价格口径和参数，盘中未收盘 K 线另标记，不把除权跳空直接当技术破位。幕数据主动净买、Tushare/东财主力净流入与模型估算筹码不得混为一项。

## 6. 测试、验收及待确认事项

- 本阶段 P0a：目录内容与实际工具保持一致；SDK STDIO 发现与调用 `get_data_capabilities`，不建立 SSH；参数、空值、异常、返回大小、MOCK/REAL 隔离测试。旧网站基线 1136 passed / 4 failed，不能调整预期掩盖。
- P0b/P0c：每个候选端点用虚构响应先测，再在获准范围内与原网站同一时刻交叉核对代码、价、涨跌%、时间戳和单位；测试超时、SSH 断线/恢复、休市陈旧、无数据与数量上限。交易时段连续采样验证更新、延迟和 Web 负载；休市测试不能算作盘中验证。
- 客户端：分别保留 Codex CLI 新会话、桌面版 Codex 新会话、重启、Mac 睡眠唤醒测试记录。桌面版是否成功不能仅凭 SDK 或附件陈述认定。
- 授权闸门：确认幕数据合同是否允许将逐只行情或聚合数据发送给第三方 AI；确认 Tushare 当前账号的具体接口/分钟权限及自建 MCP 的 AI 传输许可；确认新浪/Akshare/新闻源的使用和转传限制。Tushare [数据服务协议](https://tushare.pro/document/1?doc_id=405) 明示个人、非商业、个人查看许可；[官方 MCP 文档](https://tushare.pro/document/1?doc_id=553) 说明其自身提供 AI 连接器，但未证明本项目自建 MCP 对任何第三方模型的传输均被许可。未知时保持对应新增工具关闭，不输出原始付费整表。
- GitHub：上轮提出的从已核实远端 `main` 派生独立 `codex/` 增量备份分支方案仍待用户确认。本阶段不创建备份分支、不 Push；Handoff 明示待备份。只将审阅过的代码和技术文档纳入后续备份，不上传实际金融数据或附件中的敏感内容。
