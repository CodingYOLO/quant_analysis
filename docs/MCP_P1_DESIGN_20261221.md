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

## 2026-12-21 本地实现进展

`app/strategy/mcp_p1_local.py` 已实现只接受注入日线的个股/ETF D/W/M K 线及最新 MA5/10/20/60、MACD(12,26,9)、BOLL(20,2)、KDJ(9,3,3)，批量最多 5 只、每只最多 120 根输出。MA/MACD/KDJ 直接调用 `app.factors.core`，周/月直接调用 `stock_profile._resample_ohlc`；BOLL 为新增纯计算，使用总体标准差 `ddof=0`。因子未预热时返回空值，不冒充可用指标。ETF 仅以注入的 MOCK 日线验证计算，不把股票缓存当 ETF 真实数据源。

个股缓存读取器只读 `data_cache/tushare_stock_daily/<code>_<start>_<end>.parquet` 和匹配的 `tushare_stock_adj` 精确路径；未命中返回缺失，不构建 `CompositeProvider`，不创建目录，不触发 `cached_daily` 的付费回源。前复权前必须逐日核对因子完整且为正，缺失就报错，不沿用 `apply_qfq` 原有的静默原价回退。周/月最后一根在无交易日历证明时标为未确认完整。测试均为合成数据，**未注册 REAL Tool，未读取真实付费 K 线**。

只读 `covering_cache_bars()` 可选取**单个**覆盖请求起止日期的既有股票缓存并裁剪；不拼接多份缓存或回源。文件名范围不是实际行情覆盖证明，实际最后日期须从数据读取。缓存结果标 `REAL_LOCAL_CACHE`，注入合成数据标 `MOCK`，缺失标 `UNKNOWN`，混合批量标 `MIXED_LOCAL`。真实缓存即使在本机可读，转传许可未确认前也不得送入模型。
