# AStock Real 的 Mac 常驻与恢复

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
3. 新建普通 ChatGPT 网页对话，问“核验今天网站收盘归档，给出交易日、快照、归档和核验时间”。只有刚发出请求才在 Mac 上确认。单次确认约 22 秒，拒绝或超时只拒绝该次查询。每 300 秒允许 6 次尝试，间隔至少 5 秒，常驻模式保留跨进程限流记录。调用不会自动重放。
4. 仅提供无参数 `get_market_overview` 的归档核验状态与时间。北京时间工作日 15:02 后才尝试，网站已有日历及当日两份归档须通过一致性检查。核验凭据在内存中最多有效 900 秒，过期后由下一次本人批准的查询触发固定只读复核。每次都需本人确认。复用期间不检查磁盘是否被替换，必须注明核验时间。无结果时不补数。归档未就绪、盘中、节假日不会导致 Tunnel 退出。
5. 本机私有目录 `~/.config/astock-mcp-tunnel/` 下的 `resident.service.log` 和 `resident.access.log` 分别记录服务和工具结果代码，各保留当前文件及两份轮转文件，每份约 128 KiB。不记录原始日志、问题、密钥、网站明细或数据值。24 小时复核看状态、异常和重新启动记录，另查平台用量。日志不等于连续可用性证明或计费承诺。

## 更新与回退

常驻运行目录位于 `~/.local/share/astock-real/release-*`。复用原客户端及钥匙串，按白名单复制本机 Python 模块、已有虚拟环境库、私有 SSH 目标模块并编译本人确认程序。没有复制网站 .env。项目源码改变不会热替换运行副本。严禁将本机运行目录、真实配置、SSH 目标、凭据、日志、虚拟环境或启动项上传 GitHub。

批准更新后先禁用自动启动。在已通过测试的项目根目录执行以下两步，准备阶段不联网。准备失败时不要启用未核验的副本。生产配置、资金数据、网站和数据授权不随常驻更新变更。

```zsh
.venv-mcp/bin/python -I -B mcp_server/tunnel/real_agent.py prepare
mcp_server/tunnel/real_enable.command
```

回退时禁用自动启动并检查已停止。需要原前台方式时用 [start_real.command](../mcp_server/tunnel/start_real.command)，结束用 [stop_breadth.command](../mcp_server/tunnel/stop_breadth.command)。前台仍保留 10 分钟时限并在手动启动时核验。模拟测试仅使用 [start_mock.command](../mcp_server/tunnel/start_mock.command) 和 [stop_mock.command](../mcp_server/tunnel/stop_mock.command)。结束后可重新启用常驻。不要删除 Key、隧道或原始配置。
