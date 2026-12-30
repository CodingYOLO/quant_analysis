# AStock Real V2 网站能力覆盖与集中实施

## 12 月 30 日 · [网站个人盘中观察](REALTIME_DESK.md)

|能力|网站|原生 Codex|普通 ChatGPT|验收边界|
|---|---|---|---|---|
|市场、行业和题材变化与自选联动|个人页本地候选|未新增|未新增|获批摘要可日后独立接入，不传名单和持仓|
|价格效率、回踩、时间轴、图表和尾盘观察|个人页本地候选|未新增|未新增|区分当日暂态和前一交易日固定样本，页面状态不作数据接口|
|资金留存|离线计算，未接盘中|关闭|关闭|单位和完整性须独立验收|
|[末笔观察与同点复核](CHAN_RESEARCH.md)|五组历史日线本机验证|未新增|未新增|极值量和观察量分开，价格效率仅为表征。未实测分钟和通知|
|[缠论笔、线段、中枢、背驰、六类点](CHAN_RESEARCH.md)|离线真实日线回放|未新增|未新增|笔级两组样本合计覆盖六类，线段级只有中枢，没有六类点样本|
|回试转向、减速、结构确认与失效|本机已闭合分钟输入和事件队列|未新增|未新增|不接个人数据。未验证生产标准分钟、实际提醒到达、双端权限或收益|

## 12 月 30 日 · [V3.4 盘中资金](MCP_V34_QUALITY.md)

站内单位换算与时段连续性待实证。12 月 30 日上午过窗。独立获批的 12 月 31 日校验仅留计数，Mac 已登记。Codex 和普通 ChatGPT 均未开放该项，收盘资金口径沿用原实现。

## 12 月 29 日 · [盘中细分题材](MCP_THEME_FOCUS.md)

|网站与入口|本机结果|实盘状态|
|---|---|---|
|个人网站|看板模板、切换、空态、收盘因子对齐及隔离路由已测|16:53 已发布，三份映射可读，连续盘中报价和负载待验|
|Codex|独立许可、工具发现、投影及撤销通过合成测试|未启用，未做原生实答|
|ChatGPT|独立许可、注册、投影和隔离模块通过合成测试|未启用，未做普通对话实答|

[本批回执](REPORT_CENTER_THEMES_20261229.md)记录个人页和报告阅读器的验收。题材与明细路由在登录后均按预期拒绝。新增的报告展示功能不向两个入口传输报告正文。连续实盘和跨午休核验另记。

## 12 月 27 日 21:38 · [收盘增强切换结果](MCP_V34_QUALITY.md)

以下均为北京时间，核对 12 月 25 日完整收盘。只更新有新增证据的条目，下方 21:15 的在用版本属于切换前记录。

|入口|实际证据|验收边界|
|---|---|---|
|在线插件直调|21:30:38 指定池十股，21:30:46 基准三周期|资金分段、前日支撑带、成本分位、回踩判定及基准缺项通过|
|Codex 当前桌面|21:34 原生目录 `2026-12-27-close-quality`，可见 17 项与 enabled_tools 一致。21:34:31 指定池，21:34:36 基准|与插件同分区同结果。未启用盘中资金或宽基篮子|
|Codex 全新桌面对话|21:37:19 自动选 research_candidates，21:37:24 自动选 research_price_history|两次读取复核三股评分、并列和反证、五日分段及未触带。明确基准日周截至 25 日、月截至 11 月 30 日，周缺 MA250，月缺 MA60、120、250|
|普通 ChatGPT 新对话|首轮 21:32:53 至 21:33:40 访问记录有三次 study_stock_structure、六次 research_price_history 均通过|首轮未见 research_candidates，未通过指定池自动选用验收。插件直调成功单列|

## 12 月 27 日 21:15 · [生产增量与 17 项核对](MCP_V34_QUALITY.md)

以下均为 12 月 25 日收盘分区，另注明的休市项除外。原生服务在用会话仍为 2026-12-27-v33-close。新加载 2026-12-27-close-quality。插件没有原生目录工具，以实际字段为准。

|工具或能力|当前桌面原生实调|新版本独立验证及插件证据|
|---|---|---|
|get_data_capabilities|17 项，仍为旧目录|新原生 17 项。插件为 16 个共同工具另加 describe_screen_rules，无盘中与篮子权限|
|get_market_overview、get_sector_rankings、screen_cached_stocks、get_stock_technical|收盘广度、排名、缓存筛选及日线通过|旧参数及只读注解保留|
|get_closed_turnover、get_tail_distribution、screen_v45、study_stock_structure、research_sectors|收盘成交额、尾盘分布、指定池、个股研究、行业研究通过|本轮未对所有子选项逐一实调|
|compare_closed_industries|503，24 日看板和明细涨跌计数冲突，25 日一致|旧归档质量限制，不跨日补换|
|get_close_context、research_market_history|指数单项与 10:30 桶分别未通过客户端校验|新版原生指数、估值、概念联查广度及 14:30 含主线通过。新版插件隔离副本指数和成长通过，全曲线在日期时间检查被拒。未认定全部场景通过|
|research_candidates|三股六项有效，旧进程缺新字段|插件在线直调四股仍无增强。新原生与插件隔离副本分别按得分、资金排序，十股全部匹配、分段守恒、前收回踩一致|
|research_price_history|跟踪基准 36 根，旧进程无质量标记|插件在线旧版 36 根。新版原生及插件隔离各验证一个基准，周期截至日和长均线缺口正确|
|get_batch_quotes、get_real_stock_snapshot|周日批量被交易窗口拒绝，单股无可用行情|未验盘中报价与同刻基金比较，不用收盘价顶替|
|research_intraday、with_basket|均关闭，不计开放工具|生产拒绝 403。明日只读抽检不授予使用权限|

独立进程通过不等于常驻切换。两端正式新对话均待验。问题应要求用同一指定池拆分五日净额，对照前一日支撑带分辨未测试与缩量收回，再指出 ETF 周月长均线缺口。核对实际工具、授权、日期、来源、反证及无法确认项，不上传名单和实值。

## 12 月 27 日 20:39 · [收盘与盘中分开验收](MCP_V34_QUALITY.md)

