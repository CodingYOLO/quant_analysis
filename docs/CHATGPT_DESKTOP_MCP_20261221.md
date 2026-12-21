# 普通 ChatGPT 桌面对话与本地 MCP：2026-12-21 核验

## 2026-12-22 第二批 Mac 与 ChatGPT 现场检查

- 已沿用 AStock Real 常驻和本人认证，切换前备份旧启动项。Mac 运行副本名单为 get_market_overview 和 describe_screen_rules，无参数，均为只读。前者支持最近已完成交易日回执，后者只解释规则。操作详见[常驻手册](MCP_REAL_MAC_SERVICE.md)。
- Mac 控制端于 01:06:08 确认在线。01:07:36 记录一次 get_market_overview verified。当前 Codex 会话仍只有旧插件清单。用户随后确认普通 ChatGPT 已成功调用这两个工具，分别只收到归档状态和规则。后续按[实际投研问题](MCP_DATA_CAPABILITY_AUDIT_20261221.md)验收，沿用现有常驻和逐次确认，不做额外本地展示。
- 缺外传依据的广度、资金、行情和筛选数字继续限制。归档回执成功与规则问答均不能代替真实市场分析场景。后文为 12 月 21 日历史记录。

## 19:18 Mac 用户级常驻

当前使用[常驻操作与恢复手册](MCP_REAL_MAC_SERVICE.md)。下文原 10 分钟记录属于前台联调阶段。个人 ChatGPT 仍只返回收盘核验状态和时间。

## 18:38 普通 ChatGPT 已连接 AStock Real

个人 Chrome 的普通 ChatGPT 已创建并连接 AStock Real，使用原 `astock-real` 和钥匙串。网页端选 No authentication，独立 Mac 服务强制执行逐次系统确认。未新建客户端、密钥、隧道或公网入口。本次核验不能证明任意远端请求来自本人，也不代表所有 ChatGPT 客户端都能自动选中插件。

1. 当天收盘归档生成后双击 [start_real.command](../mcp_server/tunnel/start_real.command)。脚本在建立对话连接前，通过现有 SSH 一次性向既有生产解释器的标准输入提供指纹已锁定的两个纯函数模块。只读当日收盘看板、尾盘表和已有交易日历。在生产机内按涨跌幅符号重算，校验集合、时刻、行数及投影一致性。核验不通过即停止，不回退历史档。不会从对话启动生产命令。
2. 只有四项时间信息进入 Mac 的限时私有目录。钥匙串选择本次允许。客户端成功轮询后，新建普通 ChatGPT 对话询问“今天 A 股网站的收盘归档核验通过了吗？给出快照、归档和核验时间”。每次本人确认后才返回核验状态。无参数，仅 `get_market_overview`，窗口最多三次尝试，间隔至少 5 秒。拒绝或超时不自动重试。发现意外请求请拒绝并停止。核验记录最多有效 15 分钟，跨日失效，不实时追踪磁盘替换。
3. [stop_breadth.command](../mcp_server/tunnel/stop_breadth.command) 可提前终止。最长 10 分钟。插件连接记录保留，客户端退出后无法取数。复用旧的 SSH 模块目的地，仓库仅备份去标识模板，实际地址由原 Mac 私有文件保留。

**验收证据**　普通新对话未选插件、未输入 @、未指定工具名，首次自动调用返回未确认，未透露数据。用户要求重试后在同一对话点名 AStock Real，Mac 记录一次获准结果。对话准确返回 2026-12-21、快照 15:00:31、保存 15:00:32、核验 18:34:08（北京时间），已收盘、非实时、非官方。与生产端回执逐项相同。已主动停机并核实无残留临时目录。

**验收边界**　`archive_verified=true` 仅表明当日网站归档内部一致。`available=false` 指统计结果未对外提供。涨跌平家数、样本量和比例均未返回，不能据此判断市场强弱。普通 ChatGPT 真实广度数字验收仍待完成。原无认证模拟插件未变动。

## 统一真实通道 astock-real（18:22 历史记录）

