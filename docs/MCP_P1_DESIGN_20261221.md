# MCP P1 复用审计与本地设计（2026-12-21）

| 能力 | 可复用代码/缓存 | 真实开放前的缺口 |
| --- | --- | --- |
| 个股 D/W/M K 线 | `app/data/kline_loader.py` 日线与前复权，`app/strategy/stock_profile.py` 月线重采样 | `load_kline` 会经 provider 冷回源；`qfq` 因子缺失会静默回原价；仅支持 `qfq/none`，无 `hfq`。需缓存命中只读视图、明确因子覆盖、周/月聚合与未收盘 K 标记 |
| ETF D/W/M K 线 | 当前 `CompositeProvider` 未见专门 ETF 历史接口；股票 `stock_df()` 明确剔除 ETF | ETF 代码识别、供应商接口权限、复权/分红口径及真实覆盖均待证实；不能把股票日线接口直接套用 |
| 分钟 K 线 | `app/data/minute_store.py` 只采样个人关注的约 ≤50 股；新浪分钟接口存在 | 采样库不是全市场正式 1 分钟 OHLC，读方法可能写 SQLite WAL；Tushare 历史分钟是单独权限且未购买；不能声称完整历史覆盖。P1 先限日/周/月，分钟留待许可与数据质量核实 |
| MA/MACD/BOLL/KDJ | `app/strategy/screener.py` 因子表和 `app/factors` 的现成计算；`stk_factor` 可能可用 | 指标参数、预热天数、价格复权、缺点、最后一根是否收盘须统一；批量实时重算可能昂贵。优先本机对经授权缓存纯函数计算，不调用 `screen()` 的冷建路径 |
| 个股资金 | `app/strategy/realtime_fund.py` L1 主动净买估算；`/api/stock/fund` 盘后主力/龙虎榜等 | 两种口径不能混称；现有 GET 会建 provider 和读多源，MCP 需窄只读缓存命中路径及交易日/金额单位 |
| 筹码/成本 | `app/strategy/chip_board.py`、`chip_cost.py`、Tushare `cyq_perf` | 区分供应商原始筹码、模型估算成本区及数据截止日；现有端点可冷回源/写缓存，不能直接转发 |
| 批量条件选股 | `app/strategy/screener.py` `_FACTOR_TABLE_VERSION=v45`、现有因子表 | `/api/screen` 会 `log_screen()` 写历史且可能冷建；需只读已存在因子表查询，条件白名单、数量上限、表版本和无结果披露；任何因子口径变化先核对版本 |
| 多周期趋势比较 | `stock_profile.py` 已有多周期结构描述 | 建议对同一调整口径、同一数据截止日的 D/W/M K 纯函数汇总；缺周期或样本不足明示，不用 LLM 补值 |

P1 建议顺序：先把缓存命中、复权和时间质量合同做成纯函数与 MOCK 测试；再接只读缓存视图；逐类完成供应商 AI 转传授权后才注册 REAL Tool。任何新付费分钟权限、冷回源、LLM 调用都不在默认查询路径。现阶段未进行新的真实付费接口调用。
