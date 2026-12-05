"""Retorno entre regiões azuis/amarelas no atlas estático."""
import heapq

ROYAL_CITIES = {"Lymhurst", "Bridgewatch", "Martlock", "Thetford", "Fort Sterling"}

def safe_city_route(knowledge,start,allowed,destination=None):
    origin=knowledge.resolve_zone(start)
    if not origin:raise ValueError('região atual não confirmada')
    allowed=set(allowed)&{'blue','yellow'}
    if origin['zone_color'] not in allowed:raise ValueError('região atual fora da malha de transporte permitida')
    # Evita mais zonas amarelas antes de minimizar o número de travessias.
    queue=[(0,0,origin['id'],[])];cost={}
    while queue:
        yellow,hops,ident,path=heapq.heappop(queue)
        if ident in cost and cost[ident]<=(yellow,hops):continue
        cost[ident]=(yellow,hops);z=knowledge.zone_ids[ident];path=path+[ident]
        if z['name'] in ROYAL_CITIES and 'CITY' in z['type'] and (destination is None or z['name']==destination):
            return [knowledge.zone_ids[i] for i in path]
        for e in z['exits']:
            n=knowledge.zone_ids[e['to']]
            if e['restricted'] or n['dynamic'] or n['zone_color'] not in allowed or n['id'] in path:continue
            heapq.heappush(queue,(yellow+(n['zone_color']=='yellow'),hops+1,n['id'],path))
    raise ValueError('nenhuma cidade com mercado alcançável por zonas azuis/amarelas estáticas')