|能力|现网与本地|Codex|普通 ChatGPT|
|---|---|---|---|
|收盘资金、关键档位、前收回踩|原版在线，增强候选已完成收盘隔离复算及本机恢复演练|17 项输入输出声明兼容，新字段待发布实答|17 项声明兼容，新字段待发布实答|
|ETF 历史质量|只对同一响应按周期检查日期、样本与指标缺口，无需额外篮子权限|原生实际读取一份基准并在本机核对标记，未切换|独立无篮子授权路径离线通过，未实答|
|盘中资金|20:37 既有接口拒绝 403，09:40 抽检未到时间。已确认两处公式单位假设不同|关闭|关闭|

## 12 月 27 日晚 · 原有条目的增量核验

[方法、结果和版本](MCP_V34_QUALITY.md)按下表覆盖旧条目中的新增部分。原生目录仍为 17 项，保持原批上线状态。

|能力|网站数据和隔离结果|Codex|普通 ChatGPT|尚缺证据|
|---|---|---|---|---|
|指定池连续资金与关键位|12 月 25 日 v45、moneyflow、日线、复权与成本。十股四窗独立复算一致，回踩以不含当日的一组价带为准|旧版实调对照，新字段本地回归|原版已有实答，新字段本地回归|新包上线后，两端分别在新对话核对资金拆分、触带与失效条件|
|ETF 价格比较和历史|三组跟踪指数均有日周月记录。篮子窗口存在时效冲突|新增基金分组离线通过|同一服务离线通过|盘中新鲜行情对照。篮子独立权限未开，单基金历史、份额、申赎缺失|
|盘中估算与轮动|旧代码已部署关闭。新代码只验证了合成轨迹及保护逻辑|未启用|未启用|同帧单位、完整连续样本、午休恢复、负载、开关批准及双端实答|

## 12 月 27 日 · [生产回执及恢复](MCP_V33_V34_RELEASE.md)

|场景|网站计算与数据|Codex 原生|普通 ChatGPT|限制与验收|
|---|---|---|---|---|
|指定池、策略与诊断|v45、日价和复权因子、筹码、大单、信号表。12 月 25 日十股站内实数及两页核对通过|原生 STDIO、桌面当前连接和重载后的全新桌面对话均完成真实十股核验。新会话自主选用 research_candidates|对应子进程实调通过，普通新对话内容经用户回传核对通过。插件已发现工具，另一次直调被锁屏保护拒绝|18:32 桌面验收通过，逐股评分、五日大单与前三关键位一致。普通 ChatGPT 实答与本机同刻插件事件仍未独立配对|
|盘口、触发、同窗行业与市场|V3.4 随包部署，权限关闭，授权请求返回 403|无 research_intraday|无 research_intraday|不采样。百倍资金单位差异、连续交易及标准分钟数据分别待验|
|原 16 项基线|三组旧结果切换前后一致，板块、个股、1430 同桶含主线站内可用|16 项输入输出和注解保留|16 项输入输出和注解保留|原 13 项包含在内。未逐项实调，其他桶及原分时拒绝原因不外推|

详细对应关系及未开放范围见[本地交付](MCP_V33_V34_RELEASE.md)。原 57 组网站业务分类沿用，新增接口不重复计入业务覆盖率。

## 12 月 26 日晚 · 修订五件实际上线

下方 19:09 及更早记录为历史预检。新路由七项在 [生产记录](MCP_V3_RESEARCH.md) 逐一对照。以下验证日期为最近完整收盘日，非盘中。

| 能力 | 网站与样本 | 原生进程 | 常驻插件 |
| --- | --- | --- | --- |
| 行业、概念资金与结构 | 120 组六窗有效。概念短窗 379，60 日 378。广度按各均线有效分母 | 修复后连续查三日排名、成分广度成功 | research_sectors 连续两次成功，排名、概念均线分母和比例抽查一致 |
| 成交额、情绪、主线 | 82 个同桶与前五日同刻对照，分层情绪、主线龙头有值 | 连续查询成功 | research_market_history 通过，同桶、情绪和主线抽查一致 |
| 个股前复权及指数 | 日周截至 12 月 25 日，月末截至 11 月。缺失因子与预热列单列 | 个股与指数连续调用成功 | research_price_history 股票和指数均已核对各周期末日、根数和均线距离 |
| ETF | 本批只核准基金对应的跟踪指数，基金自身日线、份额与申赎未提供 | 基准与相同指数分期一致 | 共享价格历史工具，缺口照实返回 |
| 旧收盘组合与个股组合 | 收盘背景和广度、未复权个股结构与日线 | 两次 joint.available 成功 | Codex 经连接插件另验两项成功，核同日、热力图和 K 线字段 |

原生 SDK 19:36 连续 7 次真实调用，9 个 GET 均 200。第一次桌面新对话仍连接 15:25 旧进程，其目录停在 12 月 23 日，扩展授权交集为空，不能计为实答。19:45 现有插件刷新为 16 项后，经 Codex 的连接插件串行验收三个新工具，共五笔 200，最小响应间隔约 5.34 秒。样本、日期、关键字段和缺口与原生新进程相符。插件直调、普通 ChatGPT 自然语言和原生桌面实答分开登记。

## 12 月 26 日 19:09 · 修订五件的实际覆盖

| 能力 | 生产最近完整分区独立验算 | 线上新增路由 | 原生 Codex 与普通 ChatGPT |
| --- | --- | --- | --- |
| 行业、概念资金与内部广度 | 行业六窗完整。概念一项缺一个长窗交易日。所有受检概念均有三项均线有效样本，周名单家数与当日披露有差异 | 待批 | 分别待启用和实答 |
| 成交额、情绪、主线与龙头 | 同桶与前五主线复算通过。主线宽表与主题频次分列 | 待批 | 分别待启用和实答 |
| 个股前复权、指数、基金基准 | 单股、批读、三指数与基准标识通过。日 RPS 有缺档，单基金历史及申赎未补 | 待批 | 分别待启用和实答 |

旧工具两端各 13 项定义一致。Mac 暂停，未标记当前在线。见 [本轮证据](MCP_V3_RESEARCH.md)。

## 12 月 26 日 16:28 · 1338c70 最新分区预检

12 月 25 日生产缓存已做独立只读计算。行业及概念资金、同桶成交额、情绪及三指数通过抽查，单股前复权超预算，概念成分和主线缺失。线上没有挂载新路由，两个入口维持原清单，Mac 常驻预检前已暂停。不得依据首包历史回放标记已上线或已启用。详见 [分项记录](MCP_V3_RESEARCH.md)。

## 2026 年 12 月 26 日 · V3.1 与 V3.2 本地增量

