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
var previousHost:Int32=0
var restartsChecked=0
var activated=Date()
let timer = Timer.scheduledTimer(withTimeInterval:0.4,repeats:true) { _ in
    counter += 1
    if counter > 460 {print("timeout",phase);delegate.web.evaluateJavaScript("document.body.innerText.slice(0,400)"){s,_ in print(s ?? "");exit(2)};return}
    guard let web = delegate.web else { return }
    web.evaluateJavaScript("document.body?.innerText || ''") { value, error in
        guard let text = value as? String else {return}
        func click(_ name:String) {web.evaluateJavaScript("document.querySelector('[data-action=\(name)]').click()")}
        switch phase {
        case 0 where text.contains("连接 Codex 项目") && text.contains("从旧 Mac 恢复"):
            phase=1
            click("hide-guide")
        case 1 where text.contains("工作概览"):
            phase=31
            click("home-manage")
        case 31 where text.contains("导出备份") && text.contains("恢复或迁移") && text.contains("接入 Codex MCP"):
            phase=45
            click("health")
        case 45 where text.contains("运行自检") && text.contains("数据库") && text.contains("关闭窗口后"):
            phase=46
            web.evaluateJavaScript("document.querySelector('dialog').scrollWidth<=document.querySelector('dialog').clientWidth+1") { value,_ in
                precondition(value as? Bool == true)
                print("PASS health and backup controls")
                click("dismiss")
                click("home-manage")
            }
        case 46 where text.contains("导出备份") && text.contains("入门指引"):
            phase=2
            click("show-guide")
        case 2 where text.contains("从旧 Mac 恢复") && text.contains("其他开始方式"):
            phase=3
            let dir=testHome.appendingPathComponent("示例项目")
            try! FileManager.default.createDirectory(at:dir,withIntermediateDirectories:true)
            click("setup")
        case 3 where text.contains("1 个项目已连接") && FileManager.default.fileExists(atPath:configURL.path):
            phase=32
            click("home-manage")
        case 32 where text.contains("MCP 已接入"):
            click("dismiss")
            precondition(FileManager.default.fileExists(atPath:testHome.appendingPathComponent("示例项目/AGENTS.md").path))
            phase=5
            web.evaluateJavaScript("location.hash='#projects'")
        case 5 where text.contains("项目详情"):
            phase=43
            web.evaluateJavaScript("location.hash='#review'")
        case 43 where text.contains("日周回顾") && text.contains("生成回顾"):
            phase=44
            web.evaluateJavaScript("location.hash='#projects'")
        case 44 where text.contains("项目详情"):
            phase=38
            web.evaluateJavaScript("document.querySelector('.project-open').click()")
        case 38 where text.contains("读取情况与项目设置"):
            phase=39
            web.evaluateJavaScript("document.querySelector('.project-settings').open=true")
        case 39 where text.contains("预览 Agent 规则") && text.contains("更换目录"):
            print("PASS WebKit onboarding, hide and restore guide, MCP registration, project initialization controls")
            phase=40
            web.evaluateJavaScript("location.hash='#projects'")
        case 40 where text.contains("项目详情"):
            phase=6
            try! FileManager.default.createDirectory(at:sampleURL.deletingLastPathComponent(),withIntermediateDirectories:true)
            appendSample("session_meta",["id":"example","cwd":testHome.appendingPathComponent("示例项目").path])
            appendSample("event_msg",["type":"user_message","message":"请检查活动报名网站的窄屏显示"])
            for i in 1...7 {
                appendSample("event_msg",["type":"agent_message","message":"存档示例第\(i)轮"])
                appendSample("event_msg",["type":"user_message","message":"继续核对第\(i)项"])
            }
            appendSample("event_msg",["type":"agent_message","message":"正在检查手机布局"])
            click("cx-discover")
        case 6 where text.contains("发现 1 个项目目录"):
            precondition(!text.contains("检查手机布局"))
            phase=7
            click("cx-all")
            click("cx-select")
        case 7 where text.contains("正在检查手机布局"):
            phase=33
            web.evaluateJavaScript("location.hash='#today'")
        case 33 where text.contains("最近进展") && text.contains("正在检查手机布局"):
            phase=34
            web.evaluateJavaScript("document.querySelector('[data-action=home-filter][data-id=note]').click()")
        case 34 where text.contains("暂无简报记录"):
            phase=35
            web.evaluateJavaScript("document.querySelector('[data-action=home-filter][data-id=talk]').click()")
        case 35 where text.contains("正在检查手机布局"):
            phase=36
            click("home-read")
        case 36 where text.contains("查看项目会话"):
            phase=37
            click("cx-project-open")
        case 37 where text.contains("Codex 进展") && text.contains("正在检查手机布局"):
            print("PASS home, filters, summary and project drill-down")
            phase=15
            web.evaluateJavaScript("document.querySelector('[name=cx-query]').value='存档示例第1轮';document.querySelector('[data-action=cx-search]').click();document.querySelector('[data-topic]').open=true")
        case 15 where text.contains("存档示例第1轮") && text.contains("匹配的历史摘要"):
            print("PASS search earlier than the last four turns")
            phase=16
            click("cx-reset")
            web.evaluateJavaScript("document.querySelector('[data-action=cx-digest][data-id=needs]').click()")
        case 16 where text.contains("复核所选分组"):
            phase=17
            web.evaluateJavaScript("document.querySelector('[name=digest-pick]').click();document.querySelector('[data-action=cx-packet]').click()")
        case 17 where text.contains("复核前检查内容"):
            phase=18
            click("cx-split")
        case 18 where text.contains("核对新的分组"):
            phase=19
            click("cx-apply-plan")
        case 19 where text.contains("撤销最近分组"):
            phase=20
            click("cx-undo-plan")
        case 20 where !text.contains("撤销最近分组"):
            phase=21
            web.evaluateJavaScript("document.querySelector('[data-action=cx-digest][data-id=lessons]').click()")
        case 21 where text.contains("项目经验"):
            phase=22
            delegate.window.setContentSize(NSSize(width:420,height:700))
            web.evaluateJavaScript("document.querySelector('[data-action=cx-digest][data-id=review]').click()")
        case 22 where text.contains("查看范围和预计用量"):
            phase=23
            click("cx-queue-plan")
        case 23 where text.contains("确认持续自动整理"):
            phase=24
            web.evaluateJavaScript("!!document.querySelector('dialog [data-action=cx-queue-enable]') && document.querySelector('[name=queue-size]').value==='24' && document.querySelector('[name=queue-daily]').value==='24' && document.documentElement.scrollWidth<=window.innerWidth && document.querySelector('dialog').scrollWidth<=document.querySelector('dialog').clientWidth+1") { value,_ in
                precondition(value as? Bool == true)
                click("dismiss")
            }
        case 24 where !text.contains("确认持续自动整理"):
            phase=41
            print("PASS needs, preview, apply, undo, lessons and opt-in review at 420px")
            web.evaluateJavaScript("document.querySelector('[data-action=cx-digest][data-id=sessions]').click()")
            delegate.window.setContentSize(NSSize(width:420,height:700))
            click("cx-settings")
        case 41 where text.contains("启用 MCP 和 Skill"):
            phase=8
            click("cx-bridge")
        case 8 where FileManager.default.fileExists(atPath:testHome.appendingPathComponent(".codex/skills/shijindu-progress/SKILL.md").path):
            phase=9
            activated=Date()
            appendSample("event_msg",["type":"agent_message","message":"已完成。请确认效果。见 mobile.pdf"])
            delegate.applicationDidBecomeActive(Notification(name:NSApplication.didBecomeActiveNotification))
        case 9 where text.contains("请确认效果"):
            print("Foreground delta seconds",Date().timeIntervalSince(activated))
            guard Date().timeIntervalSince(activated)<12 else {exit(3)}
            phase=14
            delegate.keepRunning=true
            delegate.window.close()
            precondition(!delegate.window.isVisible && delegate.process.isRunning)
            appendSample("event_msg",["type":"agent_message","message":"已修复按钮，见 mobile.pdf，周期检查通过"])
        case 14 where text.contains("周期检查通过"):
            precondition(!delegate.window.isVisible && delegate.process.isRunning)
            delegate.presentWindow()
            delegate.keepRunning=false
            print("PASS periodic update while window closed, reopen same service")
            phase=10
            web.evaluateJavaScript("""
                JSON.stringify([innerWidth,document.documentElement.scrollWidth,
                  [...document.querySelectorAll('body *')].filter(e=>e.getBoundingClientRect().right>innerWidth+1)
                    .map(e=>[e.tagName,e.className,Math.round(e.getBoundingClientRect().right)]).slice(0,20)])
                """) { value,error in
                guard let text=value as? String,
                      let sizes=try? JSONSerialization.jsonObject(with:Data(text.utf8)) as? [Any],
                      let width=sizes[0] as? Int,let content=sizes[1] as? Int else {exit(5)}
                print("Window sizes",text)
                guard width<=430 && content<=width else {exit(6)}
                web.evaluateJavaScript("document.querySelector('[data-topic]').open=true")
            }
        case 10 where text.contains("提到的文件"):
            phase=11
            click("cx-assist")
        case 11 where text.contains("先核对要交给"):
            phase=42
            click("dismiss")
            click("cx-settings")
        case 42 where text.contains("停止并清除摘要"):
            phase=12
            click("cx-stop")
        case 12 where text.contains("停止读取并清除"):
            phase=13
            click("cx-confirm")
        case 13 where text.contains("从现有会话开始"):
            precondition(!text.contains("请确认效果"))
            print("PASS discovery, consent, Skill, foreground delta, 420px, file clues, AI preview, revoke")
            phase=47
            previousHost=delegate.process.processIdentifier
            delegate.process.terminate()
        case 47 where delegate.process.isRunning && previousHost != delegate.process.processIdentifier && text.contains("各项目") && delegate.origin != nil:
            phase=48
            delegate.health()
        case 48 where text.contains("已恢复") && text.contains("运行自检"):
            restartsChecked+=1
            if restartsChecked<2 {
                previousHost=delegate.process.processIdentifier
                phase=47
                delegate.process.terminate()
            } else {
                print("PASS two service restarts and health after interruptions")
                NSApp.terminate(nil)
            }
        default:break
        }
    }
}
