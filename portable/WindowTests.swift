// Separate test harness, never bundled in the distributed app.
let testHome = URL(fileURLWithPath:ProcessInfo.processInfo.environment["HOME"]!)
let configURL = testHome.appendingPathComponent(".codex/config.toml")
precondition(!FileManager.default.fileExists(atPath:configURL.path))
let sampleURL=testHome.appendingPathComponent(".codex/sessions/2026/01/01/rollout-example.jsonl")
func appendSample(_ type:String,_ payload:[String:String]) {
    let entry:[String:Any]=["type":type,"payload":payload,"timestamp":"2026-01-01T12:00:00Z"]
    var data=(try? Data(contentsOf:sampleURL)) ?? Data()
    data.append(try! JSONSerialization.data(withJSONObject:entry))
    data.append(10)
    try! data.write(to:sampleURL)
}
var counter = 0
var phase = 0
let timer = Timer.scheduledTimer(withTimeInterval:0.4,repeats:true) { _ in
    counter += 1
    if counter > 300 {print("timeout",phase);delegate.web.evaluateJavaScript("document.body.innerText.slice(0,400)"){s,_ in print(s ?? "");exit(2)};return}
    guard let web = delegate.web else { return }
    web.evaluateJavaScript("document.body?.innerText || ''") { value, error in
        guard let text = value as? String else {return}
        func click(_ name:String) {web.evaluateJavaScript("document.querySelector('[data-action=\(name)]').click()")}
        switch phase {
        case 0 where text.contains("连接 Codex 项目") && text.contains("从旧 Mac 恢复"):
            phase=1
            click("hide-guide")
        case 1 where text.contains("导出备份") && text.contains("恢复或迁移"):
            phase=2
            click("show-guide")
        case 2 where text.contains("连接 Codex 项目") && text.contains("接入 Codex MCP"):
            phase=3
            let dir=testHome.appendingPathComponent("示例项目")
            try! FileManager.default.createDirectory(at:dir,withIntermediateDirectories:true)
            click("setup")
        case 3 where text.contains("MCP 已接入") && FileManager.default.fileExists(atPath:configURL.path):
            precondition(FileManager.default.fileExists(atPath:testHome.appendingPathComponent("示例项目/AGENTS.md").path))
            phase=5
            web.evaluateJavaScript("location.hash='#projects'")
        case 5 where text.contains("预览 Agent 规则") && text.contains("更换目录"):
            print("PASS WebKit onboarding, hide and restore guide, MCP registration, project initialization controls")
            phase=6
            try! FileManager.default.createDirectory(at:sampleURL.deletingLastPathComponent(),withIntermediateDirectories:true)
            appendSample("session_meta",["id":"example","cwd":testHome.appendingPathComponent("示例项目").path])
            appendSample("event_msg",["type":"user_message","message":"请检查活动报名网站的窄屏显示"])
            appendSample("event_msg",["type":"agent_message","message":"正在检查手机布局"])
            click("cx-discover")
        case 6 where text.contains("发现 1 个项目目录"):
            precondition(!text.contains("检查手机布局"))
            phase=7
            click("cx-all")
            click("cx-select")
        case 7 where text.contains("正在检查手机布局"):
            phase=8
            delegate.window.setContentSize(NSSize(width:420,height:700))
            click("cx-bridge")
        case 8 where FileManager.default.fileExists(atPath:testHome.appendingPathComponent(".codex/skills/shijindu-progress/SKILL.md").path):
            phase=9
            appendSample("event_msg",["type":"agent_message","message":"已完成。请确认效果。见 mobile.pdf"])
            delegate.applicationDidBecomeActive(Notification(name:NSApplication.didBecomeActiveNotification))
        case 9 where text.contains("请确认效果"):
            phase=14
            appendSample("event_msg",["type":"agent_message","message":"已修复按钮，见 mobile.pdf，周期检查通过"])
        case 14 where text.contains("周期检查通过"):
            print("PASS periodic update without clicking refresh")
            phase=10
            web.evaluateJavaScript("document.documentElement.scrollWidth <= window.innerWidth && window.innerWidth<=430") { value,_ in
                precondition(value as? Bool == true)
                web.evaluateJavaScript("document.querySelector('[data-topic]').open=true")
            }
        case 10 where text.contains("提到的文件"):
            phase=11
            click("cx-assist")
        case 11 where text.contains("先核对要交给"):
            phase=12
            click("dismiss")
            click("cx-stop")
        case 12 where text.contains("停止读取并清除"):
            phase=13
            click("cx-confirm")
        case 13 where text.contains("从现有会话开始"):
            precondition(!text.contains("请确认效果"))
            print("PASS discovery, consent, Skill, foreground delta, 420px, file clues, AI preview, revoke")
            NSApp.terminate(nil)
        default:break
        }
    }
}