|能力|网站及数据证据|原生 Codex|普通 ChatGPT|
|---|---|---|---|
|行业、概念资金、结构与风格|候选，真实历史短窗通过。60 日含缺档测试，长窗生产覆盖待核|隔离注册、调用与撤权通过|同一投影的插件服务端通过，未刷新线上清单|
|市场分时、情绪和主线|候选，分层情绪与涨停梯队独立历史回放通过。曲线待同日实数|隔离已测，未启用|隔离已测，未启用|
|日周月及指数历史|候选，前复权、六档均线、关键带、趋势阶段及三指数分页实测。RPS 连续性待核|隔离已测，未启用|隔离已测，未启用|
|ETF|原盘中白名单不变，候选仅联查指数。缺单基金历史、份额及申赎|基准映射已测|基准映射已测|

以上新增尚无线上新对话验收。详见 [五件候选](MCP_V3_RESEARCH.md) 和 [路线图](MCP_V3_ROADMAP.md)。下列历史状态按对应时间理解。

## V3 增量矩阵　12 月 23 日晚间发布后

以下更新优先于下方历史表。保留 57 个业务组和原 13 个工具。网站、原生、插件三列分别记载。

| 原组及优先级 | 实现与证据 | 网站 | 原生 Codex | 普通 ChatGPT |
| --- | --- | --- | --- | --- |
| 38、39　P0 名单筛选 | 同日 v45 与日线，条件、字段、预设、别名、排名、分页、缺失原因和中位数。个人指定名单与网站自选库隔离 | 四件及独立开关上线，真实 42/50/100 通过 | 新 STDIO 已发现 symbols，真实十项、百项跨页及零点后读取通过。桌面新对话经连接插件实答通过 | 已启用。十项真实自然语言问答的入选、排序、趋势分歧通过，三项落选均线解释有遗漏，详见发布记录 |
| 10　P0 板块流动 | read_l1 按帧核来源与最旧时刻，全窗配对，速度、回吐、价资方向 | 受控输入，无线上采样 | 未开放 | 未开放 |
| 07、13、30　P0 ETF 和指数 | 跟踪指数原值、日周月序列与关键位，三条真实历史区间。单基金净值、份额与权重缺口独立记录 | 未部署序列 | 保留 V2 快照能力 | 同左 |
| 43　P0 分钟 | 标准分钟输入、股票因子与日内右端标聚合，拒绝个人采样 | 缺标准分钟数据 | 未开放 | 未开放 |
| 38、49　P1、P2 候选诊断与类比 | 价格、筹码、大单和多周期对照，历史窗口与结果段隔离，个人报告实测 | 内部历史回放 | 新增部分未开放 | 新增部分未开放 |

新增开关、固定接口、审批和回滚见[V3 记录](MCP_V3_RESEARCH.md)。

2026-12-23 北京时间。按网站使用问题统计，57 个业务组含 7 个非投研隔离组及 1 个原始批量隔离组。对照[原矩阵](MCP_DATA_CAPABILITY_AUDIT_20261221.md)、[六件发布记录](MCP_BATCH2_PLAN_20261221.md)、[接收方边界](MCP_DATA_AUTHORIZATION_MATRIX_20261221.md)。按方法、路径核对 251 条业务路由（201 GET、50 POST）与原 6 条独立鉴权 GET，另有 1 条 V2 鉴权模板限定 6 类读取。多个问题可指向相同路由。路径仅用于追溯，禁止把任意页面或 GET 变成代理。午后仅读取少量指定生产分区的结构、日期、覆盖与代码兼容性，未触发缓存生成或逐路由请求。部署状态来自发布清单及注明的真实回包。没有证据的起止日、频率及字段许可保留未知。

## 本次增量

12 月 23 日 23:02 更新 Mac 两端的查询节奏和组合参数，见[V3 证据](MCP_V3_RESEARCH.md)。网站路由数、权限和原有 13 项名称不变。原生 STDIO 和插件服务端各连续八次，在线插件再连续九次，均为实际收盘分区。仅基于输入或本机历史分区的序列、ETF 份额及资金研究不得登记为双端开放。

20:19 八文件版已在生产安装，20:22 站内用当天已完成收盘数据验证六个查询。302 仅在同日证券名录匹配后进入收盘统计和候选。20:28 更新 Mac 私有副本，22:01 切换本机常驻服务。新启动的原生 STDIO 已用六个工具读取真实收盘数据。普通 ChatGPT 已刷新，用户确认看到其中两个新工具。详见[生产回执](MCP_V2_RELEASE.md)和[Mac 记录](MCP_REAL_MAC_SERVICE.md)。

| 已部署的查询 | 受控范围和检查 | Codex 原生 STDIO | 桌面 Codex 问答 | 普通 ChatGPT 问答 |
|---|---|---|---|---|
| get_close_context | 三指数、五日概念、估值、席位方向、户数与成长交集分别通过 | 实 | 待验 | 注 |
| compare_closed_industries | 相邻两个收盘涨幅前五和参涨率 | 实 | 待验 | 注 |
| get_tail_distribution | 同股配对行业符号分组与反例 | 实 | 待验 | 注 |
| get_closed_turnover | 六个连续日沪深股票成交额 | 实 | 待验 | 注 |
| screen_v45 | 全市场和单行业各实测两条件与前五，其他预设及盘中批查待验 | 实 | 对（插件） | 注 |
| study_stock_structure | 单股未复权闭合日周月、成本与获利比例、分期大单资金 | 实 | 对（插件） | 注 |

上表「实」代表原生 STDIO 真实读取，「注」代表当前插件服务端已注册，「对」只计下文注明的实际对话。盘中连续轮动、概念成分广度、标准分钟线、两融和新闻不在本批。后续依[共同路线](WEBSITE_FEATURE_BACKLOG_20261221.md)优先 ETF 与多周期。新问题重新取数。

## 当前使用与证据

57 组中，5 组已按表内范围启用，5 组部分启用，9 组新增受限子项已启用、1 组仍为站内候选，5 组仅离线输入，1 组部署关闭，23 组未接，8 组隔离。一个业务组可能对应多个工具，不能把组数折成全站数据覆盖率。详情见[发布范围及回退](MCP_V2_RELEASE.md)。

现用许可下两端均注册十二项金融工具，另加本地目录或插件规则。Codex 与 ChatGPT 分别读到 27、30 项各自的私有许可交集，这些是开关数。网站与 Mac 均按已启用范围执行，旧会话缓存可能更少。以下是切换前的旧版证据。11:46 Mac 通道恢复。首次确认后，插件的市场与行业联合收盘读取成功，Codex 新 STDIO 在同一个授权会话中连续取得前五筛选和日线指标，交易日均为 12 月 22 日。午休没有将它们标为今日实时行情。未保存真实金融数值。

