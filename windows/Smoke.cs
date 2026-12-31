using System;
using System.Threading.Tasks;
using System.Drawing;
sealed partial class Desk {
    bool started;
    async Task Check(string expression) {
        for(int i=0;i<80;i++) {
            if(await Script("!!("+expression+")")=="true")return;
            await Task.Delay(150);
        }
        throw new Exception("UI check failed: "+expression);
    }
    async Task Exercise() {
        if(started)return;
        started=true;
        await Check("document.querySelector('#nav a') && document.querySelector('[data-action=setup]')");
        await Script("document.querySelector('[data-action=capture]').click()");
        await Check("document.querySelector('dialog[open]')");
        await Script("document.querySelector('dialog').close();location.hash='codex'");
        await Check("document.querySelector('#nav [aria-current]').textContent==='Codex'");
        ClientSize=new Size(460,690);
        await Task.Delay(500);
        await Check("document.documentElement.scrollWidth<=window.innerWidth+1");
        await Script("location.hash='projects'");
        await Check("document.querySelector('#nav [aria-current]').textContent==='各项目'");
        await Script("window.webkit.messageHandlers.desktop.postMessage('health')");
        await Check("document.querySelector('dialog[open]') && document.body.innerText.includes('运行自检')");
        keep=true;
        Close();
        if(Visible || service.HasExited)throw new Exception("background");
        ShowAgain();
        keep=false;
        Console.WriteLine("PASS native WebView2, capture, navigation, narrow UI, diagnostics, hide and reopen");
        Quit();
    }
}
