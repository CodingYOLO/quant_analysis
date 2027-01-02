# astock-agent MCP 金融数据能力审计与分阶段实施计划

## 2027 年 01 月 02 日 23:22 · 板块优选与证据复核已上线

见[十二件合并发布](session_handoff_20270102_2322.md)。既有登录主题接口新增优选视图，产业链和资本视图扩充。只读现有日线、因子、逐股大单、映射、模型归档、标题和公告样本。勾稽同日同池，禁止回源或将局部披露当全市场。文件由浏览器临时读取，无上传。后续可评估低还原度的覆盖和失效条件，现有双端许可未覆盖新增内容，不新增工具或权限。

## 2027 年 01 月 02 日 22:34 · 收盘联动与波段核验候选

见[收盘研究候选](session_handoff_20270102_2234.md)。沿用登录情绪、主题、筛选接口，增加收盘视图与限定板块条件。复用日线、同周映射、因子和只读主题及宏观库。模型意见、成分表、分钟文件和批量结果不在双端本次授权范围内。无新增采集、订阅、模型请求或持久化。双端相关能力仍以原生和普通对话各自清单为准。

## 2027 年 1 月 2 日 20:51 · 登录主站字号已上线

[共用字号](session_handoff_20270102_2051.md)属本地显示偏好，无需向 MCP 传递，不增加路由、模型输入、采集或权限。

2027 年 1 月 2 日 [登录主站九件及 AI 投研六件](session_handoff_20270102_2012.md)沿用已有路由。交易记录按需查 ETF 站内名称和场内报价。日记用本人已保存材料，推理与写入仅按原网站操作触发。两端 MCP 不接收个人信息，不增加工具。

2027 年 1 月 2 日 [宏观课堂](session_handoff_20270102_1933.md)沿用原面板和手动讲解入口，仅使用已有指标，生成内容留在登录主站。无采集、评分或 MCP 路由变化。

2027 年 1 月 2 日 19:08 [首页导航修复](session_handoff_20270102_1909.md)仅调整登录首页的菜单展示，原链接集合不变，无新增业务接口、模型请求、数据字段、分享范围或 MCP 能力。

## 2027 年 1 月 2 日 18:35 · 次日计划和三页字号已上线

登录后的 **/api/decision** 沿用 overview 与 scan。可选 brief 仅引用本进程已核对的日线与成分范围，不能替代登录。只返回至多三张计划卡，不输出成分集合。仅网页展示，未加入分享或双端。数据口径与缺档处理见[发布记录](SECTOR_READING_PLAN_20270102.md)。

## 2027 年 1 月 2 日 · 个人决策首页已上线

登录主站 GET **/api/decision** 采用独立入口补丁，冻结工作树验证时另核路由。overview 复用板块全景和有效日线，scan 先筛选后分页，card 复用前复权、收盘大单及成本分位，risks 仅本人只读。无回源、推理、自动下单、分享或 MCP 权限扩展。验收详见[四项 P0](DECISION_P0_20270102.md)。

## 2027 年 1 月 2 日 15:53 · 板块全景收盘研究和休市保护已上线

既有个人网页的 study 参数已上线。按同日、同组和成分版本读取日线、复权因子、归档资金及同周映射。两榜各抽查两页无重复，错误版本被拒绝。无新业务路由、分享字段、自动提问、采集或双端权限。若后续接入两端，须先核对日期、口径、覆盖率与各自名单范围。见[发布核验](SECTOR_STUDY_20270102.md)。

## 2027 年 1 月 1 日 22:29 · 板块全景已上线

个人主站登录页 GET **/sector-desk** 已在生产原件接入，冻结工作树仍用独立补丁验证。联读同一收盘的行业诊断、同花顺概念日表、成分日线、同价因子及已存热度。检查同名不同分类、累计与逐日、收涨与均线广度的区别，活跃股大单字段须核实日期及单位。保留原三页。两端仍按 research_sectors 既有范围，网页新闻、热度及代表股组合不进入工具。[发布与验证](SECTOR_DESK_20270101.md)。

## 2027 年 1 月 1 日 21:24 · 盘后报告正式版

[板块复核独立三件](SECTOR_BRIEF_20270101.md)已上线。沿用已登录报告中心和原调度，未增加路由、权限或模型请求。已核对原生收盘背景、成交额、同桶历史与报告中心复算。新闻线索与站内评分未开放为 MCP 工具。

## 2027 年 1 月 1 日 16:23 · 盘感训练的假期入口

沿用登录后 GET `/perception`，参数为 `mode=holiday`，仅模板分支，无新路由和 MCP 工具。来源为站内已存日档、历史分类、既有代表股映射。验证问题是能否在不展示次日答案的情况下从行业切到同日个股并验证首判。仅用于本人学习，整页内含历史序列和参考答案，禁止外传整页，不得当成实时数据。[验收和恢复](HOLIDAY_20270101.md)。

## 2027 年 1 月 1 日 · 产业链逐日训练

[个人历史复验](DAILY_CHAIN_20270101.md)使用现有静态代表股和已有交易日历、日表、复权、资金日档。本地按日校验，不联网、不写档。个人记录、完整样本、持久标记不进入 MCP。未改网站路由、预设或分享范围。

## 2027 年 1 月 1 日 · 练习与收盘观察分离

[复盘第二批](DAILY_PRACTICE_20270101.md)仅复用现有 screen_v45 和 research_candidates 对本人收盘观察池进行受限核验，未新增工具或生产接口。股性相对市场中位数的窗口、首答、错题、关注仅在个人训练文件内使用。不向网页、GitHub 或 MCP 暴露记录。

## 12 月 31 日 · 个人历史训练

[日线回放与案例](DAILY_REVIEW_20261231.md)使用已有交易日历、申万历史分类、行情、复权和大单日档。未新增生产路由或预设。个人导出含多日聚合、样例和未来答案，不随现有双端工具传送。未来如需对话练习，先评估最小汇总权限、截止日、答题前后隔离及独立验收。

## 12 月 31 日 · 收盘归档改为同帧写入

[站内两件已上线](CLOSE_PAIR_20261231.md)。原有收盘读取契约、时效和双端权限均未变。来源仍为站内收盘归档，保留逐项时间、样本和资金估算边界。12 月 31 日原档不一致仍不可作为已核验汇总。下一次自然收盘需对照同一档的价格行与广度、读取器及登录回放，不把本地历史日线或服务健康当作验收。

## 12 月 31 日 · 行情回顾的盘感练习

四行联动与精华使用原本人回顾接口投影的有限板块和同代码代表股。只在浏览器内核对同一半日的广度、前排与相对市场变化。无新增路由、采集、付费推理或模型数据范围。Codex 和普通 ChatGPT 不接收练习、榜单或帧。验收问题见[本地候选](MARKET_REPLAY_20261231.md)。

## 12 月 31 日 · 行情回顾本地候选

GET `/market-replay` 和 GET `/api/market-replay` 仅本人登录网站使用。按交易日展示已验开收盘和另行获批后才会积累的盘中价格采样。不上分享页，两个 MCP 入口均不增加权限或传送盘中帧、名单及个人记录。成交额与净额分开，不引入未验盘中资金。网站能力与回放完整度单独验收。

## 12 月 31 日 · 收盘故事与 L1 新鲜度

[只读复用及验收](DESK_STORY_20261231.md)。网站原报告中心和个人盯盘本地候选，未部署。复用日线、大单、概念日表、现有看板与收盘归档。双端仍按已有广度、板块、市场和股票研究权限取证。个人报价例外、名单、讲盘全文及未验盘中资金均不新增传输。无新增路由和工具。