| 入口 | 当前金融注册 | 已发布网站入口 | 明确限制 |
|---|---|---|---|
| 两端 | get_market_overview | market、research、status | 盘中 L1 与已完成收盘分开，归档可混源。行业样本和资金配对样本各自核验 |
| 两端 | get_sector_rankings | research | 行业前五或后五。收盘资金只给同成分两个时点的估算变化。无成分生效日不开放概念 |
| 两端 | get_real_stock_snapshot | realtime/raw | 限一只，禁循环。原始行情可能混源，不能代替标准分钟线 |
| 两端 | get_batch_quotes | quotes | 连续交易 1–8 只，ETF 白名单，逐行剔除陈旧、兜底或无覆盖 |
| 两端 | screen_cached_stocks | screen | 全市场 6 条交集，最多 5 个代码，可附盘中观察。行业参数在当前生产版本被拒绝 |
| 两端 | get_stock_technical | technical | 单股 65 个连续交易日初始化，最多返回 10 根未复权日 K。日线和指标分别授权 |

**状态读法**　下表的阶段仅指金融查询。已启用表示已经开发、部署且开关打开，具体可用子集见字段和限制。部署关闭表示已存在通用入口但当前禁止该能力。受限启用表示仅有列明的统计或有限条件可以查询，不代表这一组全部可用。站内候选表示已有隔离实现，尚未完成生产发布。离线输入表示只验算过传入的样本，未接入常驻服务。未接表示没有获准的只读路径，网站自身仍可有功能。隔离表示不列入金融工具。入口列的「注」为该接收方注册并配置；「实」另有此次真实进程或连接插件返回；「对」有历史真实对话证据，仅限注明子项。普通 ChatGPT 列的「实」指其连接插件，不能算普通对话通过。「—」未注册。最后一列定义仍需真实提问验证的内容。T 指 TuShare，幕指幕数据。未列最早历史日时只说明设计窗口，不承诺缓存连续。

## 集中实施顺序

1. P0 复用已开放金融工具，先做广度和行业参与的对照、尾盘方向与净额符号、同一时段行情可比性、策略分母及日线关键位。用同一 GPT 综合证据，不再发起模型请求。普通 ChatGPT、Codex 新对话和工具层证据分别记账。
2. P1 站内集中包优先复用 screener 的条件与预设、stock_study 与 mcp_p1_local。限制为当前完整交易日的只读缓存、单行业与单证券、至多前五。周月、成本与日资金分开控制，缺一项不推断其他结果。先离线验证，生产部署与对外启用分别批准。
3. P2 补时间与来源证据，优先盘中市场总量、行业连续性、ETF 与风险上下文。只有现成的完整分区才消费，不从对话启动新计算任务。P3 依赖独立内容、宏观、历史复盘和授权证据。X 保持隔离。

## 逐项映射

