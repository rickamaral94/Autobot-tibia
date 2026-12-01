"""Cenário padrão do simulador.

ATENÇÃO: tudo aqui é FICTÍCIO (nomes terminados em _sim, valores inventados para
teste). Não representa mecânicas, preços ou criaturas reais de Tibia.
"""
from __future__ import annotations

import copy

TOWN = [
    "########################################",
    "#PPPPPPPPPP#...........................#",
    "#PPPPPPPPPP#...........................#",
    "#PPPPPPPPPP............................#",
    "#PPPPPPPPPP#...........................#",
    "#PPPPPPPPPP#...........................#",
    "#PPPPPPPPPP#...........................#",
    "########################################",
]

CAVE = [
    "########################################",
    "#......................................#",
    "#..~~~.................................#",
    "#..~~~.................................#",
    "#......................................#",
    "#......................................#",
    "#......................................#",
    "#......................................#",
    "#......................................#",
    "########################################",
]

DEFAULT_SCENARIO = {
    "tick": 0.2,
    "latency": [0.05, 0.25],
    "view_range": [8, 6],
    "maps": {7: TOWN, 8: CAVE},
    "damage_tiles": {"~": 25},           # dano por segundo ao ficar no tile
    "links": [                            # pisar em "from" leva a "to"
        {"from": [30, 4, 7], "to": [30, 5, 8]},
        {"from": [33, 2, 8], "to": [33, 3, 7]},
    ],
    "npcs": {
        "Comerciante Sim": {
            "pos": [3, 2, 7],
            "offers": {   # item: [preço compra, preço venda]
                "pocao_vida_sim": [50, None], "pocao_mana_sim": [50, None],
                "comida_sim": [10, None], "pele_rato_sim": [None, 10],
                "lanca_sim": [None, 30], "pele_troll_sim": [None, 25],
            },
            "bank": True,
        }
    },
    "depots": [[8, 1, 7]],
    "items": {  # peso em oz
        "pocao_vida_sim": 1.8, "pocao_mana_sim": 1.8, "comida_sim": 1.0,
        "pele_rato_sim": 1.0, "lanca_sim": 20.0, "pele_troll_sim": 3.0,
        "queijo_sim": 0.5, "gema_sim": 0.1, "espada_sim": 35.0, "anel_missao_sim": 0.1,
    },
    "cooldowns": {"healing": 1.0, "potion": 1.0, "attack": 2.0, "support": 2.0},
    "hotkeys": {
        "F1": {"type": "heal", "resource": "hp", "amount": 50, "mana": 20, "group": "healing"},
        "F2": {"type": "heal", "resource": "hp", "amount": 120, "mana": 50, "group": "healing"},
        "F3": {"type": "potion", "resource": "hp", "amount": 100, "item": "pocao_vida_sim",
               "group": "potion"},
        "F4": {"type": "potion", "resource": "mana", "amount": 60, "item": "pocao_mana_sim",
               "group": "potion"},
        "F5": {"type": "attack", "damage": [30, 50], "mana": 20, "range": 3, "group": "attack"},
        "F6": {"type": "area", "damage": [20, 40], "mana": 30, "radius": 1, "group": "attack"},
        "F7": {"type": "food", "item": "comida_sim", "seconds": 240},
        "F8": {"type": "train", "mana": 50, "group": "support", "skill": "magic"},
    },
    "character": {
        "name": "Cavaleiro Sim", "level": 20, "experience": 50000,
        "hp": 300, "hp_max": 300, "mana": 100, "mana_max": 100, "cap_max": 400,
        "pos": [5, 4, 7], "money": 3000, "bank": 0, "stamina_min": 2400,
        "melee": [15, 30], "melee_interval": 2.0, "step_time": 0.25,
        "regen": {"hp": 1.0, "mana": 2.0},   # por segundo, SOMENTE alimentado
        "food_seconds": 0,
        "inventory": {"pocao_vida_sim": 5, "pocao_mana_sim": 5, "comida_sim": 2,
                      "espada_sim": 1, "anel_missao_sim": 1},
        "skills": {"magic": 5, "sword": 50},
        "combat_lock_s": 30,
    },
    "creature_types": {
        "rato_sim": {"hp": 30, "damage": [0, 6], "interval": 2.0, "exp": 10, "speed": 0.6,
                     "loot": [["gold", 0.8, 5], ["pele_rato_sim", 0.5, 1], ["queijo_sim", 0.5, 2]]},
        "troll_sim": {"hp": 80, "damage": [2, 14], "interval": 2.0, "exp": 40, "speed": 0.5,
                      "loot": [["gold", 0.9, 20], ["lanca_sim", 0.3, 1],
                               ["pele_troll_sim", 0.5, 1], ["gema_sim", 0.05, 1]]},
        "dragao_sim": {"hp": 1000, "damage": [30, 90], "interval": 2.0, "exp": 700,
                       "speed": 0.5, "loot": [["gold", 1.0, 100]]},
    },
    "spawns": [
        {"type": "rato_sim", "pos": [12, 2, 8], "respawn": 20},
        {"type": "rato_sim", "pos": [20, 7, 8], "respawn": 20},
        {"type": "troll_sim", "pos": [16, 4, 8], "respawn": 30},
        {"type": "troll_sim", "pos": [24, 6, 8], "respawn": 30},
        {"type": "troll_sim", "pos": [8, 7, 8], "respawn": 30},
        {"type": "rato_sim", "pos": [27, 2, 8], "respawn": 20},
    ],
    "aggro_range": 6,
    "corpse_decay_s": 60,
    "players": [],        # ex.: [{"name": "Outro Jogador", "pos": [15,5,8], "wander": True}]
}


def default_scenario() -> dict:
    return copy.deepcopy(DEFAULT_SCENARIO)


def steady_scenario() -> dict:
    """Três spawns fictícios com os mesmos atributos; sem alterar margens do perfil."""
    scenario = default_scenario()
    scenario["spawns"] = [scenario["spawns"][i] for i in (1, 2, 5)]
    return scenario