## 12 月 31 日 · 四页复用已有日表与授权页面

行业和概念日表增加网页分组依据，股性与学习复用既有数据。见[记录](FLOW_GUIDE_20261231.md)。共同成员、两日覆盖和反证对后续研究有价值，先核验生产日表。未增加路由、原始名单下发、MCP 许可或分享范围。

## 12 月 31 日 · 分享看板题材汇总

[六件候选](SHARE_THEMES_20261231.md)已通过本地测试。沿用原全推、周映射、前收行业及广度窗口，仅为原口令保护的分享看板提供聚合视图。生产发布和实盘验收待完成。Codex、普通 ChatGPT 的题材汇总与个股明细权限均未改变。

## 12 月 30 日 23:25 · 北向四件已上线

[站内回执与回退](NORTH_POOL_AUDIT_20261230.md)已核实展示、评分及旧版报告。保留现有工具与数据权限。历史验证只读执行，未安装到生产，未新增双端能力。下一批验证仅用自然生成的同日摘要匹配池，邮件和历史验证分别记录。

## 12 月 30 日晚 · 北向方向修复候选及系统池验证

[范围及限制](NORTH_POOL_AUDIT_20261230.md)。资金三角、两处页面和旧版盘后已本地修正，未发布。系统池只读历史验证使用归档和交易日历，没有增加 MCP 工具、权限、接口或采集。两端不开放历史池名单，存量池回放不计为实发名单或双端实答。

## 12 月 30 日 22:12 · 盘后选股九件及三条原任务已上线

先读[上线及回退记录](CLOSING_POOL_20261230.md)和[交接](session_handoff_20261230_2214.md)。勿重复发布、补盖批次或补发。交易日 18:35 复盘、19:25 原预热、19:30 建池、19:45 验同批、20:05 选股。16:15 静默。严格模式缺数据不生成空报告，筛选和观察分开，60 分门槛不变。未重启 Web，现有两端 MCP 及数据权限不变。下一次自然定时执行、实收和真实费用待验。历史卡片试排不计为实发。保留 12 月 31 日原条件检查。

## 12 月 30 日 21:20 · 日历与营业部观察网站已发布

[五件实装及回退](CALENDAR_SEATS_20261230.md)已核对网站模板及原有缓存，两个入口继续沿用原机构榜摘要，不新增营业部明细、账户、名单或风险筛选权限。下一次日历自然写入待验。下方此前的本地候选记录为历史进度。

## 12 月 30 日 21:01 · 网站问答与推送已发布

[两批发布回执](REPORT_CHAT_20261230.md)取代下方待批状态。网站的收盘比较、问题库、移动邮件和选股榜评分均已安装，已在站内用历史归档复验。待自然收件及真实模型问答，双端工具和传输许可未改。

## 2026-12-30 · 网站问答和每日简报增量

[候选清单](REPORT_CHAT_20261230.md)新增站内收盘对比与问答预设，既有站内工具调用路径，无新增 HTTP 路由。沿用交易日历、TuShare 日线、大单估算、v45 及前复权因子，明确小池核验范围。邮件排版不构成金融数据源。当前不开放新 MCP 接口、报告或私人名单。若后续双端接入，须另验交叉日、缺口、复权锚、时间窗、覆盖与传输上限。

12 月 30 日 15:46 [个人盯盘分类](REALTIME_DESK.md)已上线。复用 v45 行业、本周成分。仅修改原登录响应副本和个人表格。自选、持仓及关联不传送两端，未新增 MCP 工具或权限。

12 月 30 日 15:31 [个人实时盯盘十件](REALTIME_DESK.md)已上线，完成盘后验收。个人页入口已验证，收盘不触发新观察。既有分享模板不含个人组件。无新 API 或 MCP 权限。分钟及盘中资金保持原限制。

12 月 30 日 [个人盯盘四项证据](REALTIME_DESK.md)使用原行业、周映射、v45、稳定关键位和前收筹码，价量轨迹限当前页面。两端新增能力均未启用，不读取私人分钟数据库，不将上方采样带当作真实成交峰。当前可检验条件、缺项、相反结构与失效的界面呈现，实盘同步仍待验证。

12 月 30 日[盘中观察的本地开发](CHAN_RESEARCH.md)复用原站价格效率、日线回踩评分、事前关键位及量比。日线历史已逐根核对，标准分钟仅有输入验证。无额外查询、权限或生产接口。

12 月 30 日新增[缠论结构离线验收](CHAN_RESEARCH.md)。网站既有日线和复权计算、指数点位及 MACD 复用。逐根验算，笔级和线段级独立计数。无生产接入、接口、权限或新采集。

12 月 30 日新增[个人实时盯盘首批候选](REALTIME_DESK.md)。复用现有个人 board、前收因子及关键位、前日尾盘价格归档。未加路由、订阅、采集或模型。两端无新增工具或权限。未核资金不进入本次投影。自选与持仓只留在个人网站，浏览器采样不能作标准分钟线。

12 月 29 日 23:10 更新。第 47 组的[宏观流动性收盘摘要](MCP_V35_LIQUIDITY.md)已按个人双端授权启用。复用站内计算和现有 SSH 读取固定日期范围，未增加 Web 路由。两端实测一致，不能从缺少定盘配对推断压力方向。

12 月 29 日 22:37 更新。[宏观流动性首批](MCP_V35_LIQUIDITY.md)复用 /api/macro/panel 和原同步，在网站第 47 组增加同批定盘分层、融资与成交广度对照，未新增路由或双端权限。盘中估算仍关闭。

12 月 29 日 16:53 更新。[个人盯盘细分题材和报告中心](REPORT_CENTER_THEMES_20261229.md)已部署。03、04、22 的个人网页能力已更新，新增 MCP 题材与明细仍关闭，未把报告转为可向外传送的工具。下方同日候选记录为发布前状态。

12 月 29 日午后，个人看板候选增加市场、行业、题材涨平跌分布、同样本广度变化及行业广度差。沿用原快照及研究范围，未新增路由或采集。两端候选已有题材上涨家数、有效分母和同窗占比变化。本次新增整组行业对照、平盘和下跌数仅在个人网站返回，不能从上涨数反推下跌数。分享页和双端接口未扩围。

12 月 29 日，[细分题材候选](MCP_THEME_FOCUS.md)对应 03、04、22。复用已登记的主站看板和现有鉴权研究 GET，原入口不变。网站本机与两端隔离合成测试，未部署、未启用。只读既有 L1、交易日历、同周映射和经日线核准的 v45。窗口仅用现有扫描线程内存，禁用盘中资金。

12 月 27 日，[V3.3 收盘诊断](MCP_V33_V34_RELEASE.md)已启用，站内十股最新完整收盘核验通过。两端服务均保留原 16 项并新增 research_candidates。V3.4 代码部署但未开放，盘口和连续采样不计入可用覆盖。市场历史 1430 桶与主线在站内返回有效分区，其他时段及独立对话另验。

12 月 26 日补充 [V3.3 / V3.4 候选能力](MCP_V33_V34_RELEASE.md)。指定池多策略、筹码 20 日变化和结构证据已做历史回放。五档、同样本 5/15/30 分钟路径、市场涨跌分布和指定池雷达已做本地测试。两项均默认关闭，不能计入线上覆盖。原有查询按当次返回核准，分时成交额历史仍需独立复核。