| 编号与能力 | 优先 | 网站来源和模块 | 可追溯的网站入口 | 字段与历史范围 | 更新时点及可靠性 | MCP 阶段 | Codex | 普通 ChatGPT | 具体缺口与复用办法 | 验收问题 |
|---|---|---|---|---|---|---|---|---|---|---|
| 01 单股快照 | P0 | 幕 L1 或新浪兜底，Web 内存 | `/api/realtime/raw` | 单股开高低昨收、价量额、振幅与日内位置，仅当前快照 | 盘中按代码时间，五分钟内才计算，混源不可辨 | 已启用 | 对 | 注 | 现有 get_real_stock_snapshot 单代码，复核逐股源及转传边界 | 查询单股时返回行情时刻及陈旧标记 |
| 02 原始批量接口 | P0 | 同一接口支持多代码 | `/api/realtime/raw` | 原始多证券全部列不外传 | 批量改用 06，禁遍历单股 | 隔离 | — | — | 原始快照保留单股，批量仅走 quotes | 两只证券应明确当前限制 |
| 03 市场概览与广度 | P0 | 幕，MarketSnapshot | `/api/realtime/board` `/realtime` | 涨跌平、有效样本、上涨占比、涨跌差，最近完整收盘 | 盘中连续时段或交易日历确认收盘；无总量证明不报覆盖 | 已启用 | 对（插件） | 对（实答） | 区分连续交易与盘后。复盘可同时比较行业参与度 | 涨跌平之和等于入样数，剔除项另计，空样本不报涨跌比例 |
| 04 行业强度及主动资金 | P0 | 幕＋T 申万，realtime_fund | `/api/realtime/board` | 行业等权涨幅、参涨率、样本、尾盘同成分估算增减前五 | 盘中只价格，尾盘双时点；不证明持续流入 | 部分启用 | 对（插件） | 对（实答） | 盘中行业等权，收盘按同名行业比较。相邻收盘前五与全配对分组已用原生 STDIO 核对。原对话覆盖旧榜 | 前五行业有样本数，资金缺榜不按零 |
| 05 概念强度及主动资金 | P1 | 幕＋T 同花顺成员缓存 | `/api/realtime/board` | 概念等权涨幅、成分覆盖，资金独立 | 周度成员重复、有效日缺失，需消重并按日核验 | 部署关闭 | — | — | 区分成分有效日，按股票去重后重新核对范围 | 缺映射时不生成题材榜 |
| 06 批量股票行情 | P0 | 幕，Web 内存 | `/api/realtime/raw` | 股票价格、昨收、涨幅、逐股时间，最多八只 | 连续交易逐行验源验时，拒绝补价混入 | 已启用 | 注 | 注 | quotes 单次最多八只，检查各自时间 | 验证正常、缺失及过期混合批次 |
| 07 ETF 快照 | P0 | 幕，逐只核快照覆盖 | `/api/realtime/raw` | 510300.SH、159915.SZ、588000.SH 限价涨幅；无 ETF 净申赎 | 同 06；没有份额与申赎凭证不能从涨跌推出资金 | 已启用 | 注 | 注 | 仅白名单三只，缺失逐项标出 | 基金与指数区分，逐只核品种 |
| 08 全市场收盘因子筛选 | P0 | T，screener v45 | `/screener` POST `/api/screen` | v45 命中数、完整样本、前五、相对上一收盘 MA20 | 按最新闭合日分区，盘中仅附临时状态 | 已启用 | 对（插件）＋实 | 对（实答） | 六条件交集，计数、前五与前收盘 MA20 的盘中观察分开 | 前一交易日 RPS 与 MA 条件交集 |
| 09 行业及概念内筛选 | P1 | T 行业及概念缓存 | POST `/api/screen` | 精确行业交集、前五；概念另需有效映射 | 因子表同一日，现网禁传行业和概念 | 受限启用 | 对（插件，限定行业） | 注 | screen_v45 精确匹配申万二级已用两条件实测，概念缺历史映射或生效日 | 只返回指定范围内符合条件的代码 |
| 10 滚动资金与广度 | P1 | realtime_hub 内存双队列 | `/api/realtime/board` | 行业和广度各 64 帧，约每 30 秒采样，窗口约 32 分钟 | 盘中内存队列，重启后可断帧；禁跨午休拼接 | 站内候选 | — | — | 只对同来源、同时间段、配对样本不变的连续帧做轨迹验证。生产缺少逐帧来源，保持关闭 | 剔除跨午休、陈旧资金和样本漂移，列出改善但仍负的反例 |
| 11 竞价、盘口与异动 | P2 | 幕，realtime_fund 和 realtime_scan | `/api/realtime/board` | 竞价虚拟价、买卖盘、量比、急拉事件；具体档位未验 | 按竞价与连续时段分口径，需保存字段时间 | 未接 | — | — | 拆竞价、五档、内外盘、量比及急拉事件，去自选 | 竞价虚拟价格不得作成交价 |
| 12 尾盘回放 | P0 | tail_archive | `/api/realtime/replay` | 尾盘归档快照时间、同成分两帧净额估算，最近收盘 | 收盘后核对双时点、映射与样本 | 部分启用 | 对（插件） | 对（实答） | 按最近有效收盘限定输出，仅统计与行业双时点 | 收盘后复看当日最后有效帧 |
| 13 指数与多周期走势 | P2 | 新浪＋T，index_board | `/api/index-kline` | 指数 OHLC、涨幅、周期走势；可用首日待核 | 盘中独立源与收盘日线，核指数身份和来源 | 受限启用 | 实 | 注 | indices 只读上证、深证成指和创业板指 21 根日线，复核前收与涨幅。缺失项分列 | 指数涨跌与同日参涨率是否背离？比较 1、5、20 日及 MA20 |
| 14 市场情绪与体检 | P1 | market_sentiment、market_overview 日线缓存 | `/api/market/overview` `/api/sentiment` `/overview` `/sentiment` | 沪深股票六个连续收盘日，情绪历史未核 | 盘后日序列；盘中金额需同源累积和全样本 | 受限启用 | 实 | 注 | 已核验成交额对前日及前五日均额的比较，情绪和实时看板待拆分 | 解释涨跌与量能是否背离 |
| 15 冰点及风格雷达 | P2 | ice_radar、style_radar、market_radar | `/api/market/ice-radar` `/api/market/radar` `/api/market/style-radar` | 冰点、风格与异动评分，限已算快照 | 需标扫描结束时间，不准触发后台计算 | 未接 | — | — | 读取最后快照，隔离后台扫描 | 冷启动返回缺口且不开线程 |
| 16 盘后资金脉冲 | P2 | T，market_fund | `/api/market/fund-pulse` | 单日大单分档、净额与脉冲 | 盘后资金分区，不能与内外盘相加 | 未接 | — | — | 只读盘后分档流量，标实际日期 | 解释与 L1 估算的差异 |
| 17 行业资金与持续性 | P1 | T，industry_flow、industry_detail | `/api/industry` `/api/industry/detail` `/api/industry/persistent` `/api/industry/persistent-detail` `/industry` | 行业净额、连续天数及成分，目标 1/5/20 日 | 盘后逐日同口径，需成员历史与独立资金权限 | 未接 | — | — | 按日限行业数，分离研判和成员查询 | 跟踪行业五日净流入和覆盖 |
| 18 概念资金与切换 | P2 | T，concept_flow、concept_detail | `/api/concept` `/api/concept/detail` `/api/concept/persistent` `/api/concept/persistent-detail` `/api/concept/switch-radar` `/api/concept/theme-map` `/concept` | 概念净额、持续天数、切换与主题映射 | 盘后分组，核对当期成分并披露重叠 | 受限启用 | 实 | 注 | themes 复用同花顺概念日表和站内过滤，近五日同码同名样本，按当日净额取前五。无成分推断 | 对比前日排名、五日净额与正流入天数，检查今日强而五日弱的题材 |
| 19 板块诊断及结构 | P2 | sector_diagnosis、market_structure | `/api/diagnosis` `/api/diagnosis/sector-fund-series` `/api/diagnosis/sector-leaders` `/api/diagnosis/structure-radar` `/diagnosis` | 板块强度、领涨成员、结构与资金序列 | 日线与资金分开验期，禁返回全成分 | 未接 | — | — | 读取诊断及领涨、资金序列 | 比较龙头与板块强度 |
| 20 板块多周期 | P2 | sector_mtf、sector_trend | `/api/diagnosis/sector-mtf` `/api/diagnosis/sector-mtf-kline` `/api/sector-trend` `/sector-trend` | 板块日周月 OHLC 和阶段 | 盘后重采样，按是否完整封闭分组 | 未接 | — | — | 缓存重采样和趋势阶段 | 行业日周冲突有明确周期 |
| 21 板块强度广度热度 | P2 | sector_scope、sector_radar、sector_strength | `/api/sector/breadth` `/api/sector/heat` `/api/sector/radar` `/api/sector/strength` `/api/sectorscope` `/sectorscope` | 行业广度、热度、排名，历史仅缓存范围 | 盘后核日期与池大小，去掉关注标记 | 未接 | — | — | 拆日线广度、热度和排名，排除关注标记 | 板块上涨占比与样本日一致 |
| 22 主线与生命周期 | P2 | mainline、theme_lifecycle | `/api/diagnosis/theme-lifecycle` `/api/mainline` `/api/mainline-board` `/mainline` | 主线分、持续期与周期状态 | 依赖既有日终评分快照 | 未接 | — | — | 复用既有主线分数和生命周期结果 | 举证主线切换及失效日 |
| 23 题材与产业链 | P3 | theme_llm、tech_chain | `/api/chain` `/api/chain/levels` `/api/theme/detail` `/api/theme/list` `/chain` `/llm` | 主题关系与上下游标签，无全文 | 按已有生成版本与发布日期，禁新推理 | 未接 | — | — | 仅读已有主题关系和上下游映射，不触发生成 | 查询行业链位置且无新模型费用 |
| 24 涨停及连板 | P2 | T，limitup_review、demon_profile | `/api/demons` `/api/demons/live` `/api/limitup` `/demons` `/limitup` | 涨停、连板天数、梯队与开板情况 | 盘中临时与收盘确认分列，核停牌 | 未接 | — | — | 分离历史连板与实时强度 | 核对连板天数及停牌缺口 |
| 25 资金一致性 | P2 | fund_alignment | `/api/fund-alignment` `/fundalign` | 分来源资金方向和一致性 | 各资金源以最新共同日期对齐 | 未接 | — | — | 按原窗口比较渠道并保留冲突 | 解释资金分歧 |
| 26 龙虎榜 | P2 | T，lhb_inst、lhb_seats、lhb_review | `/api/lhb/inst` `/api/lhb/review` `/api/lhb/seats` `/lhb` | 上榜原因、席位与机构净买入，限公开汇总 | 盘后披露，核榜单日期与重复事件 | 受限启用 | 实 | 注 | seats 仅对机构专用席位按证券计方向，排除多原因、疑似重复、字段缺失。无逐席明细 | 上榜有效样本与排除数能否对上？能否外推全市场？ |
| 27 人气与活跃度 | P3 | 第三方热榜，activity_rank、hot_reversal | `/api/hot-reversal` `/api/hotrank/universe` `/api/market/concept` `/api/market/hot` `/hotpicks` | 人气位次、峰谷与反转 | 榜单采样时点独立，转载范围待核 | 未接 | — | — | 仅读已有排名快照，核实转载范围 | 热度回升与价格趋势分开 |
| 28 市场新闻与日历 | P3 | 新闻源、经济日历，market_extras | `/api/market/calendar` `/api/market/news` `/market` | 事件标题、发布时间和日历，排除正文 | 逐事件核发布时间、时区和可转传范围 | 离线输入 | — | — | 仅对窗口内已发布时间明确的新闻去重，复用 news_guard 风险词。没有全文、外链或实际事件归因 | 核对去重后风险线索数。区分关键词和事实 |
| 29 股票画像及日周月技术 | P0 | T，stock_profile、mcp_p1_local | `/api/stock/profile` `/stock` | 单股 D 线与 MA、MACD、BOLL、KDJ；站内 D/W/M 最多 530 日输入 | 仅完整日，去首尾残段；月样本不足保持未知 | 部分启用 | 实＋对（插件） | 对（实答） | 单股十日未复权日 K，指标使用 65 个交易日，闭合日周月联动有原生实读和桌面插件实答，月线不补不足样本 | 比对 MA、MACD、BOLL、KDJ |
| 30 ETF 日周月指标 | P1 | mcp_p1_local 仅注入日线 | 跨模块 | ETF 历史量价及 D/W/M 指标，仅支持已核来源输入 | 核基金分红、复权与日期覆盖，禁用股指替代 | 未接 | — | — | 核实基金日线来源和调整方式 | 创业板与科创50 ETF 多周期对照 |
| 31 趋势阶段与关键位 | P1 | trend_stage、key_levels | `/api/stock/profile` `/api/trend-stage` `/trend` | 阶段、局部高低、支撑压力参考 | 限已闭合样本，短窗极值不代表长期有效支撑 | 部分启用 | 对（插件）＋实 | 对（实答） | 原入口已验前九根高低和 MA5/10。完整 key_levels 需可核前复权 | 回踩候选需前收盘和当前价格双时点 |
| 32 筹码及成本 | P1 | T，chip_board、chip_cost | `/api/chips` `/api/chips/industries` `/api/stock/chipcost` `/chips` | 15/50/85 成本分位、均价、获利比例 | 同日筹码分区与日线，两端各自核验后放行 | 受限启用 | 实＋对（插件） | 注 | 核对成本分位与获利盘，不能据此识别机构 | 解释成本区所用日期与单位 |
| 33 个股日资金及两融 | P1 | T，moneyflow、margin_watch | `/api/stock/fund` `/api/stock/margin` | 个股大单与超大单净额 1/5/20 日及前五日；两融余额另核 | 资金按连续分区，两融用自身披露日 | 受限启用 | 实＋对（插件） | 注 | 日大单汇总已通过站内核验。两融仅以同一余额日期、价格及流通市值注入 margin_watch 验算 | 大单近五日与前五日方向是否冲突？融资数据是否滞后？ |
| 34 公司财务与经营 | P2 | T，company_profile、fundamentals | `/api/stock/company` `/api/stock/financials` | 主营、收入、利润、ROE、估值与股东户数变化 | 公告日可见，估值日与报告期分别标记 | 受限启用 | 实 | 注 | valuation 分别统计正 PE_TTM、正 PB 中位数和破净样本。quality 统计 v45 户数与扣非成长交集。未提供逐股报表和历史公告版本 | 每个分母各有多大？如何避免把超过 45 天的户数或亏损收窄当成近期增长？ |
| 35 监管与风险 | P2 | reg_risk、news_guard | `/api/stock/alert` `/api/stock/regulatory` | 风险公告、监管事件、关注窗口 | 逐条按发生与披露时间；禁联网和模型回源 | 未接 | — | — | 隔离联网和付费推理，仅返回有依据的风险事件 | 解释监管观察窗口 |
| 36 研报与分析师 | P3 | T、第三方研报，analysts | `/analysts` `/api/analyst/picks` `/api/analysts` `/api/research` `/api/stock/analyst` `/api/stock/research` `/research` | 机构覆盖、盈利预期、研报索引 | 按发布日与修订期，排除正文 | 未接 | — | — | 先核转载许可，限索引和汇总 | 按覆盖机构与时间比较预期 |
| 37 股性学习 | P3 | stock_learn | `/api/learn` `/api/learn/industries` `/api/learn/live` `/learn` | 历史行为、样本数和实时偏离 | 模型形成日与盘中快照分列 | 未接 | — | — | 缓存历史统计与实时对照分列 | 分行业说明有效样本 |
| 38 高级条件及预设 | P1 | screener 因子库及模板预设 | `/screener` POST `/api/screen` | 16 组 187 条件、78 自定义字段及 31 预设；仅选定字段 | v45 闭合分区；缺列拒绝，缺值不参与 | 受限启用 | 实＋对（插件，两条件） | 注 | 站内实测两个条件，未穷举预设。复用网页条件函数，不写入历史 | 逐个对照网站相同日期及阈值 |
| 39 选股池与催化 | P2 | stock_pool、bull_hunter | `/api/bull/ambush` `/api/bull/catalysts` `/api/stockpool` `/bull` `/stockpool` | 策略入池、催化与风险标签 | 只用已落库结果，区分信号日和披露日 | 未接 | — | — | 仅读已落库策略命中和风险标记 | 解释候选来自哪条策略 |
| 40 埋伏与盘中跟踪 | P2 | ambush_board、ambush_live | `/ambush` `/api/ambush` `/api/ambush/live` `/api/ambush/stocks` | 入池日、盘中触发与跟踪状态 | 上一闭合日与盘中逐股对照 | 未接 | — | — | 拆行业、股票及盘中确认 | 区分前日入池与盘中表现 |
| 41 共振与 LPS | P2 | resonance、lps_screen | `/api/lps-screen` `/api/resonance` `/lps` `/resonance` | 多维命中与 LPS 形态阶段 | 盘后既有结果，保留反向证据 | 离线输入 | — | — | 复用 resonance.score_resonance，输出完整输入池前五维度与反证。真实池与 LPS 数据仍需逐源核对 | 披露晚于观察日时拒绝跨日合并 |
| 42 做 T 候选 | P3 | t_screener | `/api/tstock` `/tstock` | 振幅、流动性与候选摘要 | 历史窗口与当日观察分列，禁读持仓 | 未接 | — | — | 只读预计算结果，排除持仓 | 按流动性和波动条件筛选 |
| 43 分钟行情与精细技术 | P2 | 新浪、minute_store、幕原生权限未证 | `/api/tcoach/minute` | 1/5/15/30/60 分钟 OHLCV、额与单位均待核 | 需标准完整分钟桶与复权证明，禁快照冒充 | 离线输入 | — | — | 标准完结分钟输入可验算 1/5/15/30/60 分钟。私人快照库隔离，无已确认全量标准分钟源 | 午休分桶、缺分钟、时标、单位、预热、剔除未闭合尾段 |
| 44 因子及池评估 | P3 | backtest.factor_efficacy、pool_eval | `/api/factor-efficacy` `/api/pool/eval` | 分层收益、样本外表现、有效期 | 仅已算结果，保留样本截止与失败窗口 | 离线输入 | — | — | 仅接收已有 factor_efficacy 统计，检查前瞻间隔与最少期数。没有自动回填或执行历史回测 | 比较五日与十日 IC、分层价差和不足期数，不能代替组合胜率 |
| 45 回测与策略探索 | P3 | backtest.engine、sector_backtest、strategy_scout | `/backtest` POST `/api/backtest/scout` POST `/api/backtest/sector` POST `/api/backtest/stock` | 回测收益、费用与回撤 | 仅历史匿名聚合，禁启动回测 | 未接 | — | — | 只读已算匿名摘要，隔离原 POST 和重算 | 核对费用、未来函数、回撤 |
| 46 策略绩效与追踪 | P3 | analyzer、db | `/api/strategy` `/api/tracking` `/strategy` `/tracking` | 匿名策略绩效、持有期 | 按评估截止日，账户隔离 | 未接 | — | — | 仅匿名策略级聚合，屏蔽账户及交易明细 | 区别实盘记录和回测区间 |
| 47 宏观及领先指标 | P3 | macro.store、compute、fed_watch、leadind | `/api/fedwatch` `/api/leadind/panel` `/api/macro/breakdown` `/api/macro/panel` `/leadind` `/macro` | 宏观读数、融资分层、杠杆、成交和广度 | 按各发布周期、时区和修订日期，禁用交易日代替 | [流动性首批已上线](MCP_V35_LIQUIDITY.md)，同批利差待核 | research_macro_liquidity 当前原生实调通过 | 插件直调和用户反馈问答通过 | 站内只读 macro_daily，复用 read_liquidity，不传原表。仅限收盘摘要，其他领先指标未接入 | 分层报告有效分母，缺数据或未发布不得记为零 |
| 48 海外地图与期货 | P3 | us_map、asia_map、us_futures | `/api/asiamap` `/api/asiamap/live` `/api/usmap` `/api/usmap/futures` `/asiamap` `/usmap` | 海外指数与期货快照 | 按当地交易时区和延迟，授权分源 | 未接 | — | — | 核海外源及延迟，分交易所时区 | 跨日对比有明确交易日 |
| 49 既有报告与复盘 | P3 | 报告文件、历史归档 | `/` `/report/{name}` | 历史报告日期与匿名结论 | 只读白名单摘要，不能任意取文件 | 未接 | — | — | 白名单提取去隐私摘要，禁止任意文件读取 | 分清报告生成时点和行情时点 |
| 50 综合投研与复盘 | P0 | 以上多源交集 | 跨模块 | 市场、行业、资金、筛选、技术的有限组合 | 先匹配日期和覆盖；单行业实答已验，连续资金未接 | 部分启用 | 对（插件） | 对（实答） | 按市场、板块、筛选、行情、技术组合，保留缺口 | 新会话能说明观察理由、风险与失效条件 |
| 51 认证及分享 | X | auth_session、share | `/login` `/logout` `/s/{token}` `/s/{token}/api/board` `/s/{token}/api/feed` `/s/{token}/api/index-kline` `/s/{token}/api/market/fund-pulse` POST `/login` POST `/s/{token}/login` | 登录态、分享口令与临时凭据 | 个人安全边界 | 隔离 | — | — | 保持分享入口隔离 | 不可取得 Cookie 或分享凭据 |
| 52 手工任务与推送 | X | 调度、采集及通知 | `/api/hotrank/activity/refresh` `/api/hotrank/detail-script` `/api/market/hot/sync-script` `/generate` POST `/api/generate/{session}` POST `/api/generate_selection` POST `/api/hotrank/history/ingest` POST `/api/market/hot/ingest` POST `/api/realtime/scan` | 采集任务、推送与生成 | 可能写入、破坏限流或新增费用 | 隔离 | — | — | 不注册任务触发器 | 只读询问不唤醒任务 |
| 53 交易与个人信息 | X | 个人库、附件、自选和计划 | `/api/diary/ai` `/api/diary/export` `/api/diary/list` `/api/hold/decide_one` `/api/hold/decisions` `/api/journal/ai` `/api/journal/export` `/api/journal/insight` `/api/journal/list` `/api/journal/quote` `/api/plan/export` `/api/plan/list` `/api/plan/qmt-script` `/api/portfolio` `/api/portfolio/list` `/api/portfolio/signals` `/api/swing` `/api/tcoach` `/api/watch-battlemap` `/api/watch-levels` `/api/watch/quotes` `/diary` `/diary/img/{name}` `/hold` `/journal` `/plan` `/portfolio` `/swing` `/tcoach` POST `/api/diary/delete` POST `/api/diary/image` POST `/api/diary/image/delete` POST `/api/diary/import` POST `/api/diary/save` POST `/api/journal/add` POST `/api/journal/delete` POST `/api/journal/import` POST `/api/journal/settings` POST `/api/journal/update` POST `/api/plan/add` POST `/api/plan/remove` POST `/api/plan/update` POST `/api/portfolio/add` POST `/api/portfolio/remove` POST `/api/portfolio/update` POST `/api/swing/add` POST `/api/swing/del` | 交易记录、持仓及日记 | 含个人资料及写操作 | 隔离 | — | — | 屏蔽读取与写入，通用算法单独审查 | 查询板块无个人名单 |
| 54 训练及个人认知 | X | 训练、打分、记录 | `/api/cognition/history` `/api/cognition/snapshot` `/api/insight/card` `/api/insight/quiz` `/api/tplus/new` `/api/train/ai` `/api/train/new` `/api/train/stats` `/cognition` `/insight` `/perception` `/tplus` POST `/api/cognition/review` POST `/api/cognition/save` POST `/api/insight/discuss` POST `/api/insight/grade` POST `/api/tplus/settle` POST `/api/train/answer` | 训练记录、认知画像 | 个人数据 | 隔离 | — | — | 关闭会话和答题接口 | 不启动训练或保存答题 |
| 55 历史、保存与删除 | X | 策略、报告和个人历史 | `/api/backtest/history` `/api/backtest/history/get` `/api/screen/history` `/api/stock/360/get` `/api/stock/360/history` `/api/strategy/list` POST `/api/backtest/history/delete` POST `/api/backtest/scout/note` POST `/api/lhb/review/note` POST `/api/stock/360/delete` POST `/api/stock/360/save` POST `/api/strategy/delete` POST `/api/strategy/save` | 保存、修改与删除 | 涉及持久化操作 | 隔离 | — | — | 屏蔽原始历史及修改入口 | 不产生历史记录 |
| 56 模型推理及对话 | X | LLMClient 和对话记录 | `/api/chat/session/{sid}` `/api/chat/session/{sid}/stream` `/api/chat/sessions` `/api/diagnosis/sector-mtf-ai` `/api/leadind/ai` `/api/mainline-board-ai` `/api/usmap/ai` `/chat` POST `/api/backtest/brief` POST `/api/chat/session` POST `/api/chat/session/{sid}/delete` POST `/api/chat/stream` POST `/api/chips/ai` POST `/api/macro/explain` POST `/api/stock/verdict` | 模型会话、推理与流式输出 | 涉及私有内容或额外费用 | 隔离 | — | — | 不暴露触发推理或私聊端点 | 无新增模型调用 |
| 57 股吧审计 | X | guba_audit，外部身份和内容 | `/guba-audit` `/guba-audit/{run_id}` `/guba-audit/{run_id}.json` POST `/guba-audit/run` | 外部用户内容与审计任务 | 含身份、转载与写入风险 | 隔离 | — | — | 隔离任务和个人原始资料 | 不可访问个人审计结果 |

