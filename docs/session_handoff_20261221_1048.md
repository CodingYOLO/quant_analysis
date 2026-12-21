# astock-agent 会话交接 · 2026-12-21 10:48（北京时间）

## 授权与本轮目标

用户认可 `codex/backup` 长期增量备份，要求盘中推进 P1 本地多周期 K 线/指标、补 P0 安全验收、起草供应商授权询问、维护能力目录与 Handoff 并继续独立增量备份。盘中不修改、部署或重启生产网站，不开启未获许可 REAL Tools。

## 本地 P1 进展

- 新增 `app/strategy/mcp_p1_local.py`，只接受注入的日线或精确/单个覆盖区间的既有个股 parquet 缓存；缓存缺失返回不可用，绝不构建 provider、创建缓存目录或付费回源。真实本地缓存标 REAL_LOCAL_CACHE，合成数据标 MOCK，缺失/混合批量另行标记；ETF 只用注入的 MOCK 日线验证计算，不把股票日线缓存当真实 ETF 数据源。
- 支持个股/ETF D/W/M K 线，最多 120 根；MA5/10/20/60、MACD(12,26,9)、KDJ(9,3,3) 复用 `app.factors.core`，周/月 K 复用 `stock_profile._resample_ohlc`；BOLL 新增纯计算，参数 20/2，`ddof=0`。不足预热样本返回空值。批量指标最多 5 个规范且不重复代码；真实数据缺失保留缺失。前复权因子必须逐日完整且为正，缺失即报错，不静默改原价。周/月末根完整性无交易日历证据时标未确认。
- `tests/test_mcp_p1_local.py` 使用合成数据验收 D/W/M、指标复用、复权缺失、ETF 不复权、缓存只读与批量边界。未读取真实付费 K 线、未开发分钟 K、未注册 REAL Tool。

## P0 安全与数据授权

- 新增客户端故障测试：HTTP 503、超过 64 KiB、无效 JSON 均拒绝，不回退模拟或其他来源。Web 市场计算异常后缓存未污染，可在下次请求重试；8 个并发 MOCK 请求只复制一次快照。
- 完整本地市场路由用 5400 条 MOCK 行跑 10 次：均值约 18.4 毫秒、最大约 21.8 毫秒、响应约 1475 字节（无概念缓存）。不等于真实单进程生产负载，概念缓存、空/陈旧、ETF 真实覆盖与供应商许可仍待验收。生产接口仍只是本地候选。
- 新建 `docs/MCP_VENDOR_AUTHORIZATION_REQUESTS_20261221.md`，为幕数据、Tushare、其他源起草按类别、字段、批量、第三方 AI 传输、留存和费用的具体询问；**未联系或发送**。能力目录、AGENTS、README/P1 设计和 P0 部署计划同步更新，P1 与新增 P0 工具继续列 `not_enabled`。

## 测试与版本状态

- `.venv-mcp/bin/python -m pytest -q mcp_server/tests`：**15 passed**。
- `.venv/bin/python -m pytest -q tests/test_mcp_readonly.py tests/test_mcp_p1_local.py tests/test_trade_calendar.py tests/test_fullpush_parser.py tests/test_realtime_fund.py`：**55 passed**，既有 FastAPI `on_event` 两条弃用警告。`git diff --check`、模块编译及能力目录 JSON 解析通过。旧网站 4 项基线失败未改预期、未重跑。
- 主工作区仍是 `main`，本地领先远端 135 个历史提交；本轮未改生产、未重启、未执行高负载或真实付费数据查询。本轮成果已在独立 `codex/backup` 增量备份；`git ls-remote` 核对远端分支已推进，远端 `main` 仍为 `4174f3bb9d6cbf90697f3c61adb39dfde7f7f3bf`。只备份审查过的本轮文件/补丁，不触碰本地主工作区 `main` 或其 135 个历史提交。最新备份 SHA 以远端引用为准。

## 未满足的发布条件

真实 ETF 日线来源、供应商第三方 AI 转传书面许可、复权与 BOLL 对照、分钟权限、P0 在生产单进程的负载/健康及实际数据覆盖尚未完成。继续本地和授权范围内的低风险只读验收；P0 生产部署须非交易时段单独获得用户批准，P1 真实工具应逐项批准后开放。
