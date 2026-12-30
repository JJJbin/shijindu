// Separate test harness, never bundled in the distributed app.
let testHome = URL(fileURLWithPath:ProcessInfo.processInfo.environment["HOME"]!)
let configURL = testHome.appendingPathComponent(".codex/config.toml")
precondition(!FileManager.default.fileExists(atPath:configURL.path))
var counter = 0
var phase = 0
let timer = Timer.scheduledTimer(withTimeInterval:0.4,repeats:true) { _ in
    counter += 1
    if counter > 70 {print("timeout",phase);exit(2)}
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
            NSApp.terminate(nil)
        default:break
        }
    }
}
