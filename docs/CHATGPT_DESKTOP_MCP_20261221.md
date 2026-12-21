# 普通 ChatGPT 桌面对话与本地 MCP：2026-12-21 核验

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
