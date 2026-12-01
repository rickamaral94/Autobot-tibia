"""Official-client interface reference, without guessed screen coordinates or game data."""
from __future__ import annotations

from ..perception.calibration import Calibration

# Aceita o título padrão com nome do personagem; títulos personalizados são preservados.
OFFICIAL_WINDOW_TITLE = r"(?i)^Tibia(?: - [^\r\n-]+)?$"

OFFICIAL_CONTROLS = "https://www.tibia.com/gameguides/?subtopic=manual&section=controls"
OFFICIAL_INTERFACE = "https://www.tibia.com/gameguides/?subtopic=manual&section=interface"


def official_calibration() -> Calibration:
    # A zero resolution deliberately remains uncalibrated until a real capture is loaded.
    # Hotkeys changed by the player or an OT must be overridden in the saved calibration.
    return Calibration(name="tibia_oficial", client_preset="tibia_official", auto_detect=True, resolution=[0, 0],
                       input={"stop_attack_key": "esc", "logout_key": "ctrl+l",
                              "use_at_button": "left", "use_at_modifier": "ctrl"})


def official_reference() -> dict:
    return {
        "id": "tibia_official", "label": "Tibia oficial",
        "calibration": official_calibration().model_dump(mode="json", exclude_none=True),
        "sources": [OFFICIAL_CONTROLS, OFFICIAL_INTERFACE],
        "notes": "Referência de controles e organização. Layout, escala, atalhos pessoais e "
                 "dados do servidor precisam ser conferidos. Compatibilidade com OTs não medida.",
        "equipment_slots": {"helmet": "Cabeça", "amulet": "Pescoço", "backpack": "Mochila",
                            "armor": "Armadura", "weapon": "Arma", "shield": "Escudo / mão secundária",
                            "legs": "Pernas", "ring": "Anel", "boots": "Pés", "ammo": "Munição / especial"},
        "fight_modes": {"defensive": "Defensivo", "balanced": "Equilibrado", "offensive": "Ofensivo"},
        "movement_modes": {"stand": "Stand While Fighting", "chase": "Chase Opponent"},
    }