## 真实验收记录

- 新桌面 Codex 于 22:07 至 22:09 在空白问题中自主组合查询。先读本地目录，实际金融请求经已连接的 AStock Real 插件，依次是城商行Ⅱ内两条件筛选、单股结构与原有日线技术。行业参数、前五排序、分母及顺序淘汰符合要求。多周期、量比、分位与非重叠资金窗口与原生试读一致。能够给出反向证据、月线缺项和失效条件。筹码成本邻近均线只提供观察线索，浮盈不能证明已发生卖出。此场景记桌面 Codex 插件实答，原生工具层证据另列。未把插件自动选择记作原生 STDIO 的自然语言路由。

- 22:01:59 至 22:02:40，新建原生 STDIO 连接连续完成六项 V2 实读。当天已收盘，指数与估值采用各自分母，概念四组与有效交集总数相符，机构席位排除项与正负平之和等于披露样本，户数和财务交集有独立分母。尾盘分组总数守恒，改善后仍负的实例可复算。相邻行业前五中出现平均上涨而上涨家数未过半。成交额两组比值可复算。全市场筛选缺失、各步淘汰和命中数合计等于原范围，候选未超过五只。单股未复权日周月排除了未闭合周期，月线预热不足项未补值，五日大单净额与当日及此前四日相符。未据此认定连续交易、实时报价或整站数据覆盖。

