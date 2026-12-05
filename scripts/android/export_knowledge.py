"""Exporta metadados factuais existentes, sem imagens nem código do jogo."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from autobot.knowledge import Knowledge
from autobot.knowledge.routing import safe_city_route


def export(out):
    knowledge = Knowledge()
    allowed = ('blue', 'yellow')
    return_routes = {}
    for zone in knowledge.zones:
        if zone['dynamic'] or zone['zone_color'] not in allowed:
            continue
        try:
            route = safe_city_route(knowledge, zone['id'], allowed)
        except ValueError:
            continue
        return_routes[zone['id']] = [step['id'] for step in route]

    data = {
        'source': knowledge.manifest,
        'items': [{k: item.get(k) for k in ('id', 'name', 'en', 'kind', 'tier', 'slot',
                                            'harvests', 'category', 'subcategory')} for item in knowledge.items],
        'zones': [{k: zone.get(k) for k in ('id', 'name', 'zone_color', 'dynamic', 'exits')}
                  for zone in knowledge.zones],
        'return_routes': return_routes,
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
    print(json.dumps({'items': len(knowledge.items), 'zones': len(knowledge.zones),
                      'return_routes': len(return_routes), 'file': str(out), 'bytes': out.stat().st_size}))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, required=True)
    export(parser.parse_args().output)