已在 [Platform Tunnels](https://platform.openai.com/settings/organization/tunnels) 的 Personal 组织创建 `astock-real`，关联原有的一个个人 ChatGPT 工作区。控制台确认两个 ID 独立。所有真实金融工具共用这个 ID 和同一个真实服务，逐项审批和验收。首个候选是市场广度，板块资金、技术指标和选股不再新建隧道。原 `astock-agent` 只跑 MOCK。Codex 本机 `astock_real` 独立。

| 项目 | 本次实测 |
|---|---|
| 原 Key 的 Read | 通过。官方客户端读取两条隧道元数据，名称、ID、唯一组织和唯一工作区均符合预期。 |
| 原 Key 的 Use | 通过。在新通道用零工具进程运行，官方 `health --require-control-plane-poll` 对本次 PID 返回成功，随后退出。[仅凭 /readyz 无法判断轮询结果](https://github.com/openai/tunnel-client/blob/v0.0.23/docs/health.md)。 |
| 业务权限 | 未启用。未创建真实插件、调用模型 API、生产网站或行情商。验证未触发计费提示，未核对最终账单，不能承诺长期免费。 |

本轮按个人单账户、单 Mac 选择[官方 Secure MCP Tunnel](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels)的 STDIO 方式。复用本机 0.0.23 客户端、代理、钥匙串中原受限 Key 的读取方法与限时监督逻辑。原 MOCK 插件、原隧道及 mock.json 保持不动。单独使用一个真实 Tunnel ID 是本项目的隔离决定。ID 绑定目标，不能把同一无认证 MOCK 插件换向真实服务。两个客户端不并跑。

### 身份和权限

- 真实插件选择 ChatGPT 支持的 [No authentication](https://developers.openai.com/api/docs/guides/custom-mcp-server) 作为客户端选项。ChatGPT 端不做用户 OAuth。限制在本人的私有工作区和受信任的 Platform 主体，另由 Mac 系统本人认证逐次批准。服务无法识别远端个人，隧道管理员或其他具备 Use 的主体可能发起请求。**只允许本人刚刚在自己的对话发起的查询**。如果无法保证路径私有或需要核实远端账号，保持关闭。不得用于多人或共享工作区。
- [OpenAI 权限说明](https://github.com/openai/tunnel-client/blob/v0.0.23/docs/permissions.md)区分 Read、Use 和 Manage。本次通过已登录控制台创建，客户端仅用原 Read 和 Use。没有新增密钥或提权。真实启动前仍核对通道名称、标识和范围。原通道元数据不可读、范围不唯一或不一致即停。
- Mac 的真实子进程仅经隔离 STDIO 接受无参数 get_market_overview。查询前调用 [Apple LocalAuthentication](https://developer.apple.com/documentation/localauthentication/lapolicy/deviceownerauthentication)，本机系统处理 Touch ID 或系统允许的身份验证。每次创建新上下文，认证成功仅允许一次市场请求，取消、出错、超时或配置撤销均不读取网站。SSH 使用后关闭。子进程通过 env -i 启动，不继承 Tunnel Key。未引入 OAuth 授权服务器、新域名、VPS、订阅或常驻进程。
- 已尝试过仅本机测试签发方的 HTTP 方案。它在本地经 SSH 读到生产 market 返回的 12/21 盘后不可用状态，未取得统计。根据用户确认无现成 OAuth 服务，最终版本移除该试验路径。该记录不能作为现行 STDIO 的真实链路验收。

### 初次配置和未来数字授权后的启用顺序

1. Mac 私有目录 `~/.config/astock-mcp-tunnel/` 权限 0700。[real.json](../mcp_server/tunnel/real.example.json) 保存统一名称、ID 和本机代理，[breadth.json](../mcp_server/tunnel/breadth.example.json) 仅保留 enabled、archive_enabled，均为 false。两文件均为 0600，已在 `~/Library/Application Support/astock-agent/TunnelBackup/` 备份，恢复前停止客户端，核对所有者和权限。标识和密钥不得入库。首次本人认证未通过且用户未见提示。改为前台 AppKit 事件循环后，本机独立认证测试成功。测试按钮 [test_owner.command](../mcp_server/tunnel/test_owner.command) 不联网。离线测试最多 50 秒，真实请求最多 22 秒，实际在线请求时限仍待验证。
2. 权限测试已完成。仅在有联网授权且需要重新核实时执行 `.venv-mcp/bin/python -I -B mcp_server/tunnel/real_channel.py probe`，钥匙串仅允许一次。核对两条通道的元数据后，仅在真实通道用零工具、零资源和零提示模板的进程轮询。等待轮询最多 20 秒，成功、故障或发现计费信号即停。客户端互斥锁覆盖等待钥匙串的时间。
3. 在数据传输、使用主体和费用边界获准后，先在独立 Mac 副本中仅启用 market，确认目标 v1.py 与备案范围一致，保持原 Codex 配置。先执行 `.venv-mcp/bin/python -I -B mcp_server/tunnel/breadth_control.py check`。当前组件检查通过后按设计拒绝启动。真实启动同时要求独立 ID、精确 market 范围及 enabled。盘后归档还需网站第二批 archive、Mac archive_enabled 与单独许可。禁止直接运行旧的 launch_breadth.py 旁路。
4. 未来获准传输数值后再使用 [start_breadth.command](../mcp_server/tunnel/start_breadth.command)，最多 10 分钟。复用已连接的 AStock Real，变更可用字段、工具或权限时同步更新描述并刷新工具清单。禁止新建逐工具通道。出现费用、未知来源的确认或权限变化立即拒绝并停止。确认进程退出，回退时关闭工具开关。保留原 MOCK。
5. 新对话分别询问“今天已收盘，归档样本的上涨、下跌、平盘家数和上涨比例是多少，标明日期、快照时刻和局限？”“现在样本广度如何，覆盖和时效可信吗？”分别用 verify_breadth.compare_close 与 compare_sample 核同一采样。不留内容日志，验收缺数、拒绝、时段切换和来源。当前真实普通对话尚未验收。

### 收盘证据

12/21 北京时间，现有回放接口鉴权 200，归档看板行情时间 15:00:31、保存标记 15:00:32、看板及尾盘表落盘均为 15:02:08。Web 回放与归档相同。交易日、代码唯一、涨跌幅完整、价格有效，尾盘表按涨跌幅符号重算的总数和涨跌平分别匹配。服务器仅返回日期、时间和校验结论。两个文件同源，相互核对无法证明交易所全市场准确性。原看板含私人字段，严禁直接转发。

新模块只在服务器内投影最少字段。限定当天已确认交易日 15:02 后，缺文件、早于收盘、未来、变更中、不完整或口径冲突时不可用。未保存完整逐股时间、来源、成交量和停牌证据，结果限定为“网站收盘归档样本”，注明交易日与已收盘，live=false、official_close=false，全市场覆盖率未知。不能将旧看板里的 live 字段用于现在。周末、节假日和次日不回退到旧档。本轮真实函数只在生产机内存执行，未改文件。完整归档至 STDIO 链路目前只通过 MOCK。

## 17:09 已通过普通 ChatGPT 的 MOCK 联调

**当前状态**　普通 ChatGPT 已通过 Secure MCP Tunnel 调到 Mac 的两个只读模拟工具。测试结束后本机客户端已退出，插件保留。没有常驻服务，没有连接真实金融数据。下方早期记录仅说明当时证据。

路径为普通 ChatGPT → 私有插件 AStock Mock → OpenAI Secure MCP Tunnel → Mac ARM64 客户端 0.0.23 → 本地 STDIO 模拟服务。没有新增 VPS、域名或公网入站端口。服务端只有 `get_mock_market_overview` 和 `get_mock_stock_quote`，固定合成数据，无金融供应商请求。

### 实测记录（北京时间）

| 阶段 | 现场证据 | 判定 |
|---|---|---|
| 首次认证 | 健康端点 200，轮询出现 401。钥匙串中保存值的末四位与预期不一致 | 立即停止。仅凭本机健康检查不能判定远端认证成功 |
| 更正凭证后的 4 分钟测试 | 私有插件创建成功，客户端收到两条请求，队列清空 | 已发现工具。两条请求不计作业务工具成功次数 |
| 16:59:27–17:09:27 联调 | 首轮查询两个模拟标的并汇总市场，用户确认两项报价及涨跌家数与内置样例一致且明确标注 MOCK | 组合查询通过，模拟行情两次、市场概览一次 |
| 17:02:03 | 新增一次行情调用，用户截图确认 MOCK-B 的成交量、涨跌幅和来源正确 | 追问通过 |
| 17:04:02 | 用户确认在空白新对话中未选插件、未输入 @，仅请求模拟查询 MOCK-A，结果与本机第五次调用吻合 | 本次自动选择通过。未验证所有会话、所有套餐或真实金融提问的默认路由 |
| 到时停止 | 成功结果共五份，市场一次、行情四次。仅计成功次数，未保存问题、原始报文或截图 | 客户端和模拟进程均已退出，测试临时文件已删除 |

在临时监测程序上完成上述在线验证。新的一键脚本沿用相同服务和隔离方式，另做离线测试。后续复测要分别记录脚本运行、插件发现、实际调用和对话中的数字核对。

### 运行和安全边界

- [一键启停和恢复](../mcp_server/README.md#mock-tunnel)仅用于用户明确要求的模拟测试。连接已停止时不能依赖新查询。常驻、自动重连、真实工具和生产部署均未获本次测试授权。
- Mac 通过受限运行密钥连接，按[官方权限说明](https://github.com/openai/tunnel-client/blob/v0.0.23/docs/permissions.md#creating-keys)仅保留 Tunnels Read 和 Use。客户端鉴权与插件的用户鉴权分开核对。本次纯模拟采用 No authentication，不沿用到真实服务。
- 首次使用交互式 `security add-generic-password -w` 发现长输入被截断。[Apple 源码](https://github.com/apple-oss-distributions/Security/blob/main/SecurityTool/macOS/keychain_add.c#L510-L540)使用 getpass，本机合成输入超过 128 字符时只保留前 128 个字符。改用“钥匙串访问”更新后离线比对通过，随后认证成功。禁止向聊天、Shell 参数或仓库粘贴明文密钥。
- 用户在 17:08:59 看到 Monthly spend 显示零美元，测试中没有计费提示。此为当时页面读数，[最近用量可能延迟显示](https://help.openai.com/en/articles/10478918-reviewing-api-usage-and-costs)。未核最终账单，不能承诺免费。未用项目密钥另行调用模型 API。
- 下一步只评估样本市场广度。须单独核对汇总输出可传范围、访问控制、网站部署批准与同源验收。不得把本次 MOCK 结果计入八个真实场景。

## 以下为早期评估记录

**独立研发任务**：普通 ChatGPT 对话直连本地 MCP 的产品能力、账户权限、成本和安全验证单独排期；不作为 P0 状态接口发布、P1 本地计算或已授权单股 Codex MCP 的前置条件。下一次只在官方能力或本人账户权限出现可核实变化时复测：普通对话能否发现本地工具、是否有零新增费方案、是否需要公网 HTTPS/Tunnel、模型调用和数据留存边界。未证实前不创建隧道、订阅或新服务器，不发送未获准金融数据。

## 结论

现有 `astock_real` 是 Mac 本地 STDIO MCP，Codex CLI 已实际调用，本轮盘中也通过 MCP Tool 调用成功。[OpenAI MCP 文档](https://learn.chatgpt.com/docs/extend/mcp) 将桌面 App、Codex CLI、IDE 共用 `~/.codex/config.toml` 的能力列在 **Connect Codex to an MCP server** 下；这支持桌面 App 中的 **Codex 工作模式**使用同一 STDIO 配置，但不等于普通 ChatGPT 对话自动读取 Codex 配置。桌面 App 普通对话的实际调用在本会话仍未实测，不能标为已连通。

[OpenAI 帮助中心](https://help.openai.com/en/articles/12584461-connecting-custom-mcp-servers-in-chatgpt) 当前将 ChatGPT 自定义 MCP 完整支持列为 Business、Enterprise/Edu 的网页端工作区功能，配置为公开 HTTPS MCP 地址或 Secure MCP Tunnel。该文档未给出 Plus 普通对话直连个人 Mac STDIO MCP 的路径，也未证明可为每个普通对话设置项目级默认工具。因此当前不能向用户承诺 Plus 普通对话直接使用 `astock_real`，更不能声称已有零成本方案可实现此目标。

## 路线与成本边界

| 路线 | 当前证据 | 资源/费用判断 |
| --- | --- | --- |
| Codex CLI 与桌面 Codex | CLI 已实测；桌面 Codex 共享 MCP 配置见官方文档，桌面实际调用待用户界面复核 | 复用 Mac、本地 STDIO、既有 SSH；无需新增 VPS、域名、公网端口或订阅 |
| 普通 ChatGPT Plus 桌面对话直接读本地 STDIO | 未见官方开放的个人 Plus 直连路径；不把 Codex 模式等同普通对话 | 当前不可承诺或部署 |
| Secure MCP Tunnel | [官方文档](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels) 支持 Mac 主动向 OpenAI 出站 HTTPS、无入站端口；需 tunnel_id、Platform runtime API key，ChatGPT 自定义 MCP 权限另算 | 不需自建 VPS/域名，但 Plus 权限与 Platform 计费/额度尚未证实；不创建 tunnel 或 API key，避免未批准费用 |
| 桌面专用本地 MCP 插件 | [官方说明](https://developers.openai.com/plugins/deploy/desktop-only) 指本地 MCP 提交限获批合作伙伴/组织白名单 | 非当前个人账户可直接采用的通用路径 |

若将来账号支持普通对话自定义 MCP，再复用现有工具、白名单和数据访问层评估隧道。任何远端连接前先确认金融数据转传授权、账户权限、费用上限与 Mac 常驻需求；不能把金融凭据写入聊天或公开端点。当前最稳妥的无新增费用使用路径仍是 Codex CLI，桌面 Codex 待实际 UI 验证。

## 15:44 补充复核

以下为 15:44 的检查结果。已核实 Codex 登录端与浏览器的登录状态并不一致。可访问的 ChatGPT 插件网页仅显示登录，无法据此判断本人工作区有没有添加入口。没有修改账户、授权或订阅。

- [官方自定义 MCP 指南](https://developers.openai.com/api/docs/guides/custom-mcp-server)给出网页 [Plugins](https://chatgpt.com/plugins) 加号菜单添加自定义 MCP 的路径，支持 SSE 和 Streamable HTTP，允许 OAuth、无认证及混合模式。[工作区帮助](https://help.openai.com/en/articles/12584461-connecting-custom-mcp-servers-in-chatgpt)对完整支持列出 Business、Enterprise/Edu 网页端及管理员要求。[Tunnel 指南](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels)描述个人 Platform 组织关联及出站 HTTPS，不证明当前账户已有入口、额度或零费用。
- 可选路线为独立的 Mac 回环 Streamable HTTP 服务、仅开放非敏感只读测试工具、认证及访问范围限制、出站 Tunnel。先核本人工作区入口和组织关联、使用费用及授权，再单独审批创建连接。正式接入采用 OAuth、最小读取权限、校验令牌目标和有效期、撤销测试及限流。不要向此服务转交网站口令或暴露 SSH、数据库和管理路由。无需新增公网入站、VPS 或域名，需 Mac 在线。
- 已用既有 SDK 在本机内存 ASGI 中通过 Streamable HTTP 初始化、缺少及错误测试令牌 401、发现和 MOCK 调用。一次性随机测试凭证仅在测试进程中存在。没有开放端口或验证真实 OAuth、隧道、外部模型。
- 普通对话未实测，不能保证默认选择或读取 Codex STDIO。[语音与应用](https://help.openai.com/en/articles/11487775-apps-in-chatgpt)说明 Live 可用符合条件的已连接应用，未核此自建插件。[定时任务](https://help.openai.com/en/articles/10291617-scheduled-tasks-in-chatgpt)的计划和事件功能另受账户及工作区限制，未核自建工具自动调用。三种入口分别验收。现有 Codex 本地核查不作为普通 ChatGPT 自动化证据。
