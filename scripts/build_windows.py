from pathlib import Path
import hashlib
import json
import shutil
import sys
ROOT=Path(__file__).resolve().parents[1]
def main():
    if sys.platform!='win32':raise SystemExit('build exige Windows')
    import PyInstaller.__main__
    PyInstaller.__main__.run([str(ROOT/'scripts/windows_entry.py'),'--onefile','--windowed','--noupx','--name','AutobotAlbion','--noconfirm','--clean','--paths',str(ROOT),'--distpath',str(ROOT/'dist'),'--workpath',str(ROOT/'build'),'--specpath',str(ROOT/'build'),
        '--add-data',f'{ROOT/"autobot/ui/static"};autobot/ui/static','--add-data',f'{ROOT/"autobot/knowledge/data"};autobot/knowledge/data',
        '--hidden-import','pynput.keyboard._win32','--hidden-import','pynput.mouse._win32','--hidden-import','mss.windows','--collect-all','windows_capture','--collect-submodules','pydantic','--collect-submodules','winrt','--collect-all','winrt'])
    from autobot import __version__
    out=ROOT/'dist';shutil.copy2(ROOT/'docs/WINDOWS.txt',out/'LEIA-ME.txt');digest=hashlib.sha256((out/'AutobotAlbion.exe').read_bytes()).hexdigest()
    (out/'SHA256SUMS.txt').write_text(f'{digest}  AutobotAlbion.exe\n',encoding='utf-8')
    (out/'build-info.json').write_text(json.dumps({'version':__version__,'game':'Albion Online','sha256':digest,'platform':'Windows x64','frozen_test_required':True},indent=2),encoding='utf-8')
if __name__=='__main__':main()
