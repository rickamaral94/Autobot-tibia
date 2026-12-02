"""Venda imediata de matérias-primas próprias: cotação, envio único e retorno."""
from __future__ import annotations
import re
from pydantic import Field
from .contracts import Wire
from .models import Rect
from .autonomy import SaleJournal,ROYAL_CITIES
from .session_ops import TextRegion,literal_integer
from .ocr import normal
from .llm import image_payload

class MarketView(Wire):
    screen:str=Field(pattern='^(world|inventory_sell_list|sell_dialog|confirmation|unknown)$')
    confidence:float=Field(ge=0,le=1)

class ServiceTarget(Wire):
    visible:bool
    region:Rect|None
    confidence:float=Field(ge=0,le=1)

class SaleFields(Wire):
    name:Rect
    owned_count:Rect
    quantity:Rect
    unit_price:Rect
    net_silver:Rect
    wallet:Rect
    sell_button:Rect

class MarketRunner:
    def __init__(self,ops,director,path):
        self.ops=ops;self.director=director;self.journal=SaleJournal(path);self.current=None;self.last_failure=None
    def _view(self):
        f,_=self.ops.frame()
        return self.ops.client._generate([image_payload(f.image)],
            'Identify the UI screen. inventory_sell_list means the MARKETPLACE Sell-from-Inventory list, not a bag inventory. '
            'sell_dialog means an immediate sell-to-buy-orders dialog showing selected item, owned count, quantity, unit price, net return, wallet and Sell button. '
            'Other tabs, sell-order creation, player trade or unknown screens are unknown. Return screen and confidence only.',MarketView,'market_view',self.ops.cancel)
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
        if view.screen=='world':
            f,_=self.ops.frame()
            service=self.ops.client._generate([image_payload(f.image)],
                'Locate a VISIBLE Marketplace NPC/entrance in the city world, not a player and not a minimap icon. Return visible, tight region or null, confidence. No guessing a building offscreen.',ServiceTarget,'market_service',self.ops.cancel)
            if not service.visible or service.region is None or service.confidence<.95:return False
            hovered=self.ops.hover(service.region);text=normal(self.ops.ui_text(hovered))
            if not re.search(r'\b(mercado|marketplace)\b',text) or 'mercado negro' in text:return False
            self.ops.click(service.region,note='Interagir com o mercado identificado pelo nome.');return True

        if view.screen=='inventory_sell_list':
            candidates=self.director.sale_candidates()
            if not candidates:
                f,_=self.ops.frame();text=self.ops.ui_text(f)
                for line in text.splitlines():
                    match=self.ops.resolver.resolve(line)
                    if not match:continue
                    item=match['catalogue']
                    if match['exact_id'] and item.get('subcategory')=='resources' and not item.get('slot') and not item.get('harvests'):
                        from .autonomy import OwnedItem
                        row=self.ops.region('the exact Sell-from-Inventory row named '+match['name'],'market_item')
                        self.director.inventory.items.append(OwnedItem(match['family'],match['exact_id'],match['name'],row,confirmed=True))
                candidates=self.director.sale_candidates()
                if not candidates:self.director.goal.phase='reaudit';return True

            self.current=candidates[0]
            name=self.current.name
            box=self.ops.region('the selected Sell-from-Inventory row for exactly '+name+'. Include the item name text; do not select another item.','market_item')
            f=self.ops.hover(box);text=self.ops.read_box(f,box);resolved=self.ops.resolver.resolve(text)
            if not resolved or resolved['exact_id']!=self.current.exact_id:raise ValueError('item do mercado não corresponde à matéria-prima identificada')
            self.ops.click(box,note='Selecionar matéria-prima própria na venda imediata.');return True
        if view.screen=='confirmation':
            # Nunca confirma um diálogo que não foi preparado pelo próprio registro.
            raise ValueError('confirmação de venda sem cotação própria pendente; não confirmar')
        if view.screen!='sell_dialog' or self.current is None:raise ValueError('diálogo de venda sem item próprio selecionado')
        f,_=self.ops.frame()
        fields=self.ops.client._generate([image_payload(f.image)],
            'Locate exact visible rectangles for selected item NAME, OWNED COUNT, sale QUANTITY, UNIT PRICE, NET SILVER received after fees, WALLET current silver and the immediate SELL BUTTON. '
            'All coordinates 0..1000 whole image. Do not use order creation, discard, purchase or inferred values. All seven fields required; if absent the response is invalid.',SaleFields,'sale_fields',self.ops.cancel)
        before,_=self.ops.frame();values={key:self.ops.read_box(before,getattr(fields,key)) for key in SaleFields.model_fields}
        resolved=self.ops.resolver.resolve(values['name'])
        if not resolved or resolved['exact_id']!=self.current.exact_id:raise ValueError('identidade da venda mudou')
        if normal(values['sell_button']) not in ('vender','sell'):raise ValueError('ação final não é venda imediata')
        quote={key:literal_integer(values[key]) for key in ('owned_count','quantity','unit_price','net_silver','wallet')}
        if any(v is None for v in quote.values()):raise ValueError('quantidade/preço/prata não lidos de forma inequívoca; nenhuma venda enviada')
        if quote['quantity']>quote['owned_count'] or quote['quantity']<=0 or quote['net_silver']>quote['quantity']*quote['unit_price']:raise ValueError('cotação de venda contraditória')
        # Segunda leitura no mesmo conjunto de campos antes do envio: não usa preço de catálogo.
        fresh,_=self.ops.frame()
        again={key:self.ops.read_box(fresh,getattr(fields,key)) for key in values}
        if any(normal(again[key])!=normal(values[key]) for key in values):raise ValueError('cotação mudou durante a conferência')
        record={'item_id':self.current.exact_id,'quantity':quote['quantity'],'source_count':quote['owned_count'],'unit_price':quote['unit_price'],'net_silver':quote['net_silver'],'silver_before':quote['wallet']}
        self.journal.begin(record)
        self.ops.agent.event('sale_prepared','Venda imediata de matéria-prima conferida e registrada.',quote=record)
        self.ops.click(fields.sell_button,label=values['sell_button'],note='Enviar venda imediata previamente conferida.',reference=fresh)
        self.ops.pause(.8);after,_=self.ops.frame()
        after_wallet=literal_integer(self.ops.read_box(after,fields.wallet));after_count=literal_integer(self.ops.read_box(after,fields.owned_count))
        identity=self.ops.resolver.resolve(self.ops.read_box(after,fields.name))
        if not identity or identity['exact_id']!=record['item_id']:
            audit=self.ops.audit();after_wallet=audit.silver
            remaining=[o for o in audit.items if o.exact_id==record['item_id']]
            after_count=sum(o.count for o in remaining) if all(o.count is not None for o in remaining) and audit.complete else None
        if not self.journal.reconcile(record['item_id'],after_count,after_wallet):
            raise ValueError('Venda enviada, mas contagem/prata não confirmadas. Registro preservado; não reenviar.')
        self.ops.agent.event('sale_confirmed','Venda confirmada pela redução de itens e aumento líquido de prata.',quote=record)
        self.ops.agent.business_confirmed+=1
        self.director.sold.append(record);self.director.goal.phase='reaudit';return True
