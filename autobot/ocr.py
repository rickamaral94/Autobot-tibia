"""Leitura local de texto; valores críticos nunca são completados pelo modelo visual."""
from __future__ import annotations
import asyncio
from dataclasses import dataclass
import io
import re
import sys
import subprocess
import unicodedata
import numpy as np
from PIL import Image,ImageOps


def normal(text):
    return ' '.join(''.join(c for c in unicodedata.normalize('NFKD',str(text)).lower() if not unicodedata.combining(c)).split())

@dataclass
class Text:
    text:str
    words:list
    backend:str

class WindowsOcr:
    backend='windows_media_ocr'
    def __init__(self):self.engine=None;self.initialized=False
    async def _read(self,image):
        from winrt.runtime import init_apartment,ApartmentType
        import winrt.windows.foundation
        import winrt.windows.foundation.collections
        from winrt.windows.globalization import Language
        from winrt.windows.media.ocr import OcrEngine
        from winrt.windows.graphics.imaging import BitmapDecoder,SoftwareBitmap,BitmapPixelFormat
        from winrt.windows.storage.streams import InMemoryRandomAccessStream,DataWriter
        if not self.initialized:init_apartment(ApartmentType.MULTI_THREADED);self.initialized=True
        if self.engine is None:
            self.engine=OcrEngine.try_create_from_user_profile_languages() or OcrEngine.try_create_from_language(Language('en-US'))
            if self.engine is None:raise ValueError('OCR do Windows sem idioma disponível')
        im=Image.fromarray(image).convert('RGB');im.thumbnail((2400,2400));buf=io.BytesIO();im.save(buf,'PNG')
        stream=InMemoryRandomAccessStream();writer=DataWriter(stream);bitmap=None
        try:
            writer.write_bytes(buf.getvalue());await writer.store_async();writer.detach_stream();stream.seek(0)
            decoder=await BitmapDecoder.create_async(stream);raw=await decoder.get_software_bitmap_async()
            bitmap=SoftwareBitmap.convert(raw,BitmapPixelFormat.BGRA8);raw.close()
            result=await self.engine.recognize_async(bitmap)
            words=[{'text':w.text,'x':w.bounding_rect.x,'y':w.bounding_rect.y,'w':w.bounding_rect.width,'h':w.bounding_rect.height} for line in result.lines for w in line.words]
            return Text('\n'.join(line.text for line in result.lines),words,self.backend)
        finally:
            if bitmap is not None:bitmap.close()
            writer.close();stream.close()
    def read(self,image):
        if sys.platform!='win32':raise ValueError('OCR nativo exige Windows')
        return asyncio.run(self._read(image))

class TesseractReplay:
    """Somente replay/desenvolvimento; não é instalado no PC do usuário."""
    backend='tesseract_replay'
    def read(self,image):
        im=Image.fromarray(image).convert('RGB');buf=io.BytesIO();im.save(buf,'PNG')
        r=subprocess.run(['tesseract','stdin','stdout','--psm','6'],input=buf.getvalue(),capture_output=True,timeout=12,check=True)
        return Text(r.stdout.decode(),[],self.backend)


def percentages(text):
    return [float(x.replace(',','.')) for x in re.findall(r'(?<!\d)(\d{1,4}(?:[.,]\d{1,2})?)\s*%',text) if float(x.replace(',','.'))<=10000]


def mount_state(text):
    for line in str(text).splitlines():
        title=normal(line)
        match=re.match(r'^\W*(desmontar|dismount|montar|mount)\b',title)
        if match:return match[1] in ('desmontar','dismount')
    return None



def _enlarge(a,scale=5):
    return np.asarray(ImageOps.expand(Image.fromarray(a).resize((a.shape[1]*scale,a.shape[0]*scale)),border=15,fill='white'))

