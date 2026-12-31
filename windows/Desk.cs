using System;
using System.IO;
using System.Text;
using System.Text.RegularExpressions;
using System.Diagnostics;
using System.Drawing;
using System.Collections.Generic;
using System.Threading.Tasks;
using System.Windows.Forms;
using System.Web.Script.Serialization;
using Microsoft.Win32;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

sealed partial class Desk : Form {
    const string Title = "拾进度 · Windows Beta";
    const string Prefs = @"Software\Shijindu";
    const string Login = @"Software\Microsoft\Windows\CurrentVersion\Run";
    readonly WebView2 browser = new WebView2 { Dock = DockStyle.Fill };
    readonly NotifyIcon tray = new NotifyIcon { Text=Title };
    readonly JavaScriptSerializer json = new JavaScriptSerializer();
    readonly string local = Environment.GetEnvironmentVariable("LOCALAPPDATA");
    readonly Timer hourly = new Timer { Interval=3600000 };
    Process service;
    string site;
    bool exiting, busy, keep, saved=true;
    int failures;
    DateTime lastRestart;
    static readonly string Base = AppDomain.CurrentDomain.BaseDirectory;
    static readonly string Python = Path.Combine(Base,@"runtime\python.exe");

    [STAThread] static void Main() {
        Application.EnableVisualStyles();
        try { CoreWebView2Environment.GetAvailableBrowserVersionString(); }
        catch (WebView2RuntimeNotFoundException) {
            if (MessageBox.Show("需要 Microsoft Edge WebView2 运行时。前往微软官网下载？",Title,MessageBoxButtons.YesNo)==DialogResult.Yes)
                Process.Start("https://developer.microsoft.com/microsoft-edge/webview2/");
            return;
        }
        Application.SetCompatibleTextRenderingDefault(false);
        bool first;
        using(var singleton = new System.Threading.Mutex(true,@"Local\Shijindu.Beta",out first))
        using(var reopen = new System.Threading.EventWaitHandle(false,System.Threading.EventResetMode.AutoReset,@"Local\Shijindu.Open")) {
            if (!first) { reopen.Set(); return; }
            using(var main=new Desk()) {
                var listen = new Timer {Interval=500};
                listen.Tick+=(s,e)=>{ if(reopen.WaitOne(0)) main.ShowAgain(); };
                listen.Start();
                Application.Run(main);
                listen.Dispose();
            }
        }
    }
    public Desk() {
        Text=Title;
        MinimumSize=new Size(444,540);
        ClientSize=new Size(1110,760);
        StartPosition=FormStartPosition.CenterScreen;
        Icon=Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        tray.Icon=Icon;
        tray.DoubleClick+=(s,e)=>ShowAgain();
        tray.ContextMenuStrip=new ContextMenuStrip();
        tray.ContextMenuStrip.Items.Add("打开拾进度",null,(s,e)=>ShowAgain());
        tray.ContextMenuStrip.Items.Add("退出",null,(s,e)=>Quit());
        keep=Object.Equals(Registry.GetValue(@"HKEY_CURRENT_USER\"+Prefs,"Keep",0),1);
        var bar=new MenuStrip();
        var file=new ToolStripMenuItem("项目");
        var data=new ToolStripMenuItem("数据");
        var runtime=new ToolStripMenuItem("运行");
        bar.Items.AddRange(new ToolStripItem[]{file,data,runtime});
        Item(file,"连接 Codex 项目…","setup"); Item(file,"添加项目…","add");
        Item(file,"接入本机 MCP","connect"); Item(file,"断开拾进度工具…","disconnect"); Item(file,"显示入门指引","show-guide");
        Item(data,"导出个人记录…","export"); Item(data,"导出完整备份…","backup");
        Item(data,"从备份恢复…","restore"); Item(data,"查看自动备份","copies");
        Item(runtime,"运行自检与后台设置","health"); Item(runtime,"导出脱敏诊断…","diagnostic");
        Item(runtime,"反馈问题","feedback"); Item(runtime,"查看新版本","versions");
        runtime.DropDownItems.Add("退出拾进度",null,(s,e)=>Quit());
        Controls.Add(browser); Controls.Add(bar); MainMenuStrip=bar;
        Shown+=async (s,e)=> {
            try {
                var env=await CoreWebView2Environment.CreateAsync(null,Path.Combine(local,"Shijindu","Browser"));
                await browser.EnsureCoreWebView2Async(env);
                var core=browser.CoreWebView2;
                core.Settings.AreDevToolsEnabled=false;
                core.Settings.AreDefaultContextMenusEnabled=false;
                core.Settings.AreHostObjectsAllowed=false;
                core.Settings.IsStatusBarEnabled=false;
                core.Settings.IsPasswordAutosaveEnabled=false;
                core.Settings.IsGeneralAutofillEnabled=false;
                core.NewWindowRequested+=(a,b)=>b.Handled=true;
                core.PermissionRequested+=(a,b)=>b.State=CoreWebView2PermissionState.Deny;
                core.NavigationStarting+=(a,b)=>{ if(!Trusted(b.Uri)) b.Cancel=true; };
                core.WebMessageReceived+=(a,b)=>{
                    if(!Trusted(b.Source))return;
                    var obj=json.DeserializeObject(b.WebMessageAsJson);
                    var args=obj as Dictionary<string,object>;
                    if(args!=null && args.ContainsKey("action") && args.ContainsKey("id") &&
                         Regex.IsMatch((string)args["id"],@"^[A-Za-z0-9._-]{1,100}$")) {
                        string op=args["action"] as string;
                        if(op=="relink" || op=="rules") Command(op,(string)args["id"],args.ContainsKey("index") && true.Equals(args["index"]));
                    } else if(obj is string) Command((string)obj);
                };
                await core.AddScriptToExecuteOnDocumentCreatedAsync(
                    "window.webkit={messageHandlers:{desktop:{postMessage:v=>window.chrome.webview.postMessage(v)}}};");
                core.NavigationCompleted+=async (a,b)=>{
                    if(!b.IsSuccess || exiting)return;
                    try {
                        await Script("window.progressStatus("+Connected()+")");
#if SMOKE
                        await Exercise();
#endif
                    } catch(Exception ex) { Fail(ex); }
                };
                await Backup();
                await StartService();
                hourly.Tick+=async (a,b)=>{if(!busy) await Backup();};
                hourly.Start();
            } catch(Exception ex) { Fail(ex); }
        };
        Activated+=async (s,e)=>{
            if(site!=null && browser.CoreWebView2!=null && !exiting)
                await Script("window.dispatchEvent(new Event('sj-active'))");
        };
        FormClosing+=(s,e)=>{
            if(!exiting && e.CloseReason==CloseReason.UserClosing && keep) {
                e.Cancel=true; tray.Visible=true; Hide();return;
            }
            exiting=true; hourly.Stop(); tray.Dispose();
            if(service!=null && !service.HasExited) {
                service.StandardInput.Close();
                if(!service.WaitForExit(3000)) service.Kill();
            }
        };
    }
    void Fail(Exception ex) {
#if SMOKE
        Console.Error.WriteLine(ex.ToString()); Environment.Exit(2);
#else
        MessageBox.Show("启动失败。请确认已安装 Microsoft Edge WebView2 运行时，并检查本机数据目录权限。\n"+ex.GetType().Name,Title);
        Quit();
#endif
    }
    void Quit() { exiting=true; Close(); }
    void ShowAgain() { Show(); WindowState=FormWindowState.Normal; Activate(); tray.Visible=false; }
    void Item(ToolStripMenuItem menu,string label,string op) {
        menu.DropDownItems.Add(label,null,(s,e)=>Command(op));
    }
    bool Trusted(string url) { return site!=null && url.Split('#')[0]==site+"/"; }
    Task<string> Script(string js) { return browser.CoreWebView2.ExecuteScriptAsync(js); }
    static Process Start(string[] args) {
        foreach(string s in args) if(s.Contains("\"") || s.EndsWith("\\")) throw new ArgumentException();
        var info=new ProcessStartInfo(Python,"-X utf8 -B -m desktop \""+String.Join("\" \"",args)+"\"") {
            WorkingDirectory=Base, UseShellExecute=false, CreateNoWindow=true, RedirectStandardOutput=true,
            StandardOutputEncoding=Encoding.UTF8, RedirectStandardInput=true
        };
        return Process.Start(info);
    }
    static string Run(params string[] args) {
        using(var proc=Start(args)) {
            proc.StandardInput.Close();
            string msg=proc.StandardOutput.ReadToEnd().Trim().Replace("\r\n","\n");
            proc.WaitForExit();
            if(proc.ExitCode!=0)throw new ApplicationException(msg.Length==0?"本机操作失败，请检查安装和文件权限。":msg);
            return msg;
        }
    }
    async Task Backup() {
        try {await Task.Run(()=>Run("safety-copy"));saved=true;}
        catch {saved=false;}
    }
    async Task StartService() {
        var p=Start(new[]{"serve"});
        service=p;
        string line=await p.StandardOutput.ReadLineAsync();
        if(line==null || !Regex.IsMatch(line,@"^http://127\.0\.0\.1:\d+ [A-Za-z0-9_-]+$")) throw new IOException();
        var parts=line.Split(' ');
        site=parts[0];
        var core=browser.CoreWebView2;
        var request=core.Environment.CreateWebResourceRequest(site+"/","GET",null,"Authorization: Bearer "+parts[1]+"\r\n");
        core.NavigateWithWebResourceRequest(request);
        p.Exited+=(s,e)=>{
            if(exiting || !IsHandleCreated)return;
            BeginInvoke(new Action(async ()=>{
                if(exiting || p!=service)return;
                site=null;
                if((DateTime.UtcNow-lastRestart).TotalMinutes>5) failures=0;
                lastRestart=DateTime.UtcNow;
                try {
                    if(++failures>3)throw new IOException();
                    await Task.Delay(1000*failures);
                    if(!exiting)await StartService();
                } catch(Exception ex){Fail(ex);}
            }));
        };
        p.EnableRaisingEvents=true;
        if(!saved) MessageBox.Show("自动备份失败，请检查运行自检。",Title);
    }
    static string Connected(){ try{return Run("status")=="on"?"true":"false";}catch{return "false";} }
    bool Confirm(string msg) {
        return MessageBox.Show(this,msg,Title,MessageBoxButtons.YesNo,MessageBoxIcon.Question,MessageBoxDefaultButton.Button2)==DialogResult.Yes;
    }
    string SelectDirectory() {
        using(var dlg=new FolderBrowserDialog {Description="选择具体项目文件夹",ShowNewFolderButton=false})
            return dlg.ShowDialog(this)==DialogResult.OK?dlg.SelectedPath:null;
    }
    string NewFile(string ext,string name) {
#if SMOKE
        if (ext=="json")return Path.Combine(local,"test-diagnostic.json");
#endif
        using(var dlg=new SaveFileDialog {Filter=ext+"|*."+ext,FileName=name+"."+ext,DefaultExt=ext}) {
            if(dlg.ShowDialog(this)!=DialogResult.OK)return null;
            if(File.Exists(dlg.FileName))throw new ApplicationException("请用新文件名保存。");
            return dlg.FileName;
        }
    }
    bool LoginEnabled() {
        return (string)Registry.GetValue(@"HKEY_CURRENT_USER\"+Login,"Shijindu",null)=="\""+Application.ExecutablePath+"\"";
    }
    async Task Health(bool export) {
        var info=json.Deserialize<Dictionary<string,string>>(await Task.Run(()=>Run("diagnose")));
        info["系统"]="Windows x64";
        info["WebView2"]=browser.CoreWebView2.Environment.BrowserVersionString;
        info["关闭窗口后"]=keep?"继续运行":"退出应用";
        info["登录时启动"]=LoginEnabled()?"已开启":"未开启";
        if(export) {
            var safe=new Dictionary<string,string>();
            foreach(string k in new[]{"拾进度","系统","WebView2","Codex","MCP 配置","Skill 文件","钩子配置","数据库","关闭窗口后","登录时启动"})
                safe[k]=info[k];
            var file=NewFile("json","Shijindu-diagnostic");
            if(file!=null) {
                using(var stream=new FileStream(file,FileMode.CreateNew,FileAccess.Write))
                using(var writer=new StreamWriter(stream))writer.Write(json.Serialize(safe));
#if !SMOKE
                MessageBox.Show("诊断已保存到本机。未发送任何内容。",Title);
#endif
            }
        } else await Script("window.showHealth("+json.Serialize(info)+")");
    }
    async void Command(string op,string id=null,bool index=false) {
        if(busy || site==null || exiting)return;
        busy=true;
        try {
            string result=null;
            switch(op) {
                case "backup": case "export":
                    if(!Confirm("仅保存到你选择的位置。文件未加密，可能含个人记录，请勿公开分享。"))return;
                    var file=NewFile(op=="backup"?"sjbackup":"txt","拾进度-"+DateTime.Now.ToString("yyyyMMdd-HHmmss"));
                    if(file!=null)result=await Task.Run(()=>Run(op,file));
                    break;
                case "restore":
                    using(var open=new OpenFileDialog {Filter="拾进度备份|*.sjbackup"}) {
                        if(open.ShowDialog(this)!=DialogResult.OK)return;
                        var path=open.FileName;
                        var preview=(await Task.Run(()=>Run("inspect",path))).Split(new[]{'\n'},2);
                        if(Confirm(preview[1]+"\n将先保存当前备份，然后替换个人库。请暂停 Codex 写入。恢复后请重新关联项目。"))
                            result=await Task.Run(()=>Run("restore",path,preview[0]));
                    }
                    break;
                case "bridge":
                    var plan=Run("bridge-preview").Split(new[]{'\n'},2);
                    if(Confirm("在以下目录授权 MCP 和经验复核，并写入本机 Codex 配置、两个 Skill 和四个钩子？\n"+plan[1]))
                        result=Run("bridge",plan[0]);
                    break;
                case "remove-skill":
                    if(Confirm("移除拾进度 Skill 和配套钩子？将保留 MCP 和原有数据。"))result=Run(op);
                    break;
                case "rules":
                    if(id==null)return;
                    var change=Run("preview",id).Split(new[]{'\n'},2);
                    if(Confirm("确认修改项目规则？\n"+change[1]))result=Run("rules",id,change[0]);
                    break;
                case "add": case "relink": case "setup":
                    var folder=SelectDirectory();
                    if(folder==null)return;
                    if(!Confirm("授权本机项目访问拾进度？\n"+folder+(op=="setup"?"\n同时接入 Codex MCP。":"")))return;
                    if(op=="setup") {
                        var key=Run("setup",folder);
                        result="项目已接入。请打开新的 Codex 会话。";
                        var setup=Run("preview",key).Split(new[]{'\n'},2);
                        if(!setup[1].StartsWith("移除") && Confirm("是否在项目中启用自动简报？\n"+setup[1]))
                            result=Run("rules",key,setup[0]);
                    } else if(op=="relink" && id!=null) result=Run("add",folder,index?"index":"reports",id);
                    else if(op=="add") {
                        bool read=File.Exists(Path.Combine(folder,@"work_tracker\active_tasks.yml")) && Confirm("同时只读接入项目任务索引？");
                        result=Run("add",folder,read?"index":"reports");
                    }
                    break;
                case "show-guide": case "hide-guide": result=Run("guide",op=="show-guide"?"show":"hide");break;
                case "disconnect":
                    if(Confirm("将移除本安装生成的 MCP 配置、两个 Skill 和四个钩子。不会删除项目、会话和个人库。历史读取和自动整理需单独关闭。确认断开？"))
                        result=Run("disconnect");
                    break;
                case "connect": if(Confirm("在本机 Codex 配置中登记拾进度 MCP？"))result=Run("connect");break;
                case "feedback": case "versions":
                    Process.Start("https://github.com/JJJbin/shijindu/"+(op=="feedback"?"issues/new/choose":"releases"));break;
                case "copies":
                    var dir=Path.Combine(local,"Shijindu-Automatic");
                    if(Directory.Exists(dir))Process.Start("explorer.exe","\""+dir+"\"");
                    else result="暂无自动备份。";
                    break;
                case "login":
                    if(!Confirm(LoginEnabled()?"取消登录启动？":"登录 Windows 后启动拾进度？已授权的整理可能继续调用模型。"))return;
                    using(var k=Registry.CurrentUser.CreateSubKey(Login)) {
                        if(LoginEnabled())k.DeleteValue("Shijindu");
                        else if(k.GetValue("Shijindu")==null)k.SetValue("Shijindu","\""+Application.ExecutablePath+"\"");
                        else throw new ApplicationException("已有同名登录项，未覆盖。");
                    }
                    await Health(false);break;
                case "background":
                    if(!keep && !Confirm("关闭窗口后留在系统托盘，已授权的整理可能继续调用模型。确定开启？"))return;
                    keep=!keep;
                    Registry.SetValue(@"HKEY_CURRENT_USER\"+Prefs,"Keep",keep?1:0);
                    await Health(false);break;
                case "health": case "diagnostic": await Health(op=="diagnostic");break;
            }
            if(result!=null)await Script("window.progressChange("+json.Serialize(result)+","+Connected()+")");
        } catch(ApplicationException ex) { MessageBox.Show(this,ex.Message,Title); }
        catch(Exception) { MessageBox.Show(this,"操作未完成。请检查文件权限，或在「运行」中查看自检。",Title); }
        finally {busy=false;}
    }
}
