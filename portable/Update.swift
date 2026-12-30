import Cocoa

final class ReleaseLookup: NSObject, URLSessionTaskDelegate, @unchecked Sendable {
    static func repository(_ text:String) -> String? {
        var s=text.trimmingCharacters(in:.whitespacesAndNewlines)
        let prefix="https://github.com/"
        if s.hasPrefix(prefix) { s=String(s.dropFirst(prefix.count)) }
        if s.hasSuffix("/") { s.removeLast() }
        guard s.range(of:"^[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_][A-Za-z0-9_.-]{0,99}$",options:.regularExpression) != nil, !s.hasSuffix(".git") else{return nil}
        return s
    }
    static func parts(_ tag:String)->[Int]? {
        guard tag.range(of:"^v?[0-9]{1,8}\\.[0-9]{1,8}\\.[0-9]{1,8}$",options:.regularExpression) != nil else{return nil}
        return tag.drop(while:{$0=="v"}).split(separator:".").compactMap{Int($0)}
    }
    struct Release:Decodable {let tag_name:String;let draft:Bool;let prerelease:Bool}
    static func result(_ data:Data, current:String)->(String,Bool)? {
        guard let r=try? JSONDecoder().decode(Release.self,from:data), !r.draft, !r.prerelease,
              let remote=parts(r.tag_name), let local=parts(current) else{return nil}
        return (r.tag_name,local.lexicographicallyPrecedes(remote))
    }
    func urlSession(_ session:URLSession,task:URLSessionTask,willPerformHTTPRedirection response:HTTPURLResponse,newRequest request:URLRequest,completionHandler:@escaping (URLRequest?)->Void){completionHandler(nil)}
    func lookup(_ repo:String, current:String, completion:@escaping ((String,Bool)?)->Void){
        guard Self.repository(repo)==repo, let url=URL(string:"https://api.github.com/repos/"+repo+"/releases/latest") else{completion(nil);return}
        let c=URLSessionConfiguration.ephemeral
        c.httpCookieStorage=nil
        c.urlCredentialStorage=nil
        c.urlCache=nil
        c.timeoutIntervalForResource=15
        let s=URLSession(configuration:c,delegate:self,delegateQueue:nil)
        var request=URLRequest(url:url)
        request.setValue("Shijindu",forHTTPHeaderField:"User-Agent")
        s.dataTask(with:request){ data,response,_ in
            defer {s.finishTasksAndInvalidate()}
            let ok=(response as? HTTPURLResponse)?.statusCode==200
            let result=ok ? data.flatMap{Self.result($0,current:current)} : nil
            DispatchQueue.main.async {completion(result)}
        }.resume()
    }
}
extension Progress {
    @objc func checkUpdate(_ item:NSMenuItem){
        let current=Bundle.main.object(forInfoDictionaryKey:"CFBundleShortVersionString") as? String ?? "1.4.0"
        let panel=NSAlert()
        panel.messageText="拾进度 "+current+" · 检查更新"
        panel.informativeText="请粘贴可信的拾进度 GitHub 公开仓库首页地址。点击检查后将向 GitHub 查询该仓库的最新正式版，不发送个人记录或项目配置。"
        let field=NSTextField(frame:NSRect(x:0,y:0,width:320,height:26))
        field.placeholderString="https://github.com/发布者/仓库名"
        panel.accessoryView=field
        panel.window.initialFirstResponder=field
        panel.addButton(withTitle:"取消")
        panel.addButton(withTitle:"检查")
        guard panel.runModal() == .alertSecondButtonReturn else{return}
        guard let repo=ReleaseLookup.repository(field.stringValue) else{
            let a=NSAlert();a.messageText="请输入公开仓库首页地址";a.runModal();return
        }
        item.isEnabled=false
        item.title="正在检查…"
        ReleaseLookup().lookup(repo,current:current){result in
            item.isEnabled=true
            item.title="检查更新…"
            let a=NSAlert()
            guard let (tag,newer)=result else {
                a.messageText="暂时无法确认最新版本"
                a.informativeText="请检查网络和仓库地址，或确认该项目已有公开的正式版。"
                a.runModal();return
            }
            a.messageText=newer ? "发现新版本 "+tag : "未发现更新的正式版"
            a.informativeText="当前版本 "+current+"\n"+repo+" · "+tag+"\n请核对发布者身份后再下载。"
            a.addButton(withTitle:"关闭")
            a.addButton(withTitle:"查看发布页")
            if a.runModal() == .alertSecondButtonReturn,let url=URL(string:"https://github.com/"+repo+"/releases/latest"){NSWorkspace.shared.open(url)}
        }
    }
}
