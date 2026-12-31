import Cocoa
import WebKit
import ServiceManagement

final class Progress: NSObject, NSApplicationDelegate, WKNavigationDelegate, WKScriptMessageHandler {
    let host = Bundle.main.bundleURL.appendingPathComponent("Contents/MacOS/ProgressHost")
    var input = Pipe()
    var process = Process()
    var quitting = false
    var restarting = false
    var retries = 0
    var lastRestart = Date.distantPast
    var safetyFailure = false
    var keepRunning = UserDefaults.standard.bool(forKey:"keepRunning")
    var backgroundItem: NSMenuItem!
    var loginItem: NSMenuItem!
    var web: WKWebView!
    var window: NSWindow!
    var origin: URL?
    var token = ""
    var busy = false
    func applicationDidFinishLaunching(_ notification:Notification) {
        let menu = NSMenu()
        let app = NSMenu()
        app.autoenablesItems=false
        app.addItem(withTitle:"检查更新…",action:#selector(checkUpdate(_:)),keyEquivalent:"").target=self
        app.addItem(withTitle:"隐藏拾进度", action:#selector(NSApplication.hide(_:)),keyEquivalent:"h")
        app.addItem(withTitle:"退出拾进度", action:#selector(NSApplication.terminate(_:)),keyEquivalent:"q")
        menu.addItem(withTitle:"拾进度",action:nil,keyEquivalent:"").submenu=app
        let edit = NSMenu(title:"编辑")
        for (name,cmd,key) in [("撤销","undo:","z"),("剪切","cut:","x"),("复制","copy:","c"),("粘贴","paste:","v"),("全选","selectAll:","a")] {
            edit.addItem(withTitle:name,action:Selector(cmd),keyEquivalent:key)
        }
        menu.addItem(withTitle:"编辑",action:nil,keyEquivalent:"").submenu=edit
        let project = NSMenu(title:"项目")
        for (name,sel,key) in [("连接 Codex 项目…",#selector(setup),""),("添加项目…",#selector(add),"o"),("接入 Codex MCP",#selector(connect),""),("显示数据目录",#selector(dataFolder),""),("刷新",#selector(reloadPage),"r"),("关闭窗口",#selector(closeWindow),"w")] {
            project.addItem(withTitle:name,action:sel,keyEquivalent:key).target=self
        }
        menu.addItem(withTitle:"项目",action:nil,keyEquivalent:"").submenu=project
        let data = NSMenu(title:"数据")
        for (name,sel) in [("导出个人记录文本…",#selector(exportNotes)),("导出备份…",#selector(backup)),("从备份恢复或迁移…",#selector(restore)),("显示数据目录",#selector(dataFolder)),("显示入门指引",#selector(guide))] {
            data.addItem(withTitle:name,action:sel,keyEquivalent:"").target=self
        }
        menu.addItem(withTitle:"数据",action:nil,keyEquivalent:"").submenu=data
        let preferences=NSMenu(title:"运行")
        preferences.addItem(withTitle:"运行自检…",action:#selector(health),keyEquivalent:",").target=self
        backgroundItem=preferences.addItem(withTitle:"关闭窗口后继续整理",action:#selector(toggleBackground),keyEquivalent:"")
        backgroundItem.target=self
        backgroundItem.state=keepRunning ? .on : .off
        loginItem=preferences.addItem(withTitle:"登录时启动",action:#selector(toggleLogin),keyEquivalent:"")
        loginItem.target=self
        loginItem.state=loginEnabled ? .on : .off
        preferences.addItem(withTitle:"显示自动备份",action:#selector(showCopies),keyEquivalent:"").target=self
        menu.addItem(withTitle:"运行",action:nil,keyEquivalent:"").submenu=preferences
        NSApp.mainMenu=menu
        window=NSWindow(contentRect:NSRect(x:0,y:0,width:1100,height:756),styleMask:[.titled,.closable,.resizable,.miniaturizable],backing:.buffered,defer:false)
        window.minSize=NSSize(width:420,height:480)
        window.title="拾进度 · 单机版"
        window.isReleasedWhenClosed=false
        window.center()
        window.setFrameAutosaveName("ProgressWindow")
        let config=WKWebViewConfiguration()
        config.websiteDataStore = .nonPersistent()
        config.userContentController.add(self,name:"desktop")
        web=WKWebView(frame:.zero,configuration:config)
        web.navigationDelegate=self
        web.allowsBackForwardNavigationGestures=true
        window.contentView=web
        let login = NSAppleEventManager.shared().currentAppleEvent?.paramDescriptor(forKeyword:keyAEPropData)?.enumCodeValue == keyAELaunchedAsLogInItem
        if !(login && keepRunning) { presentWindow() }
        DispatchQueue.global(qos:.utility).async {
            let saved=self.run(["safety-copy"]).0
            DispatchQueue.main.async {
                self.safetyFailure = !saved
                if !saved {
                    self.presentWindow()
                    if !self.confirm("自动备份失败","旧备份保持不变。继续打开前建议检查磁盘空间。","仍然打开"){
                        NSApp.terminate(nil)
                        return
                    }
                }
                self.startService()
            }
        }
        Timer.scheduledTimer(withTimeInterval:3600,repeats:true){[weak self] _ in
            guard let self=self, !self.busy else{return}
            DispatchQueue.global(qos:.utility).async {
                let saved=self.run(["safety-copy"]).0
                DispatchQueue.main.async {self.safetyFailure = !saved}
            }
        }
    }
    func startService(){
        guard !quitting else{return}
        restarting=false
        process=Process()
        input=Pipe()
        let current=process
        let output=Pipe()
        process.standardInput=input
        process.standardOutput=output
        process.executableURL=host
        process.arguments=["serve"]
        current.terminationHandler={ [weak self] ended in
            DispatchQueue.main.async {
                guard let self=self, self.process === ended, !self.quitting, !self.restarting else{return}
                self.recover()
            }
        }
        do {try process.run()} catch { recover();return }
        DispatchQueue.global().async {
            let data=output.fileHandleForReading.availableData
            let parts=String(decoding:data,as:UTF8.self).split(separator:" ")
            DispatchQueue.main.async {
                guard self.process === current, !self.restarting, !self.quitting else{return}
                guard parts.count==2,let url=URL(string:String(parts[0])),url.host=="127.0.0.1",url.port != nil else { self.recover();return }
                self.origin=url
                self.token=String(parts[1]).trimmingCharacters(in:.whitespacesAndNewlines)
                self.reloadPage()
            }
        }
    }
    func recover(){
        guard !restarting, !quitting else{return}
        restarting=true
        origin=nil
        if process.isRunning {process.terminate()}
        if Date().timeIntervalSince(lastRestart)>300 { retries=0 }
        lastRestart=Date()
        retries+=1
        if retries>3 {failure();return}
        DispatchQueue.main.asyncAfter(deadline:.now()+Double(retries)){self.startService()}
    }
    func presentWindow(){
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps:true)
    }
    func applicationShouldHandleReopen(_ sender:NSApplication,hasVisibleWindows flag:Bool)->Bool{
        if !flag { presentWindow();web.evaluateJavaScript("window.dispatchEvent(new Event('sj-active'))") }
        return true
    }
    var loginEnabled:Bool {
        guard Bundle.main.bundleIdentifier=="local.shijindu.personal" else{return false}
        return SMAppService.mainApp.status == .enabled
    }
    @objc func toggleLogin(){
        guard Bundle.main.bundleIdentifier=="local.shijindu.personal" else{return}
        let service=SMAppService.mainApp
        if service.status == .requiresApproval { SMAppService.openSystemSettingsLoginItems(); return }
        do {
            if loginEnabled {try service.unregister()}
            else if confirm("登录时启动拾进度？","将在这台 Mac 的登录项中登记拾进度。已授权且未暂停的整理任务会继续运行。","允许启动"){
                try service.register()
                if service.status == .requiresApproval {SMAppService.openSystemSettingsLoginItems()}
            }
        } catch {announce((false,"登录项未变更。请从系统设置中检查登录项。"))}
        loginItem.state=loginEnabled ? .on : .off
    }
    @objc func toggleBackground(){
        if !keepRunning && !confirm("关闭窗口后继续整理？","已授权的任务可以在后台调用 Codex，并沿用现有用量上限。可在深度整理页暂停，或按 ⌘Q 退出。","继续整理"){return}
        setBackground(!keepRunning)
    }
    func setBackground(_ enabled:Bool){
        keepRunning=enabled
        UserDefaults.standard.set(enabled,forKey:"keepRunning")
        backgroundItem.state=enabled ? .on : .off
    }
    @objc func showCopies(){
        let dir=ProcessInfo.processInfo.environment["HOME"] ?? NSHomeDirectory()
        let folder=URL(fileURLWithPath:dir).appendingPathComponent("Library/Application Support/Shijindu-Automatic")
        if !NSWorkspace.shared.open(folder){announce((false,"尚无自动备份。可以先导出一份手动备份。"))}
    }
    func usage() -> String {
        let ps=Process(), pipe=Pipe()
        ps.executableURL=URL(fileURLWithPath:"/bin/ps")
        ps.arguments=["-axo","rss=,comm="]
        ps.standardOutput=pipe
        guard (try? ps.run()) != nil else {return "无法读取"}
        let rows=String(decoding:pipe.fileHandleForReading.readDataToEndOfFile(),as:UTF8.self)
        ps.waitUntilExit()
        let prefix=host.deletingLastPathComponent().path+"/"
        let values=rows.split(separator:"\n").compactMap{ row -> Int? in
            let fields=row.trimmingCharacters(in:.whitespaces).split(separator:" ",maxSplits:1)
            guard fields.count==2, String(fields[1]).trimmingCharacters(in:.whitespaces).hasPrefix(prefix) else{return nil}
            return Int(fields[0])
        }
        return values.isEmpty ? "未采集" : "\(values.count) 个进程 · \(values.reduce(0,+)/1024) MiB"
    }
    @objc func health(){
        presentWindow()
        DispatchQueue.global(qos:.userInitiated).async {
            let out=self.run(["diagnose"])
            let usage=self.usage()
            let checks=(try? JSONSerialization.jsonObject(with:Data(out.1.utf8))) as? [String:String] ?? ["自检":"需检查"]
            DispatchQueue.main.async {
                var info=checks
                info["应用及组件 RSS"]=usage
                info["关闭窗口后"]=self.keepRunning ? "继续运行":"退出应用"
                info["登录时启动"]=self.loginEnabled ? "已开启":"未开启"
                info["内置服务"]=self.retries>0 ? "已恢复 · 近期重启 "+String(self.retries)+" 次":"运行中"
                if self.safetyFailure {info["本机自动备份"]="最近备份失败，请检查剩余空间"}
                self.web.callAsyncJavaScript("window.showHealth(info)",arguments:["info":info],in:nil,in:.page,completionHandler:nil)
            }
        }
    }
    func failure(){
        let alert=NSAlert()
        alert.messageText="拾进度启动失败"
        alert.informativeText="请确认应用完整、已复制到本机，且当前用户可写入应用支持目录。"
        alert.addButton(withTitle:"退出")
        alert.addButton(withTitle:"查看自动备份")
        if alert.runModal() == .alertSecondButtonReturn {showCopies()}
        NSApp.terminate(nil)
    }
    func run(_ args:[String]) -> (Bool,String) {
        let p=Process(), pipe=Pipe()
        p.executableURL=host
        p.arguments=args
        p.standardOutput=pipe
        do {try p.run()} catch {return (false,"无法运行内置组件。")}
        let out=pipe.fileHandleForReading.readDataToEndOfFile()
        p.waitUntilExit()
        return (p.terminationStatus==0,String(decoding:out,as:UTF8.self).trimmingCharacters(in:.whitespacesAndNewlines))
    }
    @objc func closeWindow(){window.close()}
    @objc func dataFolder(){
        let dir=ProcessInfo.processInfo.environment["HOME"] ?? NSHomeDirectory()
        NSWorkspace.shared.open(URL(fileURLWithPath:dir).appendingPathComponent("Library/Application Support/Shijindu"))
    }
    @objc func reloadPage(){
        guard let url=origin else{return}
        var req=URLRequest(url:url)
        req.setValue("Bearer "+token,forHTTPHeaderField:"Authorization")
        web.load(req)
    }
    func announce(_ result:(Bool,String)) {
        let message=result.1.isEmpty ? "请检查本机配置。" : result.1
        web.callAsyncJavaScript("await window.progressChange(message, connected)",arguments:["message":message,"connected":run(["status"]).1=="on"],in:nil,in:.page,completionHandler:nil)
    }
    func confirm(_ title:String,_ details:String,_ action:String)->Bool {
        let a=NSAlert()
        a.messageText=title
        a.informativeText=details
        a.addButton(withTitle:"取消")
        a.addButton(withTitle:action)
        return a.runModal() == .alertSecondButtonReturn
    }
    func longTask(_ args:[String], completion:@escaping ((Bool,String))->Void) {
        guard !busy else {return}
        busy=true
        window.standardWindowButton(.closeButton)?.isEnabled=false
        window.title="拾进度 · 正在处理本机数据，请稍候"
        web.isHidden=true
        DispatchQueue.global(qos:.userInitiated).async {
            let value=self.run(args)
            DispatchQueue.main.async {
                self.busy=false
                self.window.standardWindowButton(.closeButton)?.isEnabled=true
                self.window.title="拾进度 · 单机版"
                self.web.isHidden=false
                completion(value)
            }
        }
    }
    func applicationShouldTerminate(_ sender:NSApplication) -> NSApplication.TerminateReply {
        return busy ? .terminateCancel : .terminateNow
    }
    @objc func guide(){announce(run(["guide","show"]))}
    @objc func exportNotes(){
        let panel=NSSavePanel()
        panel.nameFieldStringValue="拾进度-个人记录.txt"
        panel.message="包含全部个人想法、需求及成果摘要，含归档项。仅供阅读，不能用于恢复。请选择新文件名。"
        if panel.runModal() == .OK, let url=panel.url {
            longTask(["export",url.path]) { self.announce($0) }
        }
    }
    @objc func backup(){
        let panel=NSSavePanel()
        let format=DateFormatter()
        format.dateFormat="yyyyMMdd-HHmmss"
        panel.nameFieldStringValue="拾进度-"+format.string(from:Date())+".sjbackup"
        panel.message="包含个人记录、项目路径、简报、原卡摘要和本机附件。文件未加密，请选私密位置和新的文件名。"
        if panel.runModal() == .OK, let url=panel.url {
            longTask(["backup",url.path]) { self.announce($0) }
        }
    }
    @objc func restore(){
        let panel=NSOpenPanel()
        panel.message="只选自己导出的 .sjbackup 备份。下一步会先检查内容。"
        panel.prompt="预览备份"
        if panel.runModal() == .OK, let url=panel.url {
            longTask(["inspect",url.path]) { result in
                let values=result.1.split(separator:"\n",maxSplits:1)
                guard result.0, values.count==2 else {self.announce(result);return}
                let info=String(values[1])+"\n\n恢复会替换当前个人库，不合并。替换前会自动导出当前数据。请暂停 Codex 写入。恢复后需重新选择项目目录，不会覆盖 Codex 配置或原项目。"
                guard self.confirm("确认恢复这份备份？",info,"备份当前数据并恢复") else{return}
                self.longTask(["restore",url.path,String(values[0])]) { outcome in
                    if outcome.0 {
                        let a=NSAlert()
                        a.messageText="已恢复个人库"
                        a.informativeText=outcome.1
                        a.runModal()
                        self.reloadPage()
                    } else {self.announce(outcome)}
                }
            }
        }
    }
    func rules(_ id:String){
        let value=run(["preview",id])
        let fields=value.1.split(separator:"\n",maxSplits:2)
        guard value.0,fields.count==3 else {announce(value);return}
        let action=String(fields[1])
        guard confirm(action+"项目进度指引？",String(fields[2])+"\n\n这会修改项目中的 AGENTS.md。仅在有权修改该文件时确认。",action+"规则") else {return}
        announce(run(["rules",id,String(fields[0])]))
    }
    func relink(_ id:String,_ label:String,_ index:Bool){
        let panel=NSOpenPanel()
        panel.canChooseDirectories=true
        panel.canChooseFiles=false
        panel.allowsMultipleSelection=false
        panel.message="为「"+label+"」重新选择文件夹。将允许此目录及子目录的 Codex 访问原记录。"+(index ? "同时读取标准在办索引和原卡。" : "仅接收简报。")
        panel.prompt="关联并授权"
        if panel.runModal() == .OK,let url=panel.url {
            announce(run(["add",url.path,index ? "index":"reports",id]))
        }
    }
    @objc func connect(){announce(run(["connect"]))}
    @objc func setup(){
        let panel=NSOpenPanel()
        panel.canChooseDirectories=true
        panel.canChooseFiles=false
        panel.allowsMultipleSelection=false
        panel.prompt="授权并接入 Codex"
        panel.message="选择在 Codex 中打开的项目。将登记本机 MCP，允许该目录和子目录的 Codex 查询本项目及提交简报。不会读取历史会话。项目规则需另行确认。"
        if panel.runModal() == .OK, let url=panel.url {
            setupFolder(url)
        }
    }
    func setupFolder(_ url:URL){
        let result=run(["setup",url.path])
        guard result.0 else {announce(result);return}
        let preview=run(["preview",result.1])
        let fields=preview.1.split(separator:"\n",maxSplits:2)
        let done="已接入。请在该项目新开 Codex 会话。"
        guard preview.0, fields.count==3 else {
            announce((true,done+"无法设置自动简报。"+preview.1));return
        }
        if fields[1]=="移除" {announce((true,done+"已保留原有进度规则。"));return}
        let details="仅在你有权修改项目时启用。将"+String(fields[1])+"下方规则。取消后仍可手动提交简报。\n\n"+String(fields[2])
        guard confirm("已连接。让 Codex 主动汇报进展？",details,"启用自动简报") else {
            announce((true,done+"未修改项目规则。"));return
        }
        let saved=run(["rules",result.1,String(fields[0])])
        announce((saved.0,done+saved.1))
    }
    @objc func add(){
        let panel=NSOpenPanel()
        panel.canChooseDirectories=true
        panel.canChooseFiles=false
        panel.allowsMultipleSelection=false
        panel.prompt="添加项目"
        panel.message="允许该目录及其子目录的 Codex 访问本项目。默认仅接收进度简报。"
        let index=NSButton(checkboxWithTitle:"另读取 work_tracker 中的在办索引及其原卡",target:nil,action:nil)
        panel.accessoryView=index
        panel.isAccessoryViewDisclosed=true
        if panel.runModal() == .OK, let dir=panel.url {
            announce(run(["add",dir.path,index.state == .on ? "index" : "reports"]))
        }
    }
    func userContentController(_ controller:WKUserContentController,didReceive message:WKScriptMessage) {
        guard message.frameInfo.isMainFrame,let url=message.frameInfo.request.url,
              url.host=="127.0.0.1",url.port==origin?.port else{return}
        guard !busy else {return}
        if let body=message.body as? [String:Any],let id=body["id"] as? String {
            if body["action"] as? String == "rules" {rules(id)}
            if body["action"] as? String == "relink",let label=body["label"] as? String,let index=body["index"] as? Bool {relink(id,label,index)}
            return
        }
        switch message.body as? String {
        case "hide-guide":announce(run(["guide","hide"]))
        case "show-guide":guide()
        case "health":health()
        case "copies":showCopies()
        case "background":toggleBackground();health()
        case "login":toggleLogin();health()
        case "backup":backup()
        case "restore":restore()
        case "bridge":
            let preview=run(["bridge-preview"])
            guard preview.0 else {announce(preview);return}
            let parts=preview.1.split(separator:"\n",maxSplits:1)
            guard parts.count==2 else {return}
            let text="这些目录和子目录中的 Codex 将可调用拾进度的项目工具。将在当前用户的 Codex 配置中登记 MCP 并安装或更新进度整理、经验复核两个 Skill。同时在用户 hooks.json 注册查询、测试结果、回合结束和中断钩子，需在 Codex 审核。仅在授权目录按提示查询、解析测试命令与输出，自动更新匹配经验。保存脱敏计数与验证指纹，不保存命令、输出或原始提示。允许通过 MCP 查询脱敏历史候选，用简报明确引用的项目内验证文件复核并保存经验。不会改动项目文件。权限独立于会话读取。\n\n"+String(parts[1])
            if confirm("启用项目简报？",text,"启用 MCP 和 Skill"){announce(run(["bridge",String(parts[0])]))}
        case "remove-skill":
            if confirm("移除配套 Skill？","移除原版进度与经验 Skill 和配套查询钩子，停用经验工具，保留已有记录。MCP 和项目授权保留。","移除"){announce(run(["remove-skill"]))}
        case "setup":setup()
        case "add":add()
        case "connect":connect()
        default:break
        }
    }
    func applicationShouldTerminateAfterLastWindowClosed(_ sender:NSApplication)->Bool{!keepRunning}
    func applicationWillTerminate(_ notification:Notification){
        quitting=true
        try? input.fileHandleForWriting.close()
        if process.isRunning {process.terminate()}
    }
    func applicationDidBecomeActive(_ notification:Notification){
        web?.evaluateJavaScript("window.dispatchEvent(new Event('sj-active'))")
    }
    func webView(_ webView:WKWebView,didFinish navigation:WKNavigation!){
        if safetyFailure {announce((false,"自动备份失败，请在「运行自检」中检查。"))}
        web.evaluateJavaScript("window.progressStatus(\(run(["status"]).1=="on" ? "true":"false"))")
    }
    func webView(_ webView:WKWebView,decidePolicyFor action:WKNavigationAction,decisionHandler:@escaping (WKNavigationActionPolicy)->Void){
        if let url=action.request.url {
            if url.scheme=="http" && url.host=="127.0.0.1" && url.port==origin?.port && url.path=="/" && action.targetFrame != nil {
                decisionHandler(.allow);return
            }
            if action.navigationType == .linkActivated && url.scheme=="https" {NSWorkspace.shared.open(url)}
        }
        decisionHandler(.cancel)
    }
}
let delegate=Progress()
let app=NSApplication.shared
app.delegate=delegate
app.setActivationPolicy(.regular)
app.run()
