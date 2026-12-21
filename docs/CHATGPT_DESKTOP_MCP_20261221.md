# 普通 ChatGPT 桌面对话与本地 MCP：2026-12-21 核验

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

以本节为准，不按早期 Plus 假设判定当前权益。已核实 Codex 登录端与浏览器的登录状态并不一致。可访问的 ChatGPT 插件网页仅显示登录，无法据此判断本人工作区有没有添加入口。没有修改账户、授权或订阅。

- [官方自定义 MCP 指南](https://developers.openai.com/api/docs/guides/custom-mcp-server)给出网页 [Plugins](https://chatgpt.com/plugins) 加号菜单添加自定义 MCP 的路径，支持 SSE 和 Streamable HTTP，允许 OAuth、无认证及混合模式。[工作区帮助](https://help.openai.com/en/articles/12584461-connecting-custom-mcp-servers-in-chatgpt)对完整支持列出 Business、Enterprise/Edu 网页端及管理员要求。[Tunnel 指南](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels)描述个人 Platform 组织关联及出站 HTTPS，不证明当前账户已有入口、额度或零费用。
- 可选路线为独立的 Mac 回环 Streamable HTTP 服务、仅开放非敏感只读测试工具、认证及访问范围限制、出站 Tunnel。先核本人工作区入口和组织关联、使用费用及授权，再单独审批创建连接。正式接入采用 OAuth、最小读取权限、校验令牌目标和有效期、撤销测试及限流。不要向此服务转交网站口令或暴露 SSH、数据库和管理路由。无需新增公网入站、VPS 或域名，需 Mac 在线。
- 已用既有 SDK 在本机内存 ASGI 中通过 Streamable HTTP 初始化、缺少及错误测试令牌 401、发现和 MOCK 调用。一次性随机测试凭证仅在测试进程中存在。没有开放端口或验证真实 OAuth、隧道、外部模型。
- 普通对话未实测，不能保证默认选择或读取 Codex STDIO。[语音与应用](https://help.openai.com/en/articles/11487775-apps-in-chatgpt)说明 Live 可用符合条件的已连接应用，未核此自建插件。[定时任务](https://help.openai.com/en/articles/10291617-scheduled-tasks-in-chatgpt)的计划和事件功能另受账户及工作区限制，未核自建工具自动调用。三种入口分别验收。现有 Codex 本地核查不作为普通 ChatGPT 自动化证据。
