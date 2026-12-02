"""Monta pasta Windows offline com runtime oficial e wheels x64 já baixados.

Não compila extensões nem substitui os ensaios nativos Windows. A entrada pública
continua sendo o executável congelado do workflow; esta pasta é uma alternativa.
"""
from pathlib import Path,PurePosixPath
import argparse
import email
import hashlib
import json
import shutil
import struct
import subprocess
import sys
import zipfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
RUNTIME_SHA='90905e64a840557d8c1bc4f5b74db3d7ee85e3ffb217611cac1c7813acea4159'
RUNTIME_URL='https://www.python.org/ftp/python/3.14.10/python-3.14.10-embed-amd64.zip'

def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()

def extract(source,destination):
    with zipfile.ZipFile(source) as z:
        if sum(f.file_size for f in z.infolist())>600_000_000:raise ValueError('arquivo excessivo')
        for info in z.infolist():
            path=PurePosixPath(info.filename)
            if path.is_absolute() or '..' in path.parts or '\\' in info.filename or ':' in info.filename:raise ValueError('caminho inválido no pacote')
            z.extract(info,destination)

def build(runtime,wheels,output):
    from packaging.requirements import Requirement
    from packaging.utils import canonicalize_name
    from packaging.version import Version
    if digest(runtime)!=RUNTIME_SHA:raise ValueError('hash do runtime oficial diverge')
    if output.exists():raise ValueError('pasta de saída já existe')
    packages={};sources=[]
    for wheel in sorted(wheels.glob('*.whl')):
        if not (wheel.name.endswith('-none-any.whl') or wheel.name.endswith('-win_amd64.whl')):raise ValueError('wheel fora da plataforma x64')
        if 'cp' in wheel.name and not any(tag in wheel.name for tag in ('-cp314-cp314-','-abi3-')):raise ValueError('ABI divergente')
        with zipfile.ZipFile(wheel) as z:
            name=next(n for n in z.namelist() if n.endswith('.dist-info/METADATA'))
            meta=email.message_from_bytes(z.read(name))
            ident=canonicalize_name(meta['Name'])
            if ident in packages:raise ValueError('dependência duplicada')
            packages[ident]={'version':meta['Version'],'requires':meta.get_all('Requires-Dist',[])}
        sources.append({'wheel':wheel.name,'sha256':digest(wheel)})
    env={'sys_platform':'win32','platform_system':'Windows','platform_machine':'AMD64','python_version':'3.14','python_full_version':'3.14.10','implementation_name':'cpython','platform_python_implementation':'CPython','extra':''}
    for package in packages.values():
        for text in package['requires']:
            req=Requirement(text)
            if req.marker and not req.marker.evaluate(env):continue
            found=packages.get(canonicalize_name(req.name))
            if not found or Version(found['version']) not in req.specifier:raise ValueError('dependência ausente/incompatível: '+text)
    expected={'pydantic','pydantic-core','numpy','pillow','mss','windows-capture','opencv-python','pynput','six','winrt-runtime','winrt-windows-media-ocr','winrt-windows-graphics-imaging','winrt-windows-storage-streams','winrt-windows-globalization','winrt-windows-foundation','winrt-windows-foundation-collections'}
    if not expected<=packages.keys():raise ValueError('pacote incompleto')
    output.mkdir(parents=True);rt=output/'runtime';rt.mkdir();extract(runtime,rt)
    site=rt/'Lib'/'site-packages';site.mkdir(parents=True)
    for wheel in sorted(wheels.glob('*.whl')):extract(wheel,site)
    (rt/'python314._pth').write_text('python314.zip\n.\n..\nLib/site-packages\n',encoding='ascii')
    tracked=subprocess.check_output(['git','ls-files','autobot'],cwd=ROOT,text=True).splitlines()
    for name in tracked:
        dest=output/name;dest.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(ROOT/name,dest)
    native=[]
    for path in rt.rglob('*'):
        if path.suffix.lower() not in ('.exe','.pyd','.dll'):continue
        data=path.read_bytes()
        if data[:2]!=b'MZ':raise ValueError('binário sem cabeçalho PE')
        off=struct.unpack_from('<I',data,0x3c)[0]
        if data[off:off+4]!=b'PE\0\0' or struct.unpack_from('<H',data,off+4)[0]!=0x8664:raise ValueError('binário fora da arquitetura x64')
        native.append(str(path.relative_to(output)))
    (output/'Abrir-Autobot.cmd').write_bytes(b'@echo off\r\nsetlocal\r\ncd /d "%~dp0"\r\necho Autobot Albion - mantenha esta janela aberta.\r\necho Para encerrar, use Parar no painel e feche esta janela.\r\n"%~dp0runtime\\python.exe" -I -B -m autobot painel --modo real\r\nif errorlevel 1 pause\r\n')
    (output/'LEIA-ME.txt').write_text('AUTOBOT ALBION 1.1.0 - PASTA PORTATIL WINDOWS X64\n\n1. Feche a versao anterior.\n2. Extraia TODO o ZIP. Nao abra o aplicativo dentro do ZIP.\n3. Abra Abrir-Autobot.cmd com dois cliques. O painel abre no navegador.\n4. O Ollama, modelo e configuracoes existentes sao reaproveitados.\n5. Conecte o personagem no Albion, clique Testar movimento e troque para o jogo nos oito segundos de contagem.\n6. Para a sessao continua, use Iniciar sessao. Parar/F12/EMERGENCIA cancelam novas entradas.\n7. Mantenha a janela de comando aberta. Para encerrar o programa, pare a sessao e feche essa janela.\n\nNao precisa instalar Python, executar comandos nem baixar dependencias.\nEste pacote inclui o runtime oficial Python 3.14.10 e dependencias Windows x64. Licencas estao no runtime e nos metadados dos pacotes.\n\nVALIDACAO: a logica passou nos testes locais e em replay de imagem com o modelo real. A pasta portatil foi inspecionada quanto a dependencias, hashes e arquitetura; ainda nao foi executada em Windows. Nao equivale a uma sessao de jogo validada. O exe habitual depende da compilacao Windows no GitHub Actions.\n',encoding='utf-8')
    from autobot import __version__
    manifest={'version':__version__,'kind':'portable-folder','source_commit':subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),
        'runtime':{'url':RUNTIME_URL,'sha256':RUNTIME_SHA,'python':'3.14.10','platform':'Windows x64'},'packages':packages,'wheels':sources,'native_files':native,
        'native_execution_tested':False,'files':{str(p.relative_to(output)).replace('\\','/'):digest(p) for p in output.rglob('*') if p.is_file()}}
    (output/'build-info.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
    target=Path(shutil.make_archive(str(output),'zip',root_dir=output.parent,base_dir=output.name))
    target.with_suffix('.sha256').write_text(digest(target)+'  '+target.name+'\n',encoding='ascii')
    print(json.dumps({'file':str(target),'bytes':target.stat().st_size,'sha256':digest(target),'native_files_checked':len(native),'packages':len(packages)}))
    return target

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--runtime',type=Path,required=True);p.add_argument('--wheels',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
    a=p.parse_args();build(a.runtime,a.wheels,a.output)