class CriticalReader:
    def __init__(self,reader=None):self.reader=reader or WindowsOcr()
    def read(self,image,read_mount=True):
        h,w=image.shape[:2]
        status=image[int(h*.035):max(int(h*.105),int(h*.035)+8),int(w*.70):int(w*.84),:3]
        raw=self.reader.read(_enlarge(status));a=status.astype(float)
        red=(a[:,:,0]>95)&(a[:,:,0]>a[:,:,1]*1.35)&(a[:,:,0]>a[:,:,2]*1.2)
        green=(a[:,:,1]>85)&(a[:,:,1]>a[:,:,0]*1.25)&(a[:,:,1]>a[:,:,2]*1.25)
        def colored(mask):
            binary=np.full(status.shape,255,np.uint8);binary[mask]=0
            if mask.sum()<6:return ''
            # Separa faixas de texto para que os dígitos pequenos não se percam entre ícones.
            rows=np.flatnonzero(mask.sum(axis=1)>=2);bands=np.split(rows,np.flatnonzero(np.diff(rows)>2)+1)
            texts=[]
            for band in bands:
                if len(band)<3:continue
                y0,y1=int(band[0]),int(band[-1])+1;cols=np.flatnonzero(mask[y0:y1].any(axis=0))
                if len(cols)<4:continue
                x0,x1=int(cols[0]),int(cols[-1])+1
                texts.append(self.reader.read(_enlarge(binary[max(0,y0-1):min(binary.shape[0],y1+1),max(0,x0-1):min(binary.shape[1],x1+1)],8)).text)
            return '\n'.join(texts)

        red_text,green_text=colored(red),colored(green)
        rp,gp=percentages(red_text),percentages(green_text);allp=percentages(raw.text)
        # Corrobora a máscara com a imagem original; nunca converte ausência em 0%.
        foot=next((n for n in rp if n in allp),None);current=next((n for n in gp if n in allp),None)
        effective=max(n for n in (foot,current) if n is not None) if any(n is not None for n in (foot,current)) else None
        grayscale_text=''
        if effective is None and allp:
            gray=np.asarray(ImageOps.autocontrast(Image.fromarray(status).convert('L')).convert('RGB'))
            grayscale_text=self.reader.read(_enlarge(gray)).text
            agreed=set(allp)&set(percentages(grayscale_text))
            if agreed:effective=max(agreed)
        if rp and foot is None and effective is not None and max(rp)>effective:effective=None
        bottom=image[int(h*.86):int(h*.945),int(w*.255):int(w*.60),:3]
        tooltip=self.reader.read(_enlarge(bottom,2)).text if read_mount else ''
        return {'load_percent':effective,'on_foot_load':foot,'current_load':current,'mounted':mount_state(tooltip),
                'load_text':raw.text,'grayscale_load_text':grayscale_text,'red_load_text':red_text,'green_load_text':green_text,'mount_text':tooltip,
                'backend':self.reader.backend,'load_confirmed':effective is not None,'mount_confirmed':mount_state(tooltip) is not None}


def native_self_check():
    import threading
    result=[];errors=[]
    def worker():
        try:
            from PIL import ImageDraw,ImageFont
            im=Image.new('RGB',(800,180),'white');draw=ImageDraw.Draw(im)
            try:font=ImageFont.truetype('C:/Windows/Fonts/segoeui.ttf',52)
            except OSError:font=ImageFont.load_default(size=52)
            draw.text((20,5),'243%',font=font,fill='black');draw.text((20,85),'Mount',font=font,fill='black')
            text=WindowsOcr().read(np.asarray(im)).text
            if 243 not in percentages(text) or mount_state(text) is not False:raise ValueError('OCR não reconheceu o ensaio conhecido: '+text)
            result.append({'backend':'windows_media_ocr','load':243,'mounted':False})
        except BaseException as exc:errors.append(exc)
    t=threading.Thread(target=worker,daemon=True);t.start();t.join(30)
    if t.is_alive():raise ValueError('OCR nativo excedeu 30 segundos')
    if errors:raise errors[0]
    return result[0]
