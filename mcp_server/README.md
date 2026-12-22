# astock-agent 本地 MCP

## 直接问投研问题

网站负责取数和已有计算，MCP 负责校验并提供必要字段，当前 Codex 或 ChatGPT 对话模型综合回答。没有新增后台模型请求。数据验收核对股票身份、日期、单位、覆盖率、缺失及同源复算。回答验收要求能解释结论依赖的比较、相反证据及失效条件。只贴数字无法通过。MCP 可以给模型提供数据和分析指引，无法替用户端证明每个新回答都合格。

用户无需记工具名。Codex 新进程的既有单股查询可以回答“贵州茅台今天高开还是低开？现在比开盘和日内高点分别差多少？”核对代码与名称。只用一次网站快照，给出相对昨收的开盘缺口和振幅、相对开盘的涨跌、相对最高价的回撤及区间位置。同价时区间位置无定义。要求同一连续交易时段、五分钟内有效报价、当日成交、开高低昨收与涨跌幅一致。时刻接近不能证明逐股来源或实际开市，休市不把旧快照当作当前走势。

普通 ChatGPT 运行中的版本仍限收盘回执和规则。两个入口的候选工具共享数据校验与提问指引，按接收方分别决定可见内容。以下为获准后应能回答的问题。回答时先说明判断和证据，保留反例、时点、样本及不能推断的结论。

| 实际提问 | 自动获取和核对的内容 |
|---|---|
| 今天大多数股票走强了吗？哪些行业涨幅靠前但上涨家数不多？ | 样本广度与等权排名分别取分母，核对交易日、时段和覆盖率，不把板块上涨比例当成涨幅 |
| 领涨板块有主动资金支持吗？尾盘改善还是流入？ | 按同名板块核对资金榜和涨幅榜，缺榜不按零处理，两个时点只比较同一批成分，不认定持续流入 |
| 昨天 RPS120 达到 70 且站上 MA20 的股票，今天哪些跌破了？ | 两条件求交，按 RPS120 先看最多五只，再按代码关联上一收盘 MA20 和今日观察。缺失或过期单列，不以全市场前五替代某板块的前五 |
| 比较我点名的股票和 ETF，谁更强？日线指标支持吗？ | 批量读取同一时段报价，先比较涨跌幅。按需读获准的单个股票已完成日线。缺 ETF 历史不替代，单期 MACD 不能证明刚发生交叉 |

部署边界、各端私有开关和恢复方式见 [Mac 运维手册](../docs/MCP_REAL_MAC_SERVICE.md)。每种结果需要分别在新 Codex 和新普通 ChatGPT 对话与网站对照。离线输入一致不代表获得数据许可或通过真实问答。

## 2026-12-22 研究功能候选

用户已确认普通 ChatGPT 能调用归档核验和规则说明。当前没有向该插件新增数字、报价、排名、技术指标或候选。继续走原网站、常驻服务和本人逐次确认，不新增本地展示。以[增量发布清单](../docs/MCP_BATCH2_PLAN_20261221.md)和[按输出核准的范围](../docs/MCP_DATA_AUTHORIZATION_MATRIX_20261221.md)为准。

- get_market_overview 在获准统计范围内计算上涨、下跌、平盘、上涨占比、净上涨家数。可用 last_close 明确选最近已收盘日，查实时失败不得自动补上历史数字。
- get_sector_rankings 在同一价格样本上按等权涨跌幅取强或弱五组。weakest 单独受控。资金估算采用独立样本。盘后两点仅支持行业，无法从单帧确认连续流入。get_batch_quotes 继续限连续交易、最多八只，ETF 需单独允许。
- screen_cached_stocks 默认只取命中统计。candidates 额外取按 RPS120 降序、同分代码升序的前五及共同条件。changes 需同时选择候选，给出盘中对前一收盘日 MA20 的相对状态，缺失时保留收盘候选。
- get_stock_technical 只查一只股票，indicators 和 bars 分开选择。日线不复权，分别提供网站指标和十根日 K 的开高低收。周月、ETF 历史及分钟线尚未接入。

以上为待审批代码的调用约定。未经授权不能通过编辑开关试取数据。技术验收使用 tests/test_mcp_research_delivery.py 与 mcp_server/tests/test_financial_tools.py，普通 ChatGPT 验收需另做真实问答。

## 统一真实 Tunnel