12 月 26 日晚，V3.1 / V3.2 [修订五件生产回执](MCP_V3_RESEARCH.md)取代下方预检状态。七项真实接口与同源结果匹配。research_sectors 提供行业与概念的日频路径和多窗统计。research_market_history 提供市场同桶、分层情绪和可选主线。research_price_history 提供个股前复权、指数与基金的对应基准。缺失基金自身、分钟标准线及连续逐笔证据时分别披露。原生新进程、插件及两端实答按[覆盖矩阵](MCP_V2_COVERAGE.md)记录。

12 月 26 日 19:09，修订五件已通过最新分区站内隔离试算。原单股前复权与成分读取阻塞已修复。概念广度按三份同周映射顺序补齐缺名，只用一份成员集，并分列披露家数、匹配量和均线有效样本。主线优先复用网站宽表。没有生产写入或开关变更。部署和两端实答状态见 [覆盖矩阵](MCP_V2_COVERAGE.md)。

12 月 26 日新增本地候选 research_sectors、research_market_history、research_price_history。站内单一增量路由单独扫描。保留已上线指定池，新增部分待批。核对窗口覆盖、日期、未闭合周期及基金自身缺口，见 [V3 实测](MCP_V3_RESEARCH.md)。

12 月 23 日晚更新。指定名单股票池已部署，入口为 screen_v45 的 symbols 参数。网站鉴权 GET 单独扫描，不并入原 251 条业务路由。已验证真实分区的 42、50、100 项筛选、无条件比较及 Mac 跨页回读。两端证据分列于[覆盖矩阵](MCP_V2_COVERAGE.md)。三组 ETF 跟踪指数仍为内部历史回放。

2026 年 12 月 23 日 23:02 更新。两端获准的串行读取已取消 Mac 固定计次，保留网站接口组节奏。既有三项组合按独立权限按需联查，ETF 批查独立比较。见[运行边界和内部研究进度](MCP_V3_RESEARCH.md)。以下历史阶段状态以最新回执为准。

## 12 月 23 日 22:01 双端开关与核验

V2 八文件站内版与配套 Mac 服务已生效。以[57 组覆盖矩阵](MCP_V2_COVERAGE.md)分别记录原生读取、插件发现与新对话验收。新增六个工具已通过原生 STDIO 的同日真实查询。时效与许可按请求再次检查，行业榜、尾盘双时点、概念日频、分期大单资金分开分析。旧版目录不适合作为今天的授权清单。

12 月 23 日收盘后批准八文件扩展与配套 Mac 版，单股筹码及大单汇总分别核验放行。20:19 八件版上线，20:22 六项查询与十二个受控子项通过站内收盘核验。见[生产回执](MCP_V2_RELEASE.md)和[双端入口状态](MCP_V2_COVERAGE.md)。站内通过与对话实答分开记录。5 个收盘主题共用一次按需查询。新增八项产品要求见[联合投研计划](WEBSITE_FEATURE_BACKLOG_20261221.md)，V2 上线和实际验收后再按该表推进。

12 月 23 日午后增量见[覆盖矩阵](MCP_V2_COVERAGE.md)和[两套互斥清单](MCP_V2_RELEASE.md)。13、18、26、34 新增收盘统计候选。10、28、33、41、43、44、47 已有受限输入的离线验证。分钟行情、盘中轮动、个股融资、宏观、新闻风险、其他策略或因子历史均没有随之上线。站内缓存名和分区时间不能独立证明外部入口可用。

12 月 23 日午间普通 ChatGPT 和新建 Codex 问答已交叉核对前五筛选与一只股票日线。原生 STDIO 证据单列。新五项见[独立开关和场景](MCP_V2_RELEASE.md)，午间尚未部署或启用。

当前接入与验收以 [V2 双端覆盖明细](MCP_V2_COVERAGE.md) 为准。此处保留历史 57 组、路由与预设的核对基准。

## 12 月 23 日只读会话验收

两端金融工具和数据范围保持不变。[只读会话](MCP_REAL_MAC_SERVICE.md)仅合并 Mac 身份验证。每个接收方独立核准工具与字段，查询跨越失效点则不返回数据。查询工具清单无须验证。

- 11:19 切换本机常驻副本。检查新版插件服务清单与新启动的 Codex STDIO，均为 7 项，均含新版指引。已打开的 Codex 对话实测旧本机目录仍只有 2 项，不作新版验收。重新加载本地 MCP 连接，普通 ChatGPT 仅在显示旧说明时刷新既有 AStock Real。
- 11:21 系统等待原钥匙串访问超时，服务保护性暂停。此时无有效会话。未取得受保护的真实结果，不计为两端连续验收通过。

## 12 月 22 日收盘后的验收

[网站六件研究版](MCP_BATCH2_PLAN_20261221.md)和[个人使用范围](MCP_DATA_AUTHORIZATION_MATRIX_20261221.md)已更新。两种运行入口分别注册六项金融工具，另有本地目录或规则。已打开的客户端可能仍缓存旧清单。真实问答以实际返回为准。

- 15:24:28 全新桌面 Codex 对话经连接的 AStock Real 插件得到当天收盘广度并解释下跌占比，指出缺少指数权重，不能推断对指数的拉动。旧本地进程只有目录和单股，未计作本地 STDIO 组合验收。新 STDIO 进程七项发现与目录一致，独立行业调用等待本人确认超时，未自动重试。
- 15:26:38 用户在普通 ChatGPT 新对话确认收盘广度、分母与网站一致。两次初验均未拿到行业和资金，回答不足。增加可独立撤销的 overview_context，确认复盘时由同一个工具读取两个站内结果，分别校验后对照。不额外请求模型。
- 12 月 21 日上一完整收盘，在站内隔离进程将单股日周月趋势、筹码成本、一至二十日资金与行业归档对照。只返回一致性标志。日线两条均线与 v45 对齐，筹码字段与另一份缓存、资金净额与独立复算一致。优化后同一只股票耗时从 7.38 秒到 1.08 秒，单次结果不代表并发性能。未将该模块发布为在线能力。

## 此前分时核验记录

**12 月 22 日下午，切换前状态**　Codex 单股同次快照支持开盘缺口、开盘后涨跌、振幅、日高回撤、区间位置。普通 ChatGPT 仍仅有原收盘核验和规则说明。两个入口在候选代码中共用问答指引、网站取数与结果筛选，新增金融输出未启用。按下方 57 项的业务范围计，新增实用户场景仍待全新对话验收。参阅[可直接提问的例子](../mcp_server/README.md)和[接收方范围](MCP_DATA_AUTHORIZATION_MATRIX_20261221.md)。

12 月 22 日北京时间 14:37 的现网站内鉴权只读对照显示全推处于下午连续交易。采样时全推更新时间距核对约 0.95 秒，纳入广度的最新报价距核对约 1.1 秒。样本非全覆盖，涨跌平、分母、占比及排除统计一致。筛选取到 12 月 21 日完整 v45 分区，与日线日期匹配，文件修改时刻为 19:27:55。14:42:31 的单股快照在新 Codex MCP 进程中复算五项价格比较一致。另在网站内对一只股票核对昨收、上一交易日 MA20 和盘中观察的关联与计算。旧报价接口无法证明这只股票的逐股来源，不能据此推断全市场候选联动已通过。

两端合成输入覆盖“看大盘、比较行业资金、筛选、比较报价”的组合过程。14:55 在当前 Codex 对话中用原单股通路进行了真实分析示范。对话模型对照昨收、开盘和价格区间，说明时点局限，不记录价格或个股表现。真实普通 ChatGPT 与全新桌面 Codex 的自然语言综合投研仍未验收。当前缺口包括股价来源、概念成员时点、盘中资金覆盖、ETF 实测、板块内筛选和技术指标历史，均单列处理。