- 11:52 Mac 已切换，不改生产。网站和 Mac 使用相同收盘分区。12 月 22 日收盘 15:00:12，归档 15:00:15。12 月 23 日 11:53 新桌面 Codex 通过连接插件、用户普通 ChatGPT 实答及同源工具读取一致。回答能区分样本普跌、行业内部参与、期初净额与变化，未将两帧推为持续轮动。用户贴回的回答提到同一对话较早数据，不能认证这是完全空白的 ChatGPT 对话。
- 独立 Codex STDIO 在同一会话中完成六条件中两项的交集和单股日线。12:01 复核命中率分母、候选截断及 MA5、MA10 复算成功。未测试交易中的批量行情。无真实财务数值或候选代码落库。
- 资金变化榜仅有两端各五组。改善榜内的正负不能代表所有行业，需要对站内完整配对集合分组计数。新统计和周月、行业内自定义筛选尚无真实对话验收。
- 普通 ChatGPT 用户回传的 12:07:01 与 12:07:10 对应两次真实调用。12:08:46 与 12:08:51 的新桌面 Codex 也借助连接插件完成同题，原生 STDIO 另有独立调用。问题为最近完整收盘的 RPS120 与 MA20 交集、前五排序、单股最近十根未复权日 K 及反证。两端同日、完整样本、命中率、顺序、均线和区间复算一致。能识别反弹与动量分歧、缺量和周月证据不足。只验收现有六条件中的两项与日线。跨问题引用的市场数字不能算此次另取的市场数据。
- 其余场景需分项扩展验收。跨日行业榜关注新进、离榜与样本限制。全体配对尾盘统计要能区分转正、仍负与持平。筛选检查行业、预设排序和排除缺列。周月若没有足够已闭合样本须逐周期说明。两端都需先验证数据，再检查模型的反证、失效条件及未知项。