普通 ChatGPT 已连接 AStock Real，所有真实工具共用 `astock-real`。Codex 本机 `astock_real` 不变。禁止按工具增建隧道。

**日常使用**　采用[用户级常驻服务](../docs/MCP_REAL_MAC_SERVICE.md)。Mac 登录后由系统启动，可能需要在钥匙串弹窗中仅允许本次访问。正常在线时直接在普通 ChatGPT 网页新对话问“请核验网站最近已完成的收盘归档，给出交易日、快照、归档和核验时间”。仅在刚发出请求时确认本机身份。标明历史回放与核验时间。也可问“网站 v45 的 RPS120 和站上 MA20 怎么组合”。规则解释不读取命中结果。

[查看状态](tunnel/real_status.command) · [启动](tunnel/real_start.command) · [停止](tunnel/real_stop.command) · [重启](tunnel/real_restart.command) · [禁用自启](tunnel/real_disable.command) · [启用自启](tunnel/real_enable.command)

**前台回退**　先停止常驻服务。原 [start_real.command](tunnel/start_real.command) 仅作限时手动核验，仍在启动时只读核验归档，[停止前台](tunnel/stop_breadth.command) 或等 10 分钟。MOCK 继续独立限时运行。常驻运行时不并行启动前台、MOCK 或探测程序。

- 私有目录 `~/.config/astock-mcp-tunnel/` 内的 [real.json 模板](tunnel/real.example.json)只配置统一通道，[breadth.json 模板](tunnel/breadth.example.json)仅控制首项广度与归档。私有文件及其备份不入 Git。核验通过后保留关闭状态。不得把 ID 填入工具策略文件。
- [完整步骤、授权与回滚](../docs/CHATGPT_DESKTOP_MCP_20261221.md)。仅在有联网测试授权时使用 `.venv-mcp/bin/python -I -B mcp_server/tunnel/real_channel.py probe`，它会访问钥匙串、核对新旧通道元数据，并对真实通道做一次限时零工具测试。日常离线检查使用下文的 check 命令。

## MOCK Tunnel

普通 ChatGPT 已在一次全新会话中自动调用 MOCK。详见[现场记录](../docs/CHATGPT_DESKTOP_MCP_20261221.md)。本机使用独立前台进程，平时关闭。只在明确要求模拟测试时运行。

1. Mac 本机依赖为 `.venv-mcp`、已核验的 `~/.local/bin/tunnel-client` 0.0.23、登录钥匙串中的 `astock-mcp-tunnel` 项（账户为本机用户）和现有私有插件。钥匙串只给本次访问授权。无常驻代理或开机启动设置。
2. 双击 [start_mock.command](tunnel/start_mock.command)，允许本次钥匙串访问，保留终端窗口。只启动内置模拟工具，健康检查限本机随机端口。重复启动会拒绝。10 分钟到期、出现计费或鉴权错误提示时自动停止。用户端若出现费用提示应立即停止。
3. 在 ChatGPT 选择 AStock Mock，问“请用模拟数据比较 MOCK-A、MOCK-B 的涨跌并说明模拟市场涨跌家数”。再在空白新对话不选插件查询模拟标的，与本机匿名计数和 `data_access.py` 核对。客户端就绪、工具发现和实际答复须分开验收。
4. 提前结束可双击 [stop_mock.command](tunnel/stop_mock.command) 或在启动窗口按 Ctrl+C。停止脚本只通知本脚本持锁实例，不按进程名杀其他服务。退出后清理临时配置和计数，不删除插件或钥匙串。
5. 配置在 `~/.config/astock-mcp-tunnel/mock.json`，本机恢复副本在 `~/Library/Application Support/astock-agent/TunnelBackup/mock.json`。丢失时核对所有者后从副本恢复，目录 0700、文件 0600。两份只含已有隧道 ID 和本机回环代理地址，不备份密钥。Git 仅含[空白模板](tunnel/mock.example.json)。两份均丢失时从原 Platform 工作区找回原隧道 ID。不得将私有配置放入项目。
6. 从项目根运行 `.venv-mcp/bin/python -I -B mcp_server/tunnel/control.py check` 离线生成并检查临时模板，不读密钥、不联网。线上计费须以账单为准。不要将本入口改指 `launch_real.py`。

## V1 第二批与每日自动更新

第二批[部署与验收清单](../docs/MCP_BATCH2_PLAN_20261221.md)包含四个网站文件。盘中广度与当日收盘归档分开授权。v45 每次核对目标交易日的因子和日线文件内容，命中缓存前也检查同路径覆盖。只做收盘条件交集计数，不输出名单。

