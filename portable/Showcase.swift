let root = URL(fileURLWithPath:ProcessInfo.processInfo.environment["HOME"]!)
precondition(!FileManager.default.fileExists(atPath:root.appendingPathComponent("Library/Application Support/Shijindu").path))
precondition(ReleaseLookup.repository("https://github.com/example/demo/")=="example/demo")
for value in ["https://github.com.evil.invalid/a/b","https://github.com/a/b?q=1","../foo","x/y/z","a/b#ref","a/b.git","file:///a/b"] {
    precondition(ReleaseLookup.repository(value)==nil)
}
func sample(_ version:String,_ pre:Bool=false)->Bool? {
    let data=try! JSONSerialization.data(withJSONObject:["tag_name":version,"prerelease":pre,"draft":false])
    return ReleaseLookup.result(data,current:"2.6.0")?.1
}
precondition(sample("v2.10.0")==true && sample("2.6.0")==false && sample("v1.2.9")==false)
precondition(sample("v2.6.0",true)==nil && sample("v2.6.0-rc")==nil)
print("Offline release comparison and repository input OK")
let samples = root.appendingPathComponent(".codex/sessions")
try! FileManager.default.createDirectory(at:samples,withIntermediateDirectories:true)
for (i,example) in [
    ("报名网站","检查手机端的活动报名表单","已修复窄屏按钮遮挡。请确认报名成功页的文案。"),
    ("邀请邮件","准备报名成功后的确认邮件","已完成模板和预览，见 welcome.html。"),
    ("报名网站","导出参加活动的名单","正在整理导出字段，下一步检查重复记录。"),
    ("活动海报","确定海报上的活动时间","缺少权限，无法继续查看日程。")
].enumerated(){
    var data=Data()
    for (type,payload) in [
        ("session_meta",["id":"sample-\(i)","cwd":"/Demo/"+example.0]),
        ("event_msg",["type":"user_message","message":example.1]),
        ("event_msg",["type":"agent_message","message":example.2])
    ] {
        let entry:[String:Any]=["type":type,"payload":payload,"timestamp":"2026-12-2\(9-i)T08:20:00Z"]
        data.append(try! JSONSerialization.data(withJSONObject:entry))
        data.append(10)
    }
    try! data.write(to:samples.appendingPathComponent("rollout-\(i).jsonl"))
}
var taking=false
var index=0
var sized=false
let timer=Timer.scheduledTimer(withTimeInterval:1.0,repeats:true){_ in
    guard let view=delegate.web,!taking else{return}
    if !sized {delegate.window.setContentSize(NSSize(width:1100,height:770));sized=true;return}
    taking=true
    view.evaluateJavaScript("document.body.innerText"){ value,_ in
        guard let text=value as? String,text.contains(["从旧 Mac 恢复","发现 3 个项目目录","请确认报名成功页","按项目职责查看"][index]) else{taking=false;return}
        let config=WKSnapshotConfiguration()
        config.snapshotWidth=1100
        view.takeSnapshot(with:config){image,_ in
            let rep=NSBitmapImageRep(data:image!.tiffRepresentation!)!
            try! rep.representation(using:.png,properties:[:])!.write(to:root.appendingPathComponent("frame\(index).png"))
            if index==3 {print("Four isolated WebKit snapshots OK");NSApp.terminate(nil);return}
            let actions=["document.querySelector('[data-action=cx-discover]').click()","document.querySelector('[data-action=cx-all]').click();document.querySelector('[data-action=cx-select]').click()","location.hash='#projects'"]
            view.evaluateJavaScript(actions[index])
            index+=1
            taking=false
        }
    }
}
DispatchQueue.main.asyncAfter(deadline:.now()+30){print("timeout",index);exit(2)}
