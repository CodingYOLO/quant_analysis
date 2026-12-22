# AStock Real 的 Mac 常驻与恢复

## 2026-12-22 两个对话入口

两端共用同一份结果校验和模型使用指引。Codex 走项目里的 launch_real.py，普通 ChatGPT 走独立的常驻运行副本。前者新进程加载单股价格分析，后者仍是原有收盘核验和内置规则。当前无需重启网站或常驻服务。

1. 按[授权矩阵](MCP_DATA_AUTHORIZATION_MATRIX_20261221.md)分别核准接收方、来源和输出。Mac 私有目录中，Codex 只认 codex-permitted.json 和 codex-enabled.json 的交集，ChatGPT 只认 real-permitted.json 和 real-enabled.json 的交集。前者不继承后者的任何同名范围。原有 Codex 单股与 ChatGPT 当日核验保留原边界。新增权限清单不入库，缺失、异常或越权即关闭新增内容。
2. 新 Mac 版本切换前确认无在途请求，保存原启动定义、运行目录和私有开关的受保护副本。按下文原有步骤更换副本并编译配套本人确认程序，禁止并行拉起第二个客户端。旧程序不认识 Codex 新确认参数，会拒绝新增查询。未切换时不要仅改清单。新增查询仍逐次确认，查看接收方，再核对所请求的内容。沿用共享滚动限流，拒绝后不自动重试。
3. 一个输出一个范围。市场数字、行业、概念、估算、候选、当日观察、日线和指标分别按可用范围启用。ChatGPT 单股另需 single_quote。站内范围、数据许可、本人确认和工具可见性分别验收。添加后重建相应进程，ChatGPT 刷新原插件。撤销在调用时复核，旧对话的工具清单可能过时。
4. 验收以[实际提问](../mcp_server/README.md)为准。同一问题分别新建两端对话，核对自动取数、数据日、时间、分母、排序、缺失和分析依据。故障先停用受影响输出，恢复原开关、运行副本和启动定义，确认只有原常驻实例，再核对两项原能力和原 Codex 单股。仅回退项目源码时使用经审阅的上版文件，在新进程检查，不覆盖本地其他改动。

2026-12-21。适用个人 Mac 已登录、系统清醒、网络和原有代理可用的情况。关机、睡眠、注销期间不承诺可查询。普通 ChatGPT 网页和 Codex 本地 STDIO 是两条独立通路。移动端及远程身份确认没有通过验收。

## 常用操作

从 Finder 打开 [mcp_server/tunnel](../mcp_server/tunnel)。登录时系统可能要求允许钥匙串访问。只在本人启动或登录时核对条目并选择本次允许，不要授予通用 security 命令永久权限。拒绝或超时会暂停，解锁后点启动。网络短暂中断时复用本次管理进程内的密钥，进程重建后可能再次询问。保留系统所有者认证，绝不把密钥发给对话。

| 操作 | 作用 |
|---|---|
| [查看状态](../mcp_server/tunnel/real_status.command) | 检查登录自启、任务最近状态、客户端 PID 对应的健康检查及控制端活动。状态超过 40 秒或控制端活动超过 90 秒不报在线 |
| [启动](../mcp_server/tunnel/real_start.command) | 恢复暂停。若之前禁用了登录自启，只在本次登录运行 |
| [停止](../mcp_server/tunnel/real_stop.command) | 写入持久暂停标记并卸载本次任务，阻止自动拉起。不会退出独立的 MOCK |
| [重启](../mcp_server/tunnel/real_restart.command) | 停止后启动，可能重新请求钥匙串访问 |
| [禁用自启](../mcp_server/tunnel/real_disable.command) | 停止并移除本项目用户级启动项，保留私有运行副本和原配置 |
| [启用自启](../mcp_server/tunnel/real_enable.command) | 恢复用户级启动项并启动，无需管理员权限 |

**紧急关闭**　先点停止或禁用，再点状态确认。若项目管理脚本损坏，可在本人 Mac 终端执行以下命令，只卸载该用户的常驻任务。第二行在任务已卸载时可能返回未找到。若有疑似凭据泄露，同时在 ChatGPT 断开真实插件，按事件处理流程核查钥匙串和平台密钥，注意该 Key 也供 MOCK 使用。

```zsh
/usr/bin/touch "$HOME/.config/astock-mcp-tunnel/resident.paused"
/bin/launchctl bootout "gui/$(/usr/bin/id -u)/com.astockagent.real"
```

## 怎样判断问题在哪一层