普通 ChatGPT 的常驻入口为 [financial_tools.py](tunnel/financial_tools.py)。已切换本机副本，注册 latest_check 对应的收盘回执及 rules 对应的规则说明。新副本仅在私有目录中 `real-permitted.json` 的已核准数据范围与 `real-enabled.json` 的启用范围同时满足时注册对应工具，沿用原有逐次身份确认与共享限流。两个文件均为本机运维专用，不能自行写入许可。无有效交集时沿用原归档核验。工具发现时不创建授权文件、不读取网站。网站侧开关和 Codex 本机工具清单分别管理。

V1 只覆盖全站矩阵的首批问题。生产网站已注册五条鉴权 GET。status 和 market 可用，收盘分支 archive 与全市场计数 screen_count 已启用。Mac 新增金融数值范围为空。共享 `v1.ENABLED` 仅在获得许可和部署批准时按范围发布，市场、板块、批量和收盘筛选分别为 `market`、`research`、`quotes`、`screen`，概念和指定 ETF 还需 `concept`、`etf`。V1 不注册历史及动态回踩接口。目录随本进程的注册清单生成，不证明远端可用。

`freshness.py` 管理时效证据。V1 按上海交易日历选最近已收盘分区，盘中保留前收盘因子时点，通过批量工具独立核对现价。只读校验同日日线和 v45，分区更换自动失效。新分区缺失、断流、休市或数据不足时说明原因。沪深北股票和指定基金按代码区分。板块资金是内外盘净差乘价格的估算，只描述当前样本。日常无需用户记日期或手动刷新。详见[验收与回滚](../docs/MCP_P0_DEPLOY_PLAN_20261221.md)。

**真实投研验收目标**见 [`docs/MCP_REAL_WORLD_ACCEPTANCE_TASK.md`](../docs/MCP_REAL_WORLD_ACCEPTANCE_TASK.md) 和 [能力—工具—接口—场景矩阵](../docs/MCP_DATA_CAPABILITY_AUDIT_20261221.md)。当前 `astock_real` 仍只有单股真实快照；全市场强弱、板块资金持续性、全市场筛选、ETF 多周期及完整复盘尚未通过新会话真实场景验收。本地 `research_preview.py` 与 `factor_screen_preview.py` 分别复用网站板块纯函数和已有 v45 因子缓存，`/api/mcp/research`、`/api/mcp/screen` 均已部署，前者关闭，后者只在网站限全市场计数，均未注册为真实数据工具。MOCK 单测通过不能代替真实授权、质量及生产负载验证。

候选研究/筛选模块依赖网站环境的 pandas 与 pyarrow；其测试在 `tests/test_research_preview.py`、`tests/test_factor_screen_preview.py`，用网站 `.venv` 运行。轻量 `.venv-mcp` 只运行 `mcp_server/tests` 的协议/客户端测试，不为本地候选模块安装网站依赖。

此目录与网站业务进程隔离。`launch.py` 仍是纯模拟服务：`MockDataAccess` 的结果均有 `data_kind: MOCK`、`SYNTHETIC` 时间和模拟来源；`MOCK-A`、`MOCK-B` 不是实际证券。模拟服务不读取 `.env`、付费数据或 `data_cache/`，不发网络请求，不监听端口。

`launch_real.py` 是单独的真实数据服务。`get_real_stock_snapshot` 通过已有 SSH 权限自动建立仅绑定 Mac 回环地址的临时转发，向现有生产 Web 的 `/api/realtime/raw` 发起单只股票 GET 请求；Web 进程仅读取内存快照，不触发新的 TuShare 查询。认证读取本地已有 `.env` 的 `WEB_USERNAME` / `WEB_PASSWORD`，不将凭据写入 MCP 配置或日志。工具只返回少量行情字段，拒绝股票代码列表、名称搜索和任意 URL；请求超时 5 秒、响应上限 64 KiB。进程结束时关闭其 SSH 转发，连接中断时尝试重建一次。没有新增服务器、域名、公网监听端口或数据购买。

`get_data_capabilities` 只读取随服务打包的 `capabilities.json`，列出已开放工具和 P0–P3 尚未开放的能力，不访问生产或金融数据，也不启动 SSH。完整审计和待批准的接口设计见 `docs/MCP_DATA_CAPABILITY_AUDIT_20261221.md`。能力目录只把真实实现标为已开放；新增工具时须同步更新目录和测试。