每个研究场景记录两项独立结果。数据部分核对代码、来源、时间、交易日、单位、复权、覆盖、分母和独立复算。模型部分核对是否回答原问题、解释可复核的比较、指出冲突和证据缺口、给出可观察的失效条件。缺数据准确拒答可通过安全检查，不算完成该研究场景。仅有数字或预设标签不得标为已完成分析。

**12 月 22 日研究功能增量**　普通 ChatGPT 的两项既有调用已由本人确认。以下为独立进程的真实缓存核对，尚无新增用户可用工具。站内、许可和插件的分项判断见[授权矩阵](MCP_DATA_AUTHORIZATION_MATRIX_20261221.md)。

| 对应原能力 | 2026-12-21 收盘数据的实际核对 | 普通 ChatGPT 验收问题 |
|---|---|---|
| 市场 | 三类家数与上涨比例一致，盘前按交易日取上一收盘，不混作实时 | 最近一次收盘上涨多还是下跌多，净上涨多少家，分母是什么？ |
| 行业、概念 | 行业最强与最弱五组按等权、样本数与独立排序对照。概念表晚于快照，缺当时成员证明 | 强弱行业各有哪些，涨幅靠前的行业内部是否普涨？概念样本可用吗？ |
| 资金 | 同成员尾盘双时点估算变化正负榜复算一致。不得把净额增量当作真实机构申赎 | 哪些行业尾盘主动净额估算增加或减少，能据此判断连续轮动吗？ |
| 行情及盘中联动 | 沿用批量报价，增加昨收和涨幅一致性检查。ETF 与当日相对 MA20 变化需连续交易实测 | 比较指定股票与获准 ETF 的价格、涨跌和数据时刻，标出缺失项 |
| 策略 | RPS120 达到 70 且站上 MA20 的命中数与候选前五顺序一致。未传出代码 | 昨日有哪些候选符合这两个条件？今天谁跌破昨日 MA20？ |
| 单股日线 | 一只 A 股十日开高低收、65 日初始化的均线、MACD、BOLL、KDJ 独立复算通过。周月、分钟、ETF 历史未发布 | 该股票日线均线、动量与波动带是否支持同一方向，复权与时间窗口有何限制？ |

每条都须在全新普通 ChatGPT 对话收到已许可的实际结果，逐条核对同帧或同分区日期、时间、分母、排序、单位、风险和缺口。当前七类问题均未通过该外部验收。原网站矩阵按在产版本统计。

**12 月 22 日第二批**　[四件已部署](MCP_BATCH2_PLAN_20261221.md)，其中 03 增加站内收盘分支，08 只启用站内全市场计数。04–07 代码在产，开关关闭。Mac 运行副本已注册最近收盘核验与六条网站规则说明。普通 ChatGPT 的刷新与新会话结果单列于[现场记录](CHATGPT_DESKTOP_MCP_20261221.md)。完整投研场景仍为 0/8。

**18:38 普通 ChatGPT**　AStock Real 已连接，`get_market_overview` 仅核验模式通过本人确认及实站日期、三项时间对照。首次未选插件时自动调用后未确认，重试明确点名插件后成功。尚未交付涨跌家数、比例或市场强弱。该项不计为 03 数字能力上线，也不计入八项真实金融分析场景。Codex 本机既有能力不变。

**18:22 通道核验**　普通 ChatGPT 的[统一真实隧道 astock-real](CHATGPT_DESKTOP_MCP_20261221.md)已创建。原 Key 的 Read 与 Use 已通过，测试只挂零工具进程，未创建真实插件。首项 03 及后续 04–09 共用这条隧道，仍逐项确认许可和可用性。没有新增可供用户调用的真实工具或真实验收通过项。

**18:09 状态**　03 网站实时广度已部署，盘后归档为单独候选。实档只在服务器内核样，已通过日期和交叉计数校验。归档含混源可能且无法证明逐股时效。Mac 本人认证独立测试及合成归档 STDIO 通过，普通 ChatGPT 未获真实调用能力。04–09 各项进度与动态开关边界详见[集中发布表](MCP_BATCH2_PLAN_20261221.md)。外部可用工具数与真实场景验收数不变。

## 全网站金融功能覆盖矩阵与路线图

按 57 项网站业务问题跟踪。单股、收盘广度已有用户对话证据。行业、批量、ETF、筛选、日线等分场景验收。工具、站内路由和用户场景分别统计，不以某一项成功代表整行或八项全部通过。

发布前核对 main.py、share.py、guba_audit/router.py，按方法和路径枚举 251 条业务路由（201 GET、50 POST），均已归入下表。静态资源和框架文档另计。独立路由模块另有六个已部署的鉴权 GET，/api/mcp/ 下的 status、market、research、quotes、screen 与 technical。相同路径可支持多个场景。未逐一在生产调用。已开发待部署指本地候选，另有许可和验收条件。尚未开发包括只有算法或预览的项目。授权阻塞指优先厘清数据许可。待核表示第三方传输许可仍需核实。幕指幕数据，T 指 TuShare。除明确写 POST 外均为 GET。写接口只用于定位能力。

