let root = URL(fileURLWithPath:ProcessInfo.processInfo.environment["HOME"]!)
precondition(!FileManager.default.fileExists(atPath:root.appendingPathComponent("Library/Application Support/Shijindu").path))
precondition(ReleaseLookup.repository("https://github.com/example/demo/")=="example/demo")
for value in ["https://github.com.evil.invalid/a/b","https://github.com/a/b?q=1","../foo","x/y/z","a/b#ref","a/b.git","file:///a/b"] {
    precondition(ReleaseLookup.repository(value)==nil)
}
func sample(_ version:String,_ pre:Bool=false)->Bool? {
    let data=try! JSONSerialization.data(withJSONObject:["tag_name":version,"prerelease":pre,"draft":false])
    return ReleaseLookup.result(data,current:"1.4.0")?.1
}
precondition(sample("v1.10.0")==true && sample("1.4.0")==false && sample("v1.2.9")==false)
precondition(sample("v1.4.0",true)==nil && sample("v1.4.0-rc")==nil)
print("Offline release comparison and repository input OK")
var taking=false
var index=0
let timer=Timer.scheduledTimer(withTimeInterval:1.0,repeats:true){_ in
    guard let view=delegate.web,!taking else{return}
    taking=true
    view.evaluateJavaScript("document.body.innerText"){ value,_ in
        guard let text=value as? String,text.contains(["从旧 Mac 恢复","记下来","连接 Codex 项目","按项目职责查看"][index]) else{taking=false;return}
        let config=WKSnapshotConfiguration()
        config.snapshotWidth=1100
        view.takeSnapshot(with:config){image,_ in
            let rep=NSBitmapImageRep(data:image!.tiffRepresentation!)!
            try! rep.representation(using:.png,properties:[:])!.write(to:root.appendingPathComponent("frame\(index).png"))
            if index==3 {print("Four empty-state WebKit snapshots OK");NSApp.terminate(nil);return}
            let actions=["document.querySelector('[data-action=capture]').click()","document.querySelector('[data-action=dismiss]').click()","location.hash='#projects'"]
            view.evaluateJavaScript(actions[index])
            index+=1
            taking=false
        }
    }
}
DispatchQueue.main.asyncAfter(deadline:.now()+30){print("timeout",index);exit(2)}