本项目的一般 A 股金融提问默认由客户端选择 `astock_real` 工具，并按需组合；无需在问题中指定 MCP 或工具名称。仅用户明确要求模拟测试时使用 `astock_mock`。当前真实工具只覆盖单股快照及能力目录；市场、ETF、资金流、指标、选股和历史数据未开放时须说明限制，不得用模拟值或网页数字静默补齐。用户明确要求外部来源时另行注明来源与口径。普通查询只读，不触发代码、配置或生产部署改动。

真实行情可能在休市或断流时陈旧；`observed_at_utc` 是读取时间，`quote.ts` 是上游行情时间戳，两者不可混同。适配器提供 `quote_time_utc`、`snapshot_age_seconds` 和 `recent_within_5m`；超过五分钟或时间戳未知时，不得描述为实时。即使五分钟内，也仍需结合交易时段判断。返回 `available: false` 时不能编造价格。当前仅实现单只股票快照，市场概览和历史分析须逐个审查候选接口后再扩展。

现有 `.venv-mcp` 已含 `mcp==2.4.0`。需要在新环境复现时，可按 `requirements.txt` / `requirements-dev.txt` 安装；不要装到网站的 `.venv`。

```bash
.venv-mcp/bin/python -m pytest -q mcp_server/tests
codex mcp add astock_mock -- /绝对路径/astock-agent/.venv-mcp/bin/python /绝对路径/astock-agent/mcp_server/launch.py
codex mcp get astock_mock
codex mcp add astock_real -- /绝对路径/astock-agent/.venv-mcp/bin/python /绝对路径/astock-agent/mcp_server/launch_real.py
codex mcp get astock_real
```

CLI 实测成功调用 MOCK、REAL 快照和静态能力目录工具。桌面端通常需在设置里重启 MCP 连接或新开会话后查看工具；当前会话无法直接操控桌面 app UI，因此桌面端实际调用仍待独立复核。真实快照依赖现有 SSH 免交互登录和本地 `.env` 中与网站匹配的 Web 凭据；任何一项失效都会返回错误，不会自动改用付费数据源。

后续增加真实数据工具时继续沿独立的数据访问层实现，逐个核对鉴权、缓存未命中、写入、LLM 费用、字段单位与供应商授权；不得直接导入会初始化 Tushare 或启动后台任务的网站模块。现有 `vol`、`amount` 暂标为上游原始单位，不据此推断成交量或成交额口径。

## P0 盘中进展（2026-12-21）

已用一只 A 股在交易时段低频验证现有真实单股链路：上游行情时间连续推进，约 1–2 秒延迟；与同源网站原始只读接口字段及涨跌幅计算一致。此结果不能外推到全市场或 ETF。详见 [`docs/MCP_P0_LOCAL_CONTRACT_20261221.md`](../docs/MCP_P0_LOCAL_CONTRACT_20261221.md)。

`p0_preview.py` 提供共用纯计算函数，网站已复用时钟和广度部分。本地 MOCK 测试覆盖市场状态/来源新鲜度、市场广度、L1 主动资金估算、板块资金、有限盘中历史和最多 8 只代码的快照白名单。测试命令仍为上方 `pytest`；`capabilities.json` 将这些能力继续列在 `not_enabled`。对外开放前仍需核准实际传输范围并完成盘中验收。普通 ChatGPT 桌面对话与 Codex 使用本地 STDIO 的区别见 [`docs/CHATGPT_DESKTOP_MCP_20261221.md`](../docs/CHATGPT_DESKTOP_MCP_20261221.md)。

2026-12-21 17:40，网站 `app/web/mcp_readonly.py` 仅启用内部鉴权 GET `/api/mcp/status` 与 `/api/mcp/market`。网站副本开关仅含 market。本地客户端 `P0RealAccess` 未开启新工具。盘后空快照时只报告不可用，交易日历缺失返回未知。板块、批量、历史和筛选未开放。部署文件、授权闸门、鉴权与回滚见 [`docs/MCP_P0_DEPLOY_PLAN_20261221.md`](../docs/MCP_P0_DEPLOY_PLAN_20261221.md)。