1. 用户级任务使用 `~/Library/LaunchAgents/com.astockagent.real.plist`，登录时启动，异常退出由 launchd 节流重启。启动或网络恢复验证独立 REAL ID、唯一组织及工作区与原 MOCK 的隔离关系。两条通道共用单客户端锁。若手动运行了原脚本，先用相应前台停止入口结束。
2. 连接只允许原官方客户端、回环健康端口和原有代理配置。控制端轮询状态只是连接证据。网络故障按 5、15、30、60、300 秒退避，费用、鉴权、证书、额度和无法确认的配置故障停止。遇到异常先看状态，不反复重启。钥匙串拒绝不会放宽保护。
3. 在普通 ChatGPT 的插件设置中找到 AStock Real。工具变更后按[官方刷新说明](https://developers.openai.com/plugins/deploy/connect-chatgpt#refresh-metadata)点 Refresh，核对两项只读工具。启动新聊天，无需 @。先问“请核验网站最近已完成的收盘归档，给出交易日和三项时间”。等至少 5 秒后问“网站 v45 有哪六个条件，RPS120 和站上 MA20 如何组合”。只确认本人刚发起的请求。Mac 弹窗限时 22 秒。两项共享滚动 300 秒内 6 次、最小间隔 5 秒，拒绝和超时也计入。禁止自动重试。
4. 12 月 22 日常驻副本使用私有的 real-permitted.json 与 real-enabled.json 交集。两项均无参数。latest_check 使 get_market_overview 在本人批准后按网站缓存交易日历核验最近已完成收盘。历史回放使用目标日截止时刻，不改系统时钟，核验时间为当前时间。当前分区未完成、日历不明、日期切换或归档不一致时拒绝，不回退更早文件。只返回状态和时点。rules 使 describe_screen_rules 解释六条内置筛选规则，不发起网站请求、不给出真实命中结果。私有文件缺失或不合规时新进程恢复旧版当日核验。未新增行情或因子外传。本人确认只能识别本机操作者，请拒绝不认识的请求。
5. 本机私有目录 `~/.config/astock-mcp-tunnel/` 下的 `resident.service.log` 和 `resident.access.log` 分别记录服务和工具结果代码，各保留当前文件及两份轮转文件，每份约 128 KiB。不记录原始日志、问题、密钥、网站明细或数据值。24 小时复核看状态、异常和重新启动记录，另查平台用量。日志不等于连续可用性证明或计费承诺。

## 更新与回退

常驻运行目录位于 `~/.local/share/astock-real/release-*`。复用原客户端及钥匙串，按白名单复制本机 Python 模块、已有虚拟环境库、私有 SSH 目标模块并编译本人确认程序。没有复制网站 .env。项目源码改变不会热替换运行副本。严禁将本机运行目录、真实配置、SSH 目标、凭据、日志、虚拟环境或启动项上传 GitHub。

批准更新后先禁用自动启动。在已通过测试的项目根目录执行以下两步，准备阶段不联网。准备失败时不要启用未核验的副本。生产配置、资金数据、网站和数据授权不随常驻更新变更。

```zsh
.venv-mcp/bin/python -I -B mcp_server/tunnel/real_agent.py prepare
mcp_server/tunnel/real_enable.command
```

回退时禁用自动启动并检查已停止。需要原前台方式时用 [start_real.command](../mcp_server/tunnel/start_real.command)，结束用 [stop_breadth.command](../mcp_server/tunnel/stop_breadth.command)。前台仍保留 10 分钟时限并在手动启动时核验。模拟测试仅使用 [start_mock.command](../mcp_server/tunnel/start_mock.command) 和 [stop_mock.command](../mcp_server/tunnel/stop_mock.command)。结束后可重新启用常驻。不要删除 Key、隧道或原始配置。


### 本次 Mac 切换及专用回退

12 月 22 日发现旧管理进程仍在，状态时间停在 12 月 21 日 23:26:10，客户端已不在。未查明退出原因。检查了本机原始指针一致性，在私有目录备份启动定义。原有隧道、受限密钥、钥匙串和 MOCK 保持原状。离线核对运行文件、无 .env、只读工具名与禁止额外参数后切换，未创建第二条通道。登录自启已恢复。连接和插件发现须分别确认。

若需恢复上一常驻版本，先点禁用，确认任务卸载。用 real_agent.check 验证 `~/.local/share/astock-real/before-batch2-20261222.plist` 及其指向的旧版目录。确认新增的两个策略文件仍只含 latest_check 和 rules，将其移至私有备份目录，恢复原先不存在的状态。保留新版启动定义的私有副本，在同目录原子恢复旧定义为 com.astockagent.real.plist，权限 0600。重新启用后核对状态并在 ChatGPT 刷新回原当日单工具清单。若版本或策略漂移，先停止核对。此操作不修改生产网站。
