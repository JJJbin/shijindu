"""Windows-only local filesystem access. Do not traverse junctions, ADS or UNC."""
import ctypes as c
import msvcrt
import os
from pathlib import Path
import stat

def local(path):
    p = Path(path)
    if not p.is_absolute() or len(p.drive)!=2 or p.drive[1]!=":" or p.resolve()!=p:
        raise OSError("需要本机目录")
    for q in (*p.parents,p):
        if q.is_symlink() or q.is_junction() or q.stat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise OSError("不能使用链接")
    return p

def owned(handle):
    from ctypes import wintypes as w
    api = c.WinDLL("advapi32")
    kernel = c.WinDLL("kernel32")
    sid, desc, token = c.c_void_p(), c.c_void_p(), w.HANDLE()
    if api.GetSecurityInfo(handle,1,1,c.byref(sid),None,None,None,c.byref(desc)):
        return False
    try:
        if not api.OpenProcessToken(w.HANDLE(-1),8,c.byref(token)):
            return False
        try:
            user=c.create_string_buffer(512)
            size=w.DWORD()
            return (api.GetTokenInformation(token,1,user,len(user),c.byref(size)) and
                    api.EqualSid(sid,c.c_void_p.from_buffer(user)))
        finally:
            kernel.CloseHandle(token)
    finally:
        kernel.LocalFree(desc)

def open_safe(root,parts,write=False,personal=False):
    if any(not part or part in (".","..") or os.path.isreserved(part)
           or any(ch in part for ch in ("/","\\",":")) for part in parts):
        raise OSError("路径异常")
    path=local(Path(root).joinpath(*parts))
    if not path.is_file():
        raise OSError("需要普通文件")
    fd=os.open(path,(os.O_RDWR if write else os.O_RDONLY)|os.O_BINARY)
    try:
        handle=c.c_void_p(msvcrt.get_osfhandle(fd))
        buf=c.create_unicode_buffer(32768)
        n=c.windll.kernel32.GetFinalPathNameByHandleW(handle,buf,len(buf),0)
        info=os.fstat(fd)
        if not 0<n<len(buf) or Path(buf.value.removeprefix("\\\\?\\"))!=path or (
                not stat.S_ISREG(info.st_mode) or info.st_nlink!=1 or (personal and not owned(handle))):
            raise OSError("文件归属或路径异常")
        return fd
    except BaseException:
        os.close(fd)
        raise

def sessions(base,fail):
    try:
        local(base)
    except OSError as exc:
        fail(exc)
        return
    for folder,dirs,names in os.walk(base,onerror=fail):
        dirs[:]=[d for d in dirs if not (Path(folder)/d).is_junction() and not (Path(folder)/d).is_symlink()]
        for name in names:
            if name.endswith(".jsonl"):
                try:
                    with os.fdopen(open_safe(folder,[name],personal=True),"rb") as f:
                        yield f, os.fstat(f.fileno())
                except OSError as exc:
                    fail(exc)

def lockfile(folder):
    p=local(folder)/"instance.lock"
    if p.exists():
        return open_safe(folder,[p.name],write=True,personal=True)
    return os.open(p,os.O_RDWR|os.O_CREAT|os.O_EXCL|os.O_BINARY,0o600)

def lock(fd,wait):
    msvcrt.locking(fd,msvcrt.LK_LOCK if wait else msvcrt.LK_NBLCK,1)
