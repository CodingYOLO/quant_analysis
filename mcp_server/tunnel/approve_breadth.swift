// The OS handles authentication. Never read or store a biometric or passcode.
import Foundation
import LocalAuthentication
import AppKit

let context = LAContext()
context.touchIDAuthenticationAllowableReuseDuration = 0
context.localizedCancelTitle = "拒绝"
guard context.canEvaluatePolicy(.deviceOwnerAuthentication, error: nil) else { exit(2) }
if CommandLine.arguments.dropFirst().elementsEqual(["--check"]) { exit(0) }
guard CommandLine.arguments.count == 2 else { exit(2) }
let codex = CommandLine.arguments[1].hasPrefix("--codex-")
let action = codex ? "--" + String(CommandLine.arguments[1].dropFirst(8)) : CommandLine.arguments[1]
let reason: String
switch action {
case "--archive-check":
    reason = "仅当你刚在个人 ChatGPT 查询收盘归档时允许。只返回日期、时间及核验状态，不传涨跌数字。无法核实远端个人身份。"
case "--latest-check":
    reason = "仅确认本人刚发起的最近收盘核验。网站按交易日复核，返回归档日期、时刻与核验状态，不传行情数字。"
case "--rules":
    reason = "仅确认本人刚发起的筛选规则解释。仅返回网站内置的六条规则和计算方法，不读取行情、命中结果或个人策略。"
case "--single":
    reason = "仅确认本人刚发起的单股查询。返回一只 A 股的网站报价、开高低、昨收、涨跌、量额和同一快照的价格分析。"
case "--once":
    reason = "仅当你刚刚请求市场广度时允许。将读取网站一次并向请求方返回样本统计，无法核实远端个人身份。"
case "--overview-close":
    reason = "确认本人刚发起的收盘复盘。两次只读查询，返回市场涨跌统计、行业前五及尾盘资金估算变化。无个股明细。"
case "--overview-industry":
    reason = "确认本人刚发起的市场分析。两次只读查询，返回市场涨跌统计与行业前五的涨幅、上涨比例和覆盖情况。无个股明细。"
case "--sector":
    reason = "仅确认本人刚发起的板块排名查询。返回已批准的板块强度及可选的主动资金估算，不含成分明细。"
case "--quotes":
    reason = "仅确认本人刚发起的批量行情查询。返回最多 8 只获批股票或 ETF 的价格、涨跌幅和时间。"
case "--count":
    reason = "仅确认本人刚发起的收盘选股统计。返回全市场命中数、覆盖与日期，不含个股名单。"
case "--candidates":
    reason = "仅确认本人刚发起的选股查询。返回筛选统计、条件和最多五个候选股票代码。"
case "--changes":
    reason = "仅确认本人刚发起的选股联动查询。返回筛选统计、条件、最多五个候选代码及相对上一收盘日 MA20 的盘中状态。"
case "--indicators":
    reason = "仅确认本人刚发起的日线分析。返回单股代码、日期与技术指标，不传历史 K 线。"
case "--bars":
    reason = "仅确认本人刚发起的日线查询。返回单股代码和最近十日未复权开高低收。"
case "--daily":
    reason = "仅确认本人刚发起的日线分析。返回单股代码、最近十日未复权开高低收及技术指标。"
case "--test":
    reason = "本机 AStock 身份验证测试。不会访问网站或联网。"
default:
    exit(2)
}
let app = NSApplication.shared
guard app.setActivationPolicy(.regular) else { exit(4) }
DispatchQueue.main.async {
    app.activate(ignoringOtherApps: true)
    let recipient = codex ? "Codex " : (action == "--test" ? "" : "个人 ChatGPT ")
    context.evaluatePolicy(.deviceOwnerAuthentication, localizedReason: recipient + reason) { granted, error in
        if granted { exit(0) }
        switch (error as? LAError)?.code {
        case .notInteractive: exit(4)
        case .userCancel: exit(5)
        case .systemCancel, .appCancel: exit(6)
        default: exit(1)
        }
    }
}
DispatchQueue.main.asyncAfter(deadline: .now() + (CommandLine.arguments[1] == "--test" ? 50 : 22)) {
    exit(3)
}
app.run()
exit(1)