03–09 为 V1 路线，交付批次见发布记录。market 对应 get_market_overview，research 对应 get_sector_rankings，quotes 对应 get_batch_quotes，screen 对应 screen_cached_stocks。concept 与 etf 为额外范围。第二批补滚动、详细行情、多周期技术、筹码及风险。第三批接入其余可用策略、归因、财务、宏观和完整复盘。分钟数据独立验证后接入。各批次遵循[时效与发布验收](MCP_P0_DEPLOY_PLAN_20261221.md)及[来源授权矩阵](MCP_DATA_AUTHORIZATION_MATRIX_20261221.md)。普通 ChatGPT 已于 17:09 完成[独立 MOCK 验收](CHATGPT_DESKTOP_MCP_20261221.md)，两种模拟工具共五次调用，含空白新对话自动选择。真实接入和八项真实验收进度不变。[仅广度的 ChatGPT 入口](MCP_P0_DEPLOY_PLAN_20261221.md#market-only)已在本地使用合成内存快照验证，Mac 入口默认关闭。网站内部路由已发布，盘后缺样本保护已核，盘中恢复和同样本核验待完成。

| 功能 | 实际状态及许可 | 网站入口 | 来源、缓存或模块 | 接入方案 | 自然语言验收要点 |
|---|---|---|---|---|---|
| 01 单股快照 | 已开放 · 原范围 | `/api/realtime/raw` | 幕 L1 或新浪兜底，Web 内存 | 现有 get_real_stock_snapshot 单代码，复核逐股源及转传边界 | 查询单股时返回行情时刻及陈旧标记 |
| 02 原始批量接口 | 原始批量隔离 · 改走 06 | `/api/realtime/raw` | 同一接口支持多代码 | 原始快照保留单股，批量仅走 quotes | 两只证券应明确当前限制 |
| 03 市场概览与广度 | 收盘广度通过 · 连续交易待实测 | `/api/realtime/board` `/realtime` | 幕，MarketSnapshot | 区分连续交易与盘后。复盘可同时比较行业参与度 | 涨跌平之和等于入样数，剔除项另计，空样本不报涨跌比例 |
| 04 行业强度及主动资金 | 已启用 · 盘中资金关闭 | `/api/realtime/board` | 幕＋T 申万，realtime_fund | 盘中行业等权，收盘按同名行业比较尾盘净额估算变化和内部分化 | 前五行业有样本数，资金缺榜不按零 |
| 05 概念强度及主动资金 | 已部署关闭 · 成分日期及重复问题 | `/api/realtime/board` | 幕＋T 同花顺成员缓存 | 区分成分有效日，按股票去重后重新核对范围 | 缺映射时不生成题材榜 |
| 06 批量股票行情 | 已启用 · 连续交易待验 | `/api/realtime/raw` | 幕，Web 内存 | quotes 单次最多八只，检查各自时间 | 验证正常、缺失及过期混合批次 |
| 07 ETF 快照 | 已启用 · 连续交易待验 | `/api/realtime/raw` | 幕，逐只核快照覆盖 | 仅白名单三只，缺失逐项标出 | 基金与指数区分，逐只核品种 |
| 08 全市场收盘因子筛选 | 已启用 · 分区就绪后验收 | `/screener` POST `/api/screen` | T，screener v45 | 六条件交集，计数、前五与前收盘 MA20 的盘中观察分开 | 前一交易日 RPS 与 MA 条件交集 |
| 09 行业及概念内筛选 | 未上线 · 不支持板块内筛选 | POST `/api/screen` | T 行业及概念缓存 | screen 限定行业，概念另需 concept | 只返回指定范围内符合条件的代码 |
| 10 滚动资金与广度 | 尚未开发 · 待核 | `/api/realtime/board` | realtime_hub 内存双队列 | 已有本地序列算法，补帧来源和断档后再接 | 区分净额为正与持续增加 |
| 11 竞价、盘口与异动 | 尚未开发 · 待核 | `/api/realtime/board` | 幕，realtime_fund 和 realtime_scan | 拆竞价、五档、内外盘、量比及急拉事件，去自选 | 竞价虚拟价格不得作成交价 |
| 12 尾盘回放 | 部分开放 · 仅限汇总 | `/api/realtime/replay` | tail_archive | 按最近有效收盘限定输出，仅统计与行业双时点 | 收盘后复看当日最后有效帧 |
| 13 指数与多周期走势 | 授权阻塞 · 待核 | `/api/index-kline` | 新浪＋T，index_board | 分离实时源和日线缓存，标注未收盘 | 指数周线不能混入基金价格 |
| 14 市场情绪与体检 | 尚未开发 · 待核 | `/api/market/overview` `/api/sentiment` `/overview` `/sentiment` | market_sentiment、market_overview 日线缓存 | 拆历史强弱、轮动与成交序列 | 解释涨跌与量能是否背离 |
| 15 冰点及风格雷达 | 尚未开发 · 待核 | `/api/market/ice-radar` `/api/market/radar` `/api/market/style-radar` | ice_radar、style_radar、market_radar | 读取最后快照，隔离后台扫描 | 冷启动返回缺口且不开线程 |
| 16 盘后资金脉冲 | 授权阻塞 · 待核 | `/api/market/fund-pulse` | T，market_fund | 只读盘后分档流量，标实际日期 | 解释与 L1 估算的差异 |
| 17 行业资金与持续性 | 尚未开发 · 待核 | `/api/industry` `/api/industry/detail` `/api/industry/persistent` `/api/industry/persistent-detail` `/industry` | T，industry_flow、industry_detail | 按日限行业数，分离研判和成员查询 | 跟踪行业五日净流入和覆盖 |
| 18 概念资金与切换 | 尚未开发 · 待核 | `/api/concept` `/api/concept/detail` `/api/concept/persistent` `/api/concept/persistent-detail` `/api/concept/switch-radar` `/api/concept/theme-map` `/concept` | T，concept_flow、concept_detail | 拆持续性、题材映射和切换，禁止联网补全 | 对比两个题材近五日资金变化 |
| 19 板块诊断及结构 | 尚未开发 · 待核 | `/api/diagnosis` `/api/diagnosis/sector-fund-series` `/api/diagnosis/sector-leaders` `/api/diagnosis/structure-radar` `/diagnosis` | sector_diagnosis、market_structure | 读取诊断及领涨、资金序列 | 比较龙头与板块强度 |
| 20 板块多周期 | 尚未开发 · 待核 | `/api/diagnosis/sector-mtf` `/api/diagnosis/sector-mtf-kline` `/api/sector-trend` `/sector-trend` | sector_mtf、sector_trend | 缓存重采样和趋势阶段 | 行业日周冲突有明确周期 |
| 21 板块强度广度热度 | 尚未开发 · 待核 | `/api/sector/breadth` `/api/sector/heat` `/api/sector/radar` `/api/sector/strength` `/api/sectorscope` `/sectorscope` | sector_scope、sector_radar、sector_strength | 拆日线广度、热度和排名，排除关注标记 | 板块上涨占比与样本日一致 |
| 22 主线与生命周期 | 尚未开发 · 待核 | `/api/diagnosis/theme-lifecycle` `/api/mainline` `/api/mainline-board` `/mainline` | mainline、theme_lifecycle | 复用既有主线分数和生命周期结果 | 举证主线切换及失效日 |
| 23 题材与产业链 | 授权阻塞 · 待核 | `/api/chain` `/api/chain/levels` `/api/theme/detail` `/api/theme/list` `/chain` `/llm` | theme_llm、tech_chain | 仅读已有主题关系和上下游映射，不触发生成 | 查询行业链位置且无新模型费用 |
| 24 涨停及连板 | 尚未开发 · 待核 | `/api/demons` `/api/demons/live` `/api/limitup` `/demons` `/limitup` | T，limitup_review、demon_profile | 分离历史连板与实时强度 | 核对连板天数及停牌缺口 |
| 25 资金一致性 | 尚未开发 · 待核 | `/api/fund-alignment` `/fundalign` | fund_alignment | 按原窗口比较渠道并保留冲突 | 解释资金分歧 |
| 26 龙虎榜 | 授权阻塞 · 待核 | `/api/lhb/inst` `/api/lhb/review` `/api/lhb/seats` `/lhb` | T，lhb_inst、lhb_seats、lhb_review | 按日期聚合机构与席位，删除私人笔记 | 区分上榜原因与净买入 |
| 27 人气与活跃度 | 授权阻塞 · 待核 | `/api/hot-reversal` `/api/hotrank/universe` `/api/market/concept` `/api/market/hot` `/hotpicks` | 第三方热榜，activity_rank、hot_reversal | 仅读已有排名快照，核实转载范围 | 热度回升与价格趋势分开 |
| 28 市场新闻与日历 | 授权阻塞 · 待核 | `/api/market/calendar` `/api/market/news` `/market` | 新闻源、经济日历，market_extras | 按许可返回事件索引及时间，禁止正文整批外传 | 核对消息发布时间 |
| 29 股票画像及日周月技术 | 日线已启用 · 周月站内核对 | `/api/stock/profile` `/stock` | T，stock_profile、mcp_p1_local | 单股十日未复权日 K，指标使用 65 个交易日，日周月联动尚未发布 | 比对 MA、MACD、BOLL、KDJ |
| 30 ETF 日周月指标 | 授权阻塞 · 待核 | 跨模块 | mcp_p1_local 仅注入日线 | 核实基金日线来源和调整方式 | 创业板与科创50 ETF 多周期对照 |
| 31 趋势阶段与关键位 | 尚未开发 · 待核 | `/api/stock/profile` `/api/trend-stage` `/trend` | trend_stage、key_levels | 提取可重复计算的支撑压力和失效条件 | 回踩候选需前收盘和当前价格双时点 |
| 32 筹码及成本 | 站内已核对 · 未发布 | `/api/chips` `/api/chips/industries` `/api/stock/chipcost` `/chips` | T，chip_board、chip_cost | 核对成本分位与获利盘，不能据此识别机构 | 解释成本区所用日期与单位 |
| 33 个股日资金及两融 | 资金站内核对 · 两融未接 | `/api/stock/fund` `/api/stock/margin` | T，moneyflow、margin_watch | 单股大单加超大单一、五、二十日估算与上个五日比较 | 两融滞后单独披露 |
| 34 公司财务与经营 | 授权阻塞 · 待核 | `/api/stock/company` `/api/stock/financials` | T，company_profile、fundamentals | 按披露日提取财务、主营和业绩 | 跨期比较杜绝未来信息 |
| 35 监管与风险 | 尚未开发 · 待核 | `/api/stock/alert` `/api/stock/regulatory` | reg_risk、news_guard | 隔离联网和付费推理，仅返回有依据的风险事件 | 解释监管观察窗口 |
| 36 研报与分析师 | 授权阻塞 · 待核 | `/analysts` `/api/analyst/picks` `/api/analysts` `/api/research` `/api/stock/analyst` `/api/stock/research` `/research` | T、第三方研报，analysts | 先核转载许可，限索引和汇总 | 按覆盖机构与时间比较预期 |
| 37 股性学习 | 尚未开发 · 待核 | `/api/learn` `/api/learn/industries` `/api/learn/live` `/learn` | stock_learn | 缓存历史统计与实时对照分列 | 分行业说明有效样本 |
| 38 高级条件及预设 | 尚未开发 · 待核 | `/screener` POST `/api/screen` | screener 因子库及模板预设 | 冻结条件版本，复用条件函数，拆实时覆盖和保存历史 | 逐个对照网站相同日期及阈值 |
| 39 选股池与催化 | 尚未开发 · 待核 | `/api/bull/ambush` `/api/bull/catalysts` `/api/stockpool` `/bull` `/stockpool` | stock_pool、bull_hunter | 仅读已落库策略命中和风险标记 | 解释候选来自哪条策略 |
| 40 埋伏与盘中跟踪 | 尚未开发 · 待核 | `/ambush` `/api/ambush` `/api/ambush/live` `/api/ambush/stocks` | ambush_board、ambush_live | 拆行业、股票及盘中确认 | 区分前日入池与盘中表现 |
| 41 共振与 LPS | 尚未开发 · 待核 | `/api/lps-screen` `/api/resonance` `/lps` `/resonance` | resonance、lps_screen | 输出维度命中和结构失效条件 | 复核各维度贡献 |
| 42 做 T 候选 | 尚未开发 · 待核 | `/api/tstock` `/tstock` | t_screener | 只读预计算结果，排除持仓 | 按流动性和波动条件筛选 |
| 43 分钟行情与精细技术 | 授权阻塞 · 待核 | `/api/tcoach/minute` | 新浪、minute_store、幕原生权限未证 | 隔离私人采样库，核实标准分钟 OHLC | 核 1、3、5、15、30、60 分钟分桶 |
| 44 因子及池评估 | 尚未开发 · 待核 | `/api/factor-efficacy` `/api/pool/eval` | backtest.factor_efficacy、pool_eval | 仅读既有样本外评估 | 列样本量、基准和失败期 |
| 45 回测与策略探索 | 尚未开发 · 待核 | `/backtest` POST `/api/backtest/scout` POST `/api/backtest/sector` POST `/api/backtest/stock` | backtest.engine、sector_backtest、strategy_scout | 只读已算匿名摘要，隔离原 POST 和重算 | 核对费用、未来函数、回撤 |
| 46 策略绩效与追踪 | 尚未开发 · 待核 | `/api/strategy` `/api/tracking` `/strategy` `/tracking` | analyzer、db | 仅匿名策略级聚合，屏蔽账户及交易明细 | 区别实盘记录和回测区间 |
| 47 宏观及领先指标 | 授权阻塞 · 待核 | `/api/fedwatch` `/api/leadind/panel` `/api/macro/breakdown` `/api/macro/panel` `/leadind` `/macro` | macro.store、compute、fed_watch、leadind | 按供应商和发布日期分层，仅读缓存 | 解释最新可得读数与修订 |
| 48 海外地图与期货 | 授权阻塞 · 待核 | `/api/asiamap` `/api/asiamap/live` `/api/usmap` `/api/usmap/futures` `/asiamap` `/usmap` | us_map、asia_map、us_futures | 核海外源及延迟，分交易所时区 | 跨日对比有明确交易日 |
| 49 既有报告与复盘 | 尚未开发 · 待核 | `/` `/report/{name}` | 报告文件、历史归档 | 白名单提取去隐私摘要，禁止任意文件读取 | 分清报告生成时点和行情时点 |
| 50 综合投研与复盘 | 部分接入 · 联合分析验收中 | 跨模块 | 以上多源交集 | 按市场、板块、筛选、行情、技术组合，保留缺口 | 新会话能说明观察理由、风险与失效条件 |
| 51 认证及分享 | 不适合开放 · 隔离 | `/login` `/logout` `/s/{token}` `/s/{token}/api/board` `/s/{token}/api/feed` `/s/{token}/api/index-kline` `/s/{token}/api/market/fund-pulse` POST `/login` POST `/s/{token}/login` | auth_session、share | 保持分享入口隔离 | 不可取得 Cookie 或分享凭据 |
| 52 手工任务与推送 | 不适合开放 · 隔离 | `/api/hotrank/activity/refresh` `/api/hotrank/detail-script` `/api/market/hot/sync-script` `/generate` POST `/api/generate/{session}` POST `/api/generate_selection` POST `/api/hotrank/history/ingest` POST `/api/market/hot/ingest` POST `/api/realtime/scan` | 调度、采集及通知 | 不注册任务触发器 | 只读询问不唤醒任务 |
| 53 交易与个人信息 | 不适合开放 · 隔离 | `/api/diary/ai` `/api/diary/export` `/api/diary/list` `/api/hold/decide_one` `/api/hold/decisions` `/api/journal/ai` `/api/journal/export` `/api/journal/insight` `/api/journal/list` `/api/journal/quote` `/api/plan/export` `/api/plan/list` `/api/plan/qmt-script` `/api/portfolio` `/api/portfolio/list` `/api/portfolio/signals` `/api/swing` `/api/tcoach` `/api/watch-battlemap` `/api/watch-levels` `/api/watch/quotes` `/diary` `/diary/img/{name}` `/hold` `/journal` `/plan` `/portfolio` `/swing` `/tcoach` POST `/api/diary/delete` POST `/api/diary/image` POST `/api/diary/image/delete` POST `/api/diary/import` POST `/api/diary/save` POST `/api/journal/add` POST `/api/journal/delete` POST `/api/journal/import` POST `/api/journal/settings` POST `/api/journal/update` POST `/api/plan/add` POST `/api/plan/remove` POST `/api/plan/update` POST `/api/portfolio/add` POST `/api/portfolio/remove` POST `/api/portfolio/update` POST `/api/swing/add` POST `/api/swing/del` | 个人库、附件、自选和计划 | 屏蔽读取与写入，通用算法单独审查 | 查询板块无个人名单 |
| 54 训练及个人认知 | 不适合开放 · 隔离 | `/api/cognition/history` `/api/cognition/snapshot` `/api/insight/card` `/api/insight/quiz` `/api/tplus/new` `/api/train/ai` `/api/train/new` `/api/train/stats` `/cognition` `/insight` `/perception` `/tplus` POST `/api/cognition/review` POST `/api/cognition/save` POST `/api/insight/discuss` POST `/api/insight/grade` POST `/api/tplus/settle` POST `/api/train/answer` | 训练、打分、记录 | 关闭会话和答题接口 | 不启动训练或保存答题 |
| 55 历史、保存与删除 | 不适合开放 · 隔离 | `/api/backtest/history` `/api/backtest/history/get` `/api/screen/history` `/api/stock/360/get` `/api/stock/360/history` `/api/strategy/list` POST `/api/backtest/history/delete` POST `/api/backtest/scout/note` POST `/api/lhb/review/note` POST `/api/stock/360/delete` POST `/api/stock/360/save` POST `/api/strategy/delete` POST `/api/strategy/save` | 策略、报告和个人历史 | 屏蔽原始历史及修改入口 | 不产生历史记录 |
| 56 模型推理及对话 | 不适合开放 · 隔离 | `/api/chat/session/{sid}` `/api/chat/session/{sid}/stream` `/api/chat/sessions` `/api/diagnosis/sector-mtf-ai` `/api/leadind/ai` `/api/mainline-board-ai` `/api/usmap/ai` `/chat` POST `/api/backtest/brief` POST `/api/chat/session` POST `/api/chat/session/{sid}/delete` POST `/api/chat/stream` POST `/api/chips/ai` POST `/api/macro/explain` POST `/api/stock/verdict` | LLMClient 和对话记录 | 不暴露触发推理或私聊端点 | 无新增模型调用 |
| 57 股吧审计 | 不适合开放 · 隔离 | `/guba-audit` `/guba-audit/{run_id}` `/guba-audit/{run_id}.json` POST `/guba-audit/run` | guba_audit，外部身份和内容 | 隔离任务和个人原始资料 | 不可访问个人审计结果 |

### 选股能力细目

网站筛选器有 16 组、187 个不同条件键和 78 个自定义字段。V1 已配置六个 AND 条件，其余条件与自定义算子待开发。v45 表示缓存格式。

| 组别 | 网站条件数 | V1 候选键 | 其余条件的验收 |
|---|---|---|---|
| 估值与市值 | 7 | 无 | 同日同范围核对命中集合、缺失列及单位 |
| 🐂 牛股画像·基本面质量（据《估值实战》文档·均为最新财报口径·季度滞后） | 15 | 无 | 同日同范围核对命中集合、缺失列及单位 |
| 量能与活跃度 | 6 | 无 | 同日同范围核对命中集合、缺失列及单位 |
| 趋势与均线 | 24 | above_ma20, ma_bull_full, ma20_up, rps50_ge70, rps120_ge70, sector_strong | 同日同范围核对命中集合、缺失列及单位 |
| 技术与资金 | 23 | 无 | 同日同范围核对命中集合、缺失列及单位 |
| 🐌 慢牛吸筹（多日·主力悄悄进） | 14 | 无 | 同日同范围核对命中集合、缺失列及单位 |
| 🔥 妖股/情绪启动（连板基因+启动+排雷） | 26 | 无 | 同日同范围核对命中集合、缺失列及单位 |
| 📈 业绩催化（二季度中报预告·7-8月旺季） | 4 | 无 | 同日同范围核对命中集合、缺失列及单位 |
| 💎 强势龙头·超跌低吸（错杀的好票） | 6 | 无 | 同日同范围核对命中集合、缺失列及单位 |
| 情绪与人气 | 3 | 无 | 同日同范围核对命中集合、缺失列及单位 |
| 🔥 人气反转（活跃度洗盘反转·服务器自算·零本地） | 5 | 无 | 同日同范围核对命中集合、缺失列及单位 |
| 🎯 确定性维度（多信号共振·独立正交·越多越确定） | 5 | 无 | 同日同范围核对命中集合、缺失列及单位 |
| 🌊 资金暗流·吸筹埋伏（资金进+价没涨·资金领先价格·对标吴川） | 5 | 无 | 同日同范围核对命中集合、缺失列及单位 |
| 🎼 威科夫·量价结构（OBV吸筹/背离·蓄势·阶段·仅OHLCV可算） | 11 | 无 | 同日同范围核对命中集合、缺失列及单位 |
| 📍 价格位置·横盘形态（⚠️看图筛选用·回测无超额·不构成信号） | 14 | 无 | 同日同范围核对命中集合、缺失列及单位 |
| K线形态/量价 | 19 | 无 | 同日同范围核对命中集合、缺失列及单位 |

选股池内置策略 主升突破、资金回调低吸、资金跟随、反转低吸、主题选股 均待开发。仅读取落库结果，用同日网站的策略命中、降级理由和风险条件验收。

下列预设先提取模板条件与参数版本，再复用无写入的条件函数。保留策略失效记录。

| 预设键 | 网站名称 | 状态 | 验收 |
|---|---|---|---|
| accum | 慢牛吸筹 | 尚未开发 | 复核同日条件、排序与空结果 |
| demon | 🔥 妖股启动 | 尚未开发 | 复核同日条件、排序与空结果 |
| dip | 💎 强势龙头·超跌低吸 | 尚未开发 | 复核同日条件、排序与空结果 |
| earn | 📈 二季度业绩预增 | 尚未开发 | 复核同日条件、排序与空结果 |
| break5 | 🔄 破五反五·放量真反抽 | 尚未开发 | 复核同日条件、排序与空结果 |
| ma20life | 🛡️ 机构生命线·稳站20日线 | 尚未开发 | 复核同日条件、排序与空结果 |
| repeat | 💰 资金反复吸筹·潜伏 | 尚未开发 | 复核同日条件、排序与空结果 |
| hotrev | 🔥 人气反转埋伏 | 尚未开发 | 复核同日条件、排序与空结果 |
| reso | 🎯 多维共振·高确定性 | 尚未开发 | 复核同日条件、排序与空结果 |
| flow | 🌊 资金暗流·吸筹埋伏 | 尚未开发 | 复核同日条件、排序与空结果 |
| wyckoff | 🎼 威科夫·吸筹蓄势 | 尚未开发 | 复核同日条件、排序与空结果 |
| mainrise | 🚀 强势主升浪·趋势确立 | 尚未开发 | 复核同日条件、排序与空结果 |
| qualfund | 💎 质量资金共振 | 尚未开发 | 复核同日条件、排序与空结果 |
| bottom | 🔍 底部横盘·温和放量 | 尚未开发 | 复核同日条件、排序与空结果 |
| rsidiv | 📉 活跃优质×RSI实时超卖 | 尚未开发 | 复核同日条件、排序与空结果 |
| dryignite | 🤫 缩量横盘→放量点火 | 尚未开发 | 复核同日条件、排序与空结果 |
| firstsurge | 🚦 首次放量启动·1~3根红K内 | 尚未开发 | 复核同日条件、排序与空结果 |
| volburst | ⚡ 量能异动·突然放量还没大涨 | 尚未开发 | 复核同日条件、排序与空结果 |
| surgeon | 🚦 放量启动·已在途中 | 尚未开发 | 复核同日条件、排序与空结果 |
| chipbuild | 🧲 主力建仓·筹码收敛 | 尚未开发 | 复核同日条件、排序与空结果 |
| smallactive | 🎈 小盘活跃+板块景气 | 尚未开发 | 复核同日条件、排序与空结果 |
| yaochip | 🔥 游资妖股·筹码股性版 | 尚未开发 | 复核同日条件、排序与空结果 |
| trendpull | 📉 趋势回调·强势票回踩生命线 | 尚未开发 | 复核同日条件、排序与空结果 |
| mapierce | 🗡 一阳穿多线·震荡后放量全穿 | 尚未开发 | 复核同日条件、排序与空结果 |
| bull | 🐂 牛股画像·基本面质量 | 尚未开发 | 复核同日条件、排序与空结果 |
| growth3y | ⭐ 连续3年高成长 | 尚未开发 | 复核同日条件、排序与空结果 |
| derisk | 🛡 财务排雷体检 | 尚未开发 | 复核同日条件、排序与空结果 |
| gap | 🪂 跳空突破缺口 | 尚未开发 | 复核同日条件、排序与空结果 |
| glue | 🧬 均线粘合蓄能 | 尚未开发 | 复核同日条件、排序与空结果 |
| secross | 🔄 二次金叉启动 | 尚未开发 | 复核同日条件、排序与空结果 |
| yinbao | 🎯 阴线反包洗盘 | 尚未开发 | 复核同日条件、排序与空结果 |

## 长期时效验收

所有金融工具及新增网站功能遵循 [V1 统一时效及故障判定](MCP_P0_DEPLOY_PLAN_20261221.md#统一时效及故障判定)。按获准来源和类别核实交易日或发布时间，盘中临时值与已收盘指标分开，自动识别跨日新分区、同日替换和故障恢复，缺失或已有旧缓存均要明确说明，禁止回源补造。上线后必须以全新桌面 Codex 会话验证，不用 CLI 或旧会话代替。检查网站增量路由和筛选预设时运行 tests/test_mcp_site_coverage.py。

## 八个真实场景的早期设计记录

以下为 14:20 及此前的历史设计。路由和交付范围以本页顶部和最新版发布方案为准。V1 不开放滚动历史、动态回踩和原始资金榜单。GitHub 独立增量方案已获批准。

依据 `MCP_REAL_WORLD_ACCEPTANCE_TASK.md`。状态含义：**线上**为当前真实 MCP 可调用；**本地候选**为代码和 MOCK 测试完成、生产未部署且 REAL Tool 未注册；**缺口**为尚无安全完整数据或授权。每项最终须在全新 Codex 会话自然语言验收，记录工具、来源、交易日和行情时点、覆盖、计算口径、缺失及失效条件。

| 用户场景 / 验收问题 | 现有网站数据与计算 | MCP 工具及生产只读接口 | 当前证据 / 状态 | 发布前置条件与批次 |
| --- | --- | --- | --- | --- |
| 1 今天市场整体强弱 | `MarketSnapshot` 内存、`realtime_fund.sector_board`、广度/成交聚合 | 网站内部 `/api/mcp/market` 已上线，research 仍关闭 | 盘后已验证缺样本时不可用，真实 MCP 仅单股，**未通过** | 真实样本覆盖、量额单位、鉴权/负载、AI 转传许可；第一批 |
| 2 最强五板块 | 申万行业与缓存概念映射、`sector_board` / `concept_flow_ranking` | 候选 `/api/mcp/research` 返回限量强度与资金榜 | 本地 MOCK 通过；概念映射缓存缺失则无概念榜；**未通过** | 真实板块成分及覆盖核对、概念重叠说明；第一批 |
| 3 持续流入与兑现 | Web `_SECTOR_HISTORY` 最多 64 帧约 32 分钟、L1 内外盘估算 | 候选 `/api/mcp/history` 与 `/research` | MOCK 能保留时间点并提示缺口；不代表完整盘中连续性；**未通过** | 真实历史覆盖、重启缺口、估算口径校验；第一批 |
| 4 相对强势个股 | v45 因子表、RPS/涨幅；Web 内存快照 | 本地候选 `P0RealAccess.screen` → `/api/mcp/screen`，随后批量 `/quotes` | 生产现有缓存元数据 20261218、5578 行/189 列；未读生产行；MOCK 测试通过；**未通过** | 缓存时效与字段、全市场覆盖、只读筛选负载、授权；第一批 |
| 5 上升趋势回踩观察 | v45 RPS/MA 与实时价，复用 `_FACTOR_INDEX`/`_apply_condition` | 候选 `/api/mcp/screen?mode=pullback` + `/quotes` + P1 指标 | MOCK 排除过期快照/ST、限定 RPS 和 MA；缺历史指标和风险条件真实校验；**未通过** | 精确口径/复权、停牌/除权、失效条件与风险；第二批 |
| 6 创业板/科创50 ETF 多周期 | Web ETF 快照可能存在；P1 本地 D/W/M 指标计算 | 候选 `/quotes` + P1 K 线/指标（无生产安全 API） | ETF 两代码曾只读看到快照，历史来源/复权/覆盖未证；**未通过** | ETF 可信日线缓存与实际权限、交易时点、指标同源比对；第二批 |
| 7 板块内技术条件筛选 | 缓存概念成分、v45 因子表 | 候选 `/api/mcp/screen` 限条件/行数，P1 指标 | MOCK 可按缓存概念成员和因子过滤；概念缓存缺失返回缺口；**未通过** | 板块映射版本、真实筛选和网站同源比对；第二批 |
| 8 收盘完整复盘 | 广度、板块历史、收盘日线/因子与 P1 | 组合上述安全接口；尚无综合 REAL Tool | 能力未齐，**未通过** | 收盘状态、完整数据覆盖、盘中历史缺口、风险归因；第三批 |

当前线上 `get_real_stock_snapshot` 的单股自然语言链路有历史验证，只满足基础报价，不构成上述八项通过。`get_data_capabilities` 为静态目录。`/api/realtime/raw` 可复用单股；原 `/api/realtime/board` 会混入私人关注并触发外部/冷计算，`/api/screen` 会写选股历史和冷构建，因此综合场景使用窄只读候选接口。分钟 1/3/5/15/30/60 K 线与技术指标单列第四批，须核实幕数据原生分钟权限、历史覆盖、复权和质量；L1 采样不得冒充标准分钟线。筹码、龙虎榜、详细五档以及普通 ChatGPT 真实数据接入仍为独立缺口，不因本地代码存在而开放。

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

## 15:43 本地实战进展

覆盖数字沿用实际线上状态。初版工具表的候选能力按下列增量理解，详细字段及独立开关见 [MCP README](../mcp_server/README.md)。没有新增网站业务路由。六条内置条件已加入本地目录。没有新增已验收的真实投研场景。

| 问题 | 本轮能验证的能力 | 仍缺证据 |
|---|---|---|
| 市场强弱和覆盖 | market 的模拟 STDIO 到内存闭环，计数和分母校验 | 真实授权、盘中同源比对及桌面会话 |
| 行业强弱与资金是否同向 | 价格与资金不同样本，分别排名和标注背离。概念独立 | 分类生效日、量纲、历史逐帧来源，单帧无法确认持续轮动 |
| 何股命中趋势策略 | 六个 AND 条件，分级返回数量、候选原因、明细 | v45 新交易日生成及真实样本验收 |
| 支撑是否失守 | 相对上日已闭合 MA20，剔除不一致昨收、除权标记和混源 | 动态均线、真实逐股验收 |
| 日周月是否冲突 | 复用 stock_profile 重采样、core MA/MACD/KDJ、现有 BOLL、OHLCV，新增闭合周期比较。RPS 来自 v45 | 已有本地股票日线读取能力，ETF 仅注入。无已核原生分钟供应。筹码峰与成本表、龙虎榜未接入 |
| 次日观察 | 能按规则解释确认及失效条件，缺交易日或数据要说明 | 暂无自动生成和持久化观察名单，不自动交易 |
