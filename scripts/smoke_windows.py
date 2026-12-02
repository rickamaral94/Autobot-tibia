from pathlib import Path
import argparse
import ctypes
from ctypes import wintypes
import hashlib
import json
import os
import subprocess
import sys
import time

def main():
    p=argparse.ArgumentParser();p.add_argument('executable',type=Path);p.add_argument('--data-dir',type=Path,required=True);a=p.parse_args();exe=a.executable.resolve();a.data_dir.mkdir(parents=True,exist_ok=True)
    env={k.upper():v for k,v in os.environ.items()};env['PATH']=str(Path(env.get('SYSTEMROOT',r'C:\Windows'))/'System32')
    for k in ('PYTHONPATH','PYTHONHOME','TCL_LIBRARY','TK_LIBRARY'):env.pop(k,None)
    for n in range(2):
        report=a.data_dir/f'check-{n}.json';result=subprocess.run([str(exe),'--self-test','--data-dir',str(a.data_dir),'--report',str(report)],env=env,cwd=a.data_dir,timeout=120)
        data=json.loads(report.read_text(encoding='utf-8'));assert result.returncode==0 and data['passed'] and data['frozen'] and data['physical_inputs']==0,data
        if n==0:
            cfg=a.data_dir/'settings.json';s=json.loads(cfg.read_text());s['home']='Swamp Cross';cfg.write_text(json.dumps(s),encoding='utf-8');(a.data_dir/'user-sentinel.txt').write_text('preservar',encoding='utf-8')
        else:assert json.loads((a.data_dir/'settings.json').read_text())['home']=='Swamp Cross' and (a.data_dir/'user-sentinel.txt').read_text()=='preservar'
        print(json.dumps(data),flush=True)
    import pefile
    pe=pefile.PE(str(exe));assert pe.OPTIONAL_HEADER.Subsystem==2;pe.close()
    u=ctypes.WinDLL('user32',use_last_error=True);u.FindWindowW.argtypes=[wintypes.LPCWSTR,wintypes.LPCWSTR];u.FindWindowW.restype=wintypes.HWND
    proc=subprocess.Popen([str(exe),'--data-dir',str(a.data_dir)],env=env,cwd=a.data_dir)
    try:
        deadline=time.monotonic()+60;hwnd=None
        while proc.poll() is None and time.monotonic()<deadline:
            hwnd=u.FindWindowW(None,'Autobot Albion — Windows')
            if hwnd:break
            time.sleep(.2)
        assert hwnd,'janela do inicializador não abriu'
        u.PostMessageW.argtypes=[wintypes.HWND,wintypes.UINT,wintypes.WPARAM,wintypes.LPARAM];u.PostMessageW(hwnd,0x0010,0,0);assert proc.wait(timeout=30)==0
    finally:
        if proc.poll() is None:proc.kill();proc.wait(timeout=10)
    print(json.dumps({'windows_gui':'passed','settings_preserved':True,'sha256':hashlib.sha256(exe.read_bytes()).hexdigest()}),flush=True)
if __name__=='__main__':main()
