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
