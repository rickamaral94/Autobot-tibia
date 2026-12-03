"""Venda imediata de matérias-primas próprias: cotação, envio único e retorno."""
from __future__ import annotations
import re
from pydantic import Field,model_validator
from .contracts import Wire
from .models import Rect
from .autonomy import SaleJournal,ROYAL_CITIES
from .session_ops import TextRegion,literal_integer
from .ocr import normal
from .llm import image_payload

class MarketView(Wire):
    screen:str=Field(pattern='^(world|market_tabs|inventory_sell_list|sell_dialog|confirmation|unknown)$')
    confidence:float=Field(ge=0,le=1)

class ServiceTarget(Wire):
    visible:bool
    region:Rect|None
    confidence:float=Field(ge=0,le=1)

class MarketRow(Wire):
    row:Rect
    name:Rect
    preview_button:Rect
    confidence:float=Field(ge=0,le=1)
    @model_validator(mode='after')
    def contained(self):
        for b in (self.name,self.preview_button):
            if not (self.row.x<=b.x and self.row.y<=b.y and b.x+b.w<=self.row.x+self.row.w and b.y+b.h<=self.row.y+self.row.h):raise ValueError('campo fora da linha do item')
        return self

class SaleFields(Wire):
    dialog:Rect
    name:Rect
    owned_count:Rect
    quantity:Rect
    unit_price:Rect
    net_silver:Rect
    wallet:Rect
    sell_button:Rect
    @model_validator(mode='after')
    def distinct_fields(self):
        if self.dialog.w*self.dialog.h>800000:raise ValueError('a janela inteira não é uma prévia de venda')
        fields=[getattr(self,n) for n in ('name','owned_count','quantity','unit_price','net_silver','sell_button')]
        for box in fields:
            if not (self.dialog.x<=box.x and self.dialog.y<=box.y and box.x+box.w<=self.dialog.x+self.dialog.w and box.y+box.h<=self.dialog.y+self.dialog.h):raise ValueError('campo fora da prévia de venda')
        for i,a in enumerate(fields):
            for b in fields[i+1:]:
                if min(a.x+a.w,b.x+b.w)>max(a.x,b.x) and min(a.y+a.h,b.y+b.h)>max(a.y,b.y):raise ValueError('campos econômicos sobrepostos/duplicados')
        return self

