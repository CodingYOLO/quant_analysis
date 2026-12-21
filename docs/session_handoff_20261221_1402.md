# astock-agent 会话交接 · 2026-12-21 14:02（北京时间）

## 任务与授权边界

用户要求实际核实既有 L1 Token 是否可访问幕数据 HTTP 1 分钟 K，并在条件满足时发**一次** `type=1, code=600519.SH, time=当日已完成有行情分钟` 的最小请求；成功后再有限核对 ETF/指数/多个历史分钟，并按同样原则逐项核验其他 HTTP 只读接口。前置条件为**不会新增费用、不影响现有生产全推连接、正式 Token 传输风险妥善处理**。不得新增 TCP/NATS 订阅、修改或重启生产网站，不输出 Token 或保存带凭据请求日志。网站生产版本和主工作区历史改动继续保留。

## 已核实与具体阻塞

- [官方 1 分钟 K 文档](https://www.mushuju.com/ss_1minuteK.html)只公布 `http://k.chagubang.com:6086/min1` 的 POST 表单 Token、每 3 秒 1 次与日 7200 次；没有给出可验证 HTTPS 正式入口，也没有说明现有 L1 套餐包含、单次免费、超额费用或 HTTP 与生产 TCP 登录是否共享配额。官网存在该接口不等于当前账号无权，也不等于已正式授权。
- 不带 Token、不发 HTTP 数据请求的 TLS 握手：`k.chagubang.com:6086` 返回 `WRONG_VERSION_NUMBER`、`:443` 返回 `UNEXPECTED_EOF_WHILE_READING`。历史 HTTP 文档主机 `api.chagubang.com:3388`、`api1.chagubang.com:3388` 的标准 TLS 握手也均为 `WRONG_VERSION_NUMBER`。这些结果仅说明从当前 Mac 到所测试端口**未建立可验证 HTTPS**，不能排除供应商另有安全入口。历史接口示例还把 Key 放在 URL，增加日志暴露风险。
- 项目现有配置和历史记录只证明生产使用 L1 TCP Token，未找到当前账号的 HTTP 分钟权限/费用/连接独立性合同证据；连接 Gmail 搜索与本地任务目录也未取得相关订单权益材料。**三项前置条件未同时满足，因此正式 Token HTTP 请求数为 0；未读取、输出或传输 Token 原值。** HTTP 状态、业务状态和返回结构均为“未测试”，不能写成请求失败/权限不足。
- 未建立正式/测试 TCP/NATS 新订阅，未调用任何未知费用的供应商 HTTP 数据接口，未修改、部署或重启腾讯云生产网站；盘中既有网站持续是业务基线。

## 文档与可继续执行事项

已更新 `docs/MUSHUJU_API_COVERAGE_AUDIT.md` 与 `docs/MCP_DATA_AUTHORIZATION_MATRIX_20261221.md`，将分钟接口及公共历史 HTTP 入口明确标为“传输和费用阻塞”；补充 `docs/MCP_VENDOR_AUTHORIZATION_REQUESTS_20261221.md` 的可直接发送给供应商的具体询问文案（**尚未发送**）。需要官方给出可验证 HTTPS 地址/证书、安全的 POST/鉴权方式、现有 L1 Token 对各接口的包含关系与单次零新增费用、HTTP 不影响 TCP 连接的证据。供应商 AI 转传许可单独确认。

上述信息齐备后，用户对一次最小真实请求的条件授权即可执行：动态选择同交易日已经结束且有行情的分钟，固定 `type=1` 和 `600519.SH`，禁重定向/自动重试，严格超时与响应上限；Token 只在受保护运行环境内使用，不进入 URL、命令行、日志或模型输出。只记录 HTTP 状态、业务状态、字段名、行情时间和返回行数；ETF/指数/历史分钟须在首次成功并核对各自权限和费用后再限量测试。其他 HTTP 接口逐项套用相同闸门，不因 L1 产品页未列而判无权。

## 测试、版本与下一步

本轮只有无凭据 TLS 握手与公开文档/仓库审计，无业务代码、依赖、生产文件更改；未进行带凭据金融数据测试。主工作区 `main` 仍领先远端 135 个历史提交，既有未提交文件保持原样。按用户已确认的独立 `codex/backup` worktree 仅备份本轮三份经审查文档及本 Handoff，Commit、Push 后核对远端 SHA/文件清单和 `main` 不变；最终备份 SHA 以后续核验为准。供应商书面答复或控制台权益证据到位后续测，不需要反复重试明文接口。

## 已完成的 GitHub 备份核验

独立 worktree 提交 `Document HTTP minute K credential and billing gates`，SHA `f3cee41c73dab38caf4256138a8ee74be6a88675`，仅涉及 `docs/MUSHUJU_API_COVERAGE_AUDIT.md`、`docs/MCP_DATA_AUTHORIZATION_MATRIX_20261221.md`、`docs/MCP_VENDOR_AUTHORIZATION_REQUESTS_20261221.md` 及本 Handoff。Push 到 `codex/backup` 成功，`git ls-remote` 复核远端同 SHA，远端 `main` 仍为 `4174f3bb9d6cbf90697f3c61adb39dfde7f7f3bf`。本段核验记录自身将单独增量备份，最终远端引用再核一次。