P1 个股/ETF 多周期 K 线及批量指标的本地 MOCK 计算层位于 `app/strategy/mcp_p1_local.py`，只复用精确或单个覆盖日期区间的现有个股日线缓存，或显式注入日线；不回源、不把股票缓存用于 ETF。此模块尚未通过网站 API 或 REAL MCP 对外开放，详见 [`docs/MCP_P1_DESIGN_20261221.md`](../docs/MCP_P1_DESIGN_20261221.md)。供应商询问草稿见 [`docs/MCP_VENDOR_AUTHORIZATION_REQUESTS_20261221.md`](../docs/MCP_VENDOR_AUTHORIZATION_REQUESTS_20261221.md)。

## 2026-12-21 下一阶段增量

Mac 和 Git 备份中的默认 `ENABLED` 仍为空。重建本地进程后，原 `get_data_capabilities` 的 `rule_reference` 可直接解释六个网站内置条件，无需生产更新。独立 `describe_screen_rules` 的 `rules` 开关只读项目定义。规则说明不表明行情或选股已经开放。合成测试经隔离服务注入，无需改用户配置。

| 候选 | 独立开关与边界 |
|---|---|
| get_market_overview | market，零参数。上涨比例为上涨数除以有效样本，覆盖率为有效样本除以快照 A 股，两者均为 0–1。分母为零则未知。查询、样本与最早及最新行情时间分开。缺失、混源及无成交处理见发布表。不要把进程快照当作全市场名单 |
| get_sector_rankings | research 控制行业，concept 控制概念，可单开。最少三只有效样本，按均涨幅排前五，另列上涨比例和映射覆盖。概念价格榜允许重叠。flow 还需至少一个板块范围，只用有效内外盘，资金样本可能不同。净额估算为各股（外盘手数−内盘手数）×现价÷一百万的和，单位亿元，未核实手数口径前不发布。无可信连续快照时不判断轮动 |
| screen_cached_stocks | screen_count、screen_candidates、screen 三选一，分别对应 count、candidates、detail。数量、代码与命中理由、真实因子值逐级披露。只查目标日 v45 和配套日线，按 RPS120 降序、代码升序，最多十条。缺排名或条件无效不入选 |
| screen_changes | 仅附加在候选或明细上。仅连续交易且全推时效成立时逐股比较昨收和现价相对上一收盘日 MA20 的位置，沿用 −1.5% 至 +3% 邻近带。无复权修正。昨收不一致、除权标记、陈旧、无成交、混源时未知。研究观察不构成交易指令 |
| get_batch_quotes | quotes，最多八只，etf 另控。只允许四个行情字段。RawBatchPreview 为未注册实验替代，限制为一次 1–3 只沪深股票，2 秒间隔，旧 raw 无法核实兜底来源，不声称实时 |
| 日周月比较 | compare_closed_trends 仅本地。已确认截止日截断，周月使用已验证的下一交易日判断周期结束，保守丢弃首个可能不全的周月桶。收盘价和 MA20 方向、距均线百分比、相对前二十根高低及均量、周期冲突。分钟未知，未验证输入期间每个交易日均无缺口 |

网站环境和 MCP 环境同时存在时执行发布表末尾的回归命令。test_market_pipeline 通过子进程复用网站解释器，test_private_http 只在内存验证 HTTP 协议，均不访问生产。

## ChatGPT 市场广度数字候选（尚未获准）

[个人广度配置及验证](../docs/CHATGPT_DESKTOP_MCP_20261221.md)采用统一真实通道、独立 STDIO 子进程和逐次 Mac 系统确认。旧 `launch_breadth.py` 已禁用。真实工具尚未开通，启动前需要按批准范围准备独立副本，默认 `ENABLED` 为空。

- [本机身份自测](tunnel/test_owner.command) 不联网。离线组件和开关检查可在项目根执行 `.venv-mcp/bin/python -I -B mcp_server/tunnel/breadth_control.py check`。本机依赖现有 Swift 编译器和系统 LocalAuthentication，不新增 Python 包。
- 仅批准后使用[启动](tunnel/start_breadth.command)及[停止](tunnel/stop_breadth.command)。每个查询由 Mac 本人批准，拒绝与超时均不发起 Web 请求。插件关联的远端账号不由此机制鉴别，限个人独占使用。
- [第二批网站候选](../docs/MCP_BATCH2_PLAN_20261221.md)可读当天已验证的收盘归档。盘中、收盘样本分开标注，收盘样本不声称实时或正式全市场统计。只读比对使用 `verify_breadth.compare_sample` 与 `compare_close`。真实广度和归档传输均未启用。