class MarketRunner:
    def __init__(self,ops,director,path):
        self.ops=ops;self.director=director;self.journal=path if isinstance(path,SaleJournal) else SaleJournal(path)
        self.current=None;self.last_failure=None;self.last_screen=None;self.screen_attempts=0
    def inventory_readback(self,inventory,record):
        if not inventory.complete or not inventory.fresh:return None,None,'family'
        remaining=[o for o in inventory.items if o.family==record.get('item_id')]
        variant=record.get('exact_variant')
        if variant and record.get('source_family_count') is None:
            if any(o.exact_id is None or not o.confirmed for o in remaining):return None,inventory.silver,'variant'
            remaining=[o for o in remaining if o.exact_id==variant];scope='variant'
        else:scope='family'
        count=sum(o.count for o in remaining) if all(o.count is not None and o.confirmed for o in remaining) else None
        return count,inventory.silver,scope
    def reconcile_inventory(self,inventory):
        p=self.journal.pending
        if not p:return True
        if not p.get('item_id'):return False
        count,silver,scope=self.inventory_readback(inventory,p)
        return self.journal.reconcile(p['item_id'],count,silver,scope=scope)
    def _view(self):
        f,_=self.ops.frame()
        return self.ops.client._generate([image_payload(f.image)],
            'Identify the UI screen. inventory_sell_list means the MARKETPLACE Sell-from-Inventory list, not a bag inventory. '
            'sell_dialog means an immediate sell-to-buy-orders dialog showing selected item, owned count, quantity, unit price, net return, wallet and Sell button. '
            'market_tabs means the ordinary Marketplace main window with visible Buy/Sell navigation tabs, before entering Sell-from-Inventory. '
            'Sell-order creation, player trade or unknown screens are unknown. Return screen and confidence only.',MarketView,'market_view',self.ops.cancel)
    def _button(self,purpose,allowed):
        box=self.ops.region(purpose,'market_control');f,_=self.ops.frame();text=normal(self.ops.read_box(f,box))
        if text not in allowed:raise ValueError('botão de mercado não confirmado por texto: '+purpose)
        self.ops.click(box,note='Controle do mercado conferido por texto.');return True
    def step(self,zone):
        k=self.director.k;z=k.resolve_zone(zone)
        if not z or z['name'] not in ROYAL_CITIES or z['name']!=self.director.goal.destination:raise ValueError('venda exige cidade de destino confirmada')
        if self.journal.pending:raise ValueError('Uma venda já foi enviada e ainda não teve retorno confirmado. Não será repetida.')
        self.ops.state('selling','Localizando mercado e matérias-primas para venda imediata…')
        view=self._view()
        if view.confidence<.9 or view.screen=='unknown':raise ValueError('tela do mercado não reconhecida; nenhuma venda enviada')
        if view.screen!=self.last_screen:self.screen_attempts=0
        self.last_screen=view.screen
        if self.screen_attempts>=3:raise ValueError('A interface do mercado não avançou após três interações. Nenhuma nova entrada será repetida.')
        if view.screen=='market_tabs':
            self.screen_attempts+=1
            return self._button('the main Marketplace Sell navigation tab for selling owned inventory, not a Buy button, Sell Order tab or transaction confirmation',{'vender','sell'})
        if view.screen=='world':
            f,_=self.ops.frame()
            service=self.ops.client._generate([image_payload(f.image)],
                'Locate a VISIBLE Marketplace NPC/entrance in the city world, not a player and not a minimap icon. Return visible, tight region or null, confidence. No guessing a building offscreen.',ServiceTarget,'market_service',self.ops.cancel)
            if not service.visible or service.region is None or service.confidence<.95:return False
            hovered=self.ops.hover(service.region);text=normal(self.ops.ui_text(hovered))
            if not re.search(r'\b(mercado|marketplace)\b',text) or 'mercado negro' in text:return False
            self.screen_attempts+=1
            self.ops.click(service.region,note='Interagir com o mercado identificado pelo nome.');return True

        if view.screen=='inventory_sell_list':
            candidates=self.director.sale_candidates()
            if not candidates:
                f,_=self.ops.frame();text=self.ops.ui_text(f)
                for line in text.splitlines():
                    match=self.ops.resolver.resolve(line)
                    if not match:continue
                    item=match['catalogue']
                    if item.get('subcategory')=='resources' and not item.get('slot') and not item.get('harvests'):
                        from .autonomy import OwnedItem
                        row=self.ops.region('the exact Sell-from-Inventory row named '+match['name'],'market_item')
                        self.director.inventory.items.append(OwnedItem(match['family'],match['exact_id'],match['name'],row,confirmed=True))
                candidates=self.director.sale_candidates()
                if not candidates:raise ValueError('Nenhuma matéria-prima própria foi identificada na lista de venda; não tratar leitura incompleta como estoque vazio.')

            self.current=candidates[0]
            name=self.current.name
            f,_=self.ops.frame()
            row=self.ops.client._generate([image_payload(f.image)],
                'Locate the Sell-from-Inventory ROW for exactly '+name+'. Return the row, its item name text region and its SELL PREVIEW button, all in 0..1000 whole image coordinates. '
                'The preview_button must open this owned item immediate-sale preview, not Buy, order creation, discard or a different row.',MarketRow,'market_item',self.ops.cancel)
            if row.confidence<.95:raise ValueError('linha de matéria-prima sem localização confiável')
            f=self.ops.hover(row.name);text=self.ops.read_box(f,row.name);resolved=self.ops.resolver.resolve(text)
            if not resolved or resolved['family']!=self.current.family or self.current.exact_id is not None and resolved['exact_id'] is not None and resolved['exact_id']!=self.current.exact_id:raise ValueError('item do mercado não corresponde à matéria-prima identificada')
            label=self.ops.read_box(f,row.preview_button)
            if normal(label) not in ('vender','sell'):raise ValueError('botão da linha não corresponde à prévia de venda')
            self.screen_attempts+=1
            self.ops.click(row.preview_button,label=label,reference=f,note='Abrir prévia da matéria-prima própria na venda imediata.');return True
        if view.screen=='confirmation':
            # Nunca confirma um diálogo que não foi preparado pelo próprio registro.
            raise ValueError('confirmação de venda sem cotação própria pendente; não confirmar')
        if view.screen!='sell_dialog' or self.current is None:raise ValueError('diálogo de venda sem item próprio selecionado')
        if not any(o.family==self.current.family for o in self.director.sale_candidates()):raise ValueError('item fora da autorização de venda de matérias-primas')
        f,_=self.ops.frame()
        fields=self.ops.client._generate([image_payload(f.image)],
            'Locate exact visible rectangles for selected item NAME, OWNED COUNT, sale QUANTITY, UNIT PRICE, NET SILVER received after fees, WALLET current silver and the immediate SELL BUTTON. '
            'All coordinates 0..1000 whole image. Do not use order creation, discard, purchase or inferred values. The dialog rectangle must be the visible sell-preview container. All fields required; if absent the response is invalid.',SaleFields,'sale_fields',self.ops.cancel)
        before,_=self.ops.frame();values={key:self.ops.read_box(before,getattr(fields,key)) for key in SaleFields.model_fields if key!='dialog'}
        resolved=self.ops.resolver.resolve(values['name'])
        if not resolved or resolved['family']!=self.current.family or self.current.exact_id is not None and resolved['exact_id'] is not None and resolved['exact_id']!=self.current.exact_id:raise ValueError('identidade da venda mudou')
        if normal(values['sell_button']) not in ('vender','sell'):raise ValueError('ação final não é venda imediata')
        quote={key:literal_integer(values[key]) for key in ('owned_count','quantity','unit_price','net_silver','wallet')}
        if any(v is None for v in quote.values()):raise ValueError('quantidade/preço/prata não lidos de forma inequívoca; nenhuma venda enviada')
        if quote['quantity']>quote['owned_count'] or quote['quantity']<=0 or quote['net_silver']>quote['quantity']*quote['unit_price']:raise ValueError('cotação de venda contraditória')
        # Segunda leitura no mesmo conjunto de campos antes do envio: não usa preço de catálogo.
        fresh,_=self.ops.frame()
        again={key:self.ops.read_box(fresh,getattr(fields,key)) for key in values}
        if any(normal(again[key])!=normal(values[key]) for key in values):raise ValueError('cotação mudou durante a conferência')
        family_items=[o for o in self.director.inventory.items if o.family==self.current.family]
        family_count=sum(o.count for o in family_items) if self.director.inventory.complete and self.director.inventory.fresh and all(o.count is not None for o in family_items) else None
        record={'item_id':self.current.family,'exact_variant':resolved['exact_id'],'source_family_count':family_count,'quantity':quote['quantity'],'source_count':quote['owned_count'],'unit_price':quote['unit_price'],'net_silver':quote['net_silver'],'silver_before':quote['wallet']}
        self.journal.begin(record)
        self.ops.agent.event('sale_prepared','Venda imediata de matéria-prima conferida e registrada.',quote=record)
        try:
            self.ops.click(fields.sell_button,label=values['sell_button'],note='Enviar venda imediata previamente conferida.',reference=fresh,before_input=self.journal.mark_sent)
        except Exception:
            # Só libera tentativa cujo envio não chegou a ser chamado. Backend incerto preserva sent_pending.
            self.journal.cancel_prepared();raise
        for _ in range(4):
            self.ops.pause(.8);after,_=self.ops.frame()
            after_wallet=literal_integer(self.ops.read_box(after,fields.wallet));after_count=literal_integer(self.ops.read_box(after,fields.owned_count))
            identity=self.ops.resolver.resolve(self.ops.read_box(after,fields.name))
            if not identity or identity['family']!=record['item_id'] or after_count==quote['owned_count']-quote['quantity'] and after_wallet==quote['wallet']+quote['net_silver']:break
        scope='dialog'
        if not identity or identity['family']!=record['item_id']:
            audit=self.ops.audit();after_count,after_wallet,scope=self.inventory_readback(audit,record)
        if not self.journal.reconcile(record['item_id'],after_count,after_wallet,scope=scope):
            raise ValueError('Venda enviada, mas contagem/prata não confirmadas. Registro preservado; não reenviar.')
        self.ops.agent.event('sale_confirmed','Venda confirmada pela redução de itens e aumento líquido de prata.',quote=record)
        self.ops.agent.tasks.confirmed('market','Venda confirmada por quantidade e prata.',item=record['item_id'],quantity=record['quantity'],net_silver=record['net_silver'])
        self.ops.agent.business_confirmed+=1
        self.director.sold.append(record);self.director.goal.phase='reaudit';return True
