"""Modelos de configuração (perfil de servidor, personagem e rotas).

Nenhum valor de mecânica do jogo é fixado no código: preços, cooldowns, magias,
pesos e diálogos vêm destes perfis. Campos de mecânica sem valor confirmado
ficam como None e os módulos que dependem deles se recusam a agir.
"""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from ..core.types import Position, Rect


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ===========================================================================
# Servidor / cliente
# ===========================================================================
class ClientInfo(_M):
    os: Optional[str] = None
    client: Optional[str] = None          # ex.: "oficial", "otclient", "outro"
    version: Optional[str] = None
    server_name: Optional[str] = None
    verified: bool = False                # True somente após conferir no cliente real
    interface_preset: Literal["custom", "tibia_official"] = "custom"


SkillName = Literal["axe", "sword", "club", "distance", "shielding", "fishing", "magic", "fist"]
EquipSlot = Literal["weapon", "shield", "helmet", "armor", "legs", "boots", "amulet", "ring", "backpack", "ammo"]


class GearSpec(_M):
    slots: list[EquipSlot]
    weapon_skill: Optional[SkillName] = None
    two_handed: bool = False
    required_level: int = Field(default=1, ge=1)
    vocations: list[str] = Field(default_factory=list)  # empty = declared usable by all
    stats: dict[str, float] = Field(default_factory=dict)
    resistances: dict[str, float] = Field(default_factory=dict)
    damage: dict[str, float] = Field(default_factory=dict)
    requires_ammo: Optional[str] = None
    ammo_type: Optional[str] = None
    min_charges: Optional[int] = Field(default=None, ge=1)

    @model_validator(mode="after")
    def valid_gear(self):
        import math
        if not self.slots or len(set(self.slots)) != len(self.slots):
            raise ValueError("equipamento exige slots únicos")
        if self.two_handed and "weapon" not in self.slots:
            raise ValueError("duas mãos exige slot weapon")
        if any(not math.isfinite(v) for v in [*self.stats.values(), *self.resistances.values(), *self.damage.values()]):
            raise ValueError("atributo de equipamento não finito")
        if any(not -100 <= v <= 100 for v in self.resistances.values()):
            raise ValueError("resistência fora de -100..100")
        return self


class ItemInfo(_M):
    weight: Optional[float] = None        # oz, confirmar no cliente
    buy_price: Optional[int] = None       # preço de compra no NPC
    sell_price: Optional[int] = None      # preço de venda ao NPC
    value: Optional[int] = None           # valor estimado para decidir loot
    category: str = "outro"
    verified: bool = False
    gear: Optional[GearSpec] = None


class NpcDialogue(_M):
    greet: list[str] = Field(default_factory=list)          # ex.: ["hi"] — confirmar
    open_trade: list[str] = Field(default_factory=list)     # ex.: ["trade"]
    bank_deposit_all: list[str] = Field(default_factory=list)
    farewell: list[str] = Field(default_factory=list)
    reply_timeout_s: float = 3.0
    # palavras esperadas nas respostas; lista vazia = qualquer resposta do NPC serve
    expected_reply_keywords: list[str] = Field(default_factory=list)
    unexpected_reply_keywords: list[str] = Field(default_factory=list)


class StaminaRules(_M):
    """Regras de stamina SOMENTE se confirmadas para o servidor. None = desconhecido."""
    readable: bool = False
    offline_regen_starts_after_min: Optional[float] = None
    notes: str = ""


class OfflineTraining(_M):
    available: bool = False
    notes: str = ""


class ServerProfile(_M):
    name: str
    automation_allowed: bool = False      # legacy metadata; does not gate desktop execution
    client: ClientInfo = Field(default_factory=ClientInfo)
    cooldown_groups: dict[str, float] = Field(default_factory=dict)
    default_cooldown: float = 1.0
    cooldown_margin_s: float = 0.3        # margem para latência de rede/cliente
    min_action_interval: float = 0.2
    max_actions_per_tick: int = 1
    items: dict[str, ItemInfo] = Field(default_factory=dict)
    npc: NpcDialogue = Field(default_factory=NpcDialogue)
    trade_method: Literal["trade_window", "dialogue", "none"] = "none"
    dialogue_buy_template: Optional[str] = None     # ex.: "buy {count} {item}"
    dialogue_sell_template: Optional[str] = None
    dialogue_confirm: list[str] = Field(default_factory=list)
    logout_requires_no_combat_lock: bool = True
    max_walk_click_distance: int = 6
    stamina: StaminaRules = Field(default_factory=StaminaRules)
    offline_training: OfflineTraining = Field(default_factory=OfflineTraining)
    notes: str = ""


# ===========================================================================
# Personagem
# ===========================================================================
class Vitals(_M):
    hp_emergency_pct: float = 35
    hp_min_pct: float = 60
    hp_desired_pct: float = 85
    mana_emergency_pct: float = 10
    mana_min_pct: float = 30
    mana_desired_pct: float = 80
    hp_max: Optional[int] = None          # usado quando só o percentual é legível
    mana_max: Optional[int] = None
    emergency_exit_margin_pct: float = 20  # histerese: sai da emergência em emergency+margem

    @model_validator(mode="after")
    def _order(self):
        if not (self.hp_emergency_pct < self.hp_min_pct <= self.hp_desired_pct <= 100):
            raise ValueError("vida: exige emergência < mínima <= desejada <= 100")
        if not (self.mana_emergency_pct <= self.mana_min_pct <= self.mana_desired_pct <= 100):
            raise ValueError("mana: exige emergência <= mínima <= desejada <= 100")
        return self


class HealRule(_M):
    name: str
    action: Literal["spell", "potion", "item"]
    hotkey: str
    resource: Literal["hp", "mana"] = "hp"           # o que esta regra recupera
    below_pct: Optional[float] = None                # dispara abaixo deste percentual
    below_abs: Optional[int] = None                  # ou abaixo deste valor absoluto
    min_mana: int = 0                                # mana mínima para usar a regra
    mana_cost: Optional[int] = None                  # custo real (confirmar na versão); usado na verificação
    keep_mana_for_emergency: int = 0                 # não gasta mana abaixo desta reserva
    consumes: Optional[str] = None                   # item consumido (poção etc.)
    cooldown_group: str = "healing"
    emergency: bool = False
    vocations: Optional[list[str]] = None
    min_level: Optional[int] = None
    enabled: bool = True

    @model_validator(mode="after")
    def _trigger(self):
        if self.below_pct is None and self.below_abs is None:
            raise ValueError(f"regra de cura '{self.name}' precisa de below_pct ou below_abs")
        return self


class AttackRule(_M):
    name: str
    hotkey: str
    kind: Literal["target", "area"] = "target"
    min_mana: int = 0                    # mana mínima para usar (pode reservar mana p/ cura)
    mana_cost: Optional[int] = None      # custo real (confirmar na versão); usado na verificação
    consumes: Optional[str] = None
    cooldown_group: str = "attack"
    range: int = 1                       # distância máxima até o alvo (tiles)
    area_radius: int = 1                 # raio afetado (para kind=area), confirmar na versão
    min_monsters: int = 1                # mínimo de monstros no raio (area)
    player_safety_radius: int = 0        # 0 = usa area_radius + 1
    min_hp_pct_to_use: float = 0         # só usa se vida do personagem acima disto
    only_creatures: Optional[list[str]] = None
    enabled: bool = True


class CreatureRule(_M):
    priority: int = 1                    # maior = preferido
    danger: int = 1                      # 0..10
    action: Literal["attack", "ignore", "avoid"] = "attack"
    loot: bool = True


class Targeting(_M):
    creatures: dict[str, CreatureRule] = Field(default_factory=dict)
    attack_unknown: bool = False          # atacar criatura não reconhecida/fora da lista
    max_enemies: int = 4                  # acima disto -> emergência
    max_enemies_exit: int = 2             # histerese para sair
    max_danger_sum: int = 20
    max_chase_distance: int = 6
    max_chase_seconds: float = 20
    stance: Literal["melee", "distance"] = "melee"
    keep_distance: int = 3
    target_switch_cooldown_s: float = 2.0

    @model_validator(mode="after")
    def _h(self):
        if self.max_enemies_exit > self.max_enemies:
            raise ValueError("max_enemies_exit deve ser <= max_enemies")
        return self


class SupplyRule(_M):
    desired: int                          # estoque alvo ao sair da cidade
    min_to_leave: int                     # não sai para caçar abaixo disto
    return_below: int                     # volta da caça abaixo disto
    buy: bool = True
    max_buy_per_trip: Optional[int] = None

    @model_validator(mode="after")
    def _h(self):
        if not (self.return_below <= self.min_to_leave <= self.desired):
            raise ValueError("suprimento: exige return_below <= min_to_leave <= desired")
        return self


class CapacityCfg(_M):
    min_free: float = 50                  # capacidade mínima para continuar coletando
    return_below: float = 30              # volta para vender/depositar abaixo disto


class LootRules(_M):
    enabled: bool = True
    pick: list[str] = Field(default_factory=list)
    ignore: list[str] = Field(default_factory=list)
    sell: list[str] = Field(default_factory=list)
    deposit: list[str] = Field(default_factory=list)
    protected: list[str] = Field(default_factory=list)   # nunca vender/descartar/depositar
    pick_unknown: bool = False
    min_value: int = 0
    min_value_per_oz: float = 0
    max_attempts_per_item: int = 2
    max_corpse_age_s: float = 50
    max_loot_distance: int = 6
    max_seconds_per_corpse: float = 10
    containers: dict[str, str] = Field(default_factory=dict)   # item -> recipiente


class Locations(_M):
    hunt_area: list[int]                  # [x1,y1,x2,y2,z]
    hunt_entry: list[int]
    shop: list[int]
    shop_npc: str = ""
    depot: list[int]
    bank: Optional[list[int]] = None
    bank_npc: str = ""
    rest: list[int]
    training: Optional[list[int]] = None
    town_area: Optional[list[int]] = None

    def pos(self, name: str) -> Optional[Position]:
        v = getattr(self, name)
        return Position.of(v) if v else None

    def rect(self, name: str) -> Optional[Rect]:
        v = getattr(self, name)
        return Rect(*v) if v else None


class RoutesCfg(_M):
    to_hunt: str
    to_town: str
    hunt_loop: str


class MarketCfg(_M):
    enabled: bool = False
    max_unit_price: dict[str, int] = Field(default_factory=dict)
    max_quantity: dict[str, int] = Field(default_factory=dict)
    max_total: Optional[int] = None

    @model_validator(mode="after")
    def _limits(self):
        if self.enabled and (not self.max_unit_price or not self.max_quantity or not self.max_total):
            raise ValueError("market habilitado exige max_unit_price, max_quantity e max_total")
        return self


class TradeCfg(_M):
    budget_per_operation: int = 0
    budget_per_session: int = 0
    price_tolerance_pct: float = 0        # diferença aceita entre preço configurado e visto
    sell_enabled: bool = True
    deposit_items: bool = True
    deposit_gold: bool = False
    keep_gold: int = 0                    # dinheiro que permanece com o personagem
    market: MarketCfg = Field(default_factory=MarketCfg)


class SkillTask(_M):
    skill: SkillName
    method: Literal["combat", "magic", "fishing", "exercise", "offline"]
    max_minutes: float = Field(default=30, gt=0)
    target_level: Optional[int] = Field(default=None, ge=1)
    fight_mode: Literal["defensive", "balanced", "offensive"] = "defensive"
    target_names: list[str] = Field(default_factory=list)
    max_enemies: int = Field(default=2, ge=1, le=8)
    min_target_hp_pct: float = Field(default=20, ge=0, le=100)
    hotkey: Optional[str] = None
    tool_item: Optional[str] = None
    consumes: Optional[str] = None
    reserve: int = Field(default=0, ge=0)
    mana_cost: Optional[int] = Field(default=None, ge=1)
    interval_s: float = Field(default=2, gt=0)
    no_progress_seconds: float = Field(default=300, gt=0)
    target_tiles: list[tuple[int, int, int]] = Field(default_factory=list)
    location: Optional[tuple[int, int, int]] = None
    training_weapon: Optional[str] = None
    shield_item: Optional[str] = None
    stand_still: bool = True

    @model_validator(mode="after")
    def valid_task(self):
        if self.method == "fishing" and self.skill != "fishing":
            raise ValueError("método fishing exige skill fishing")
        if self.skill == "fishing" and self.method != "fishing":
            raise ValueError("fishing exige vara/água; não usa treino offline ou modo defensivo")
        if self.method == "magic" and (self.skill != "magic" or not self.hotkey or not self.mana_cost):
            raise ValueError("treino magic exige skill magic, hotkey e mana_cost")
        if self.method == "combat" and (self.skill not in ("axe","sword","club","distance","shielding","fist") or not self.target_names):
            raise ValueError("treino combat exige skill de combate e alvos permitidos")
        if self.method in ("fishing", "exercise") and (not self.tool_item or not self.hotkey or not self.target_tiles):
            raise ValueError("treino com ferramenta exige tool_item, hotkey use-with e target_tiles")
        return self


class TrainingCfg(_M):
    enabled: bool = False
    mode: Literal["mana", "hotkey", "offline"] = "mana"
    hotkey: Optional[str] = None
    min_mana_pct: float = 90              # modo mana: usa a hotkey acima deste percentual
    min_hp_pct: float = 70
    consumes: Optional[str] = None
    cooldown_group: str = "support"
    max_minutes: float = 60
    stop_on_creature: bool = True
    stop_on_player: bool = False
    tasks: list[SkillTask] = Field(default_factory=list)
    repeat_tasks: bool = False
    restore_fight_mode: bool = True
    restore_equipment: bool = True


class EquipmentCfg(_M):
    enabled: bool = False
    auto_equip: bool = True
    objective: Literal["balanced", "damage", "survival", "mana_efficiency"] = "balanced"
    primary_skill: Optional[SkillName] = None
    weights: dict[str, float] = Field(default_factory=dict)
    incoming_damage: dict[str, float] = Field(default_factory=lambda: {"physical": 1})
    target_resistances: dict[str, float] = Field(default_factory=dict)
    locked_slots: list[EquipSlot] = Field(default_factory=list)
    pinned_items: dict[EquipSlot, str] = Field(default_factory=dict)
    min_improvement: float = Field(default=0.5, ge=0)
    safe_zone_only: bool = True
    max_search_nodes: int = Field(default=50000, ge=1, le=1000000)
    training_attack_target: float = Field(default=5, ge=0)

    @model_validator(mode="after")
    def finite_weights(self):
        import math
        if any(not math.isfinite(v) for v in [*self.weights.values(), *self.incoming_damage.values(), *self.target_resistances.values()]):
            raise ValueError("peso/resistência não finito")
        if any(v < 0 for v in self.incoming_damage.values()):
            raise ValueError("peso de dano recebido negativo")
        return self


class RestCfg(_M):
    food_hotkey: Optional[str] = None
    food_item: Optional[str] = None
    eat_interval_s: float = 60
    no_regen_timeout_s: float = 60        # sem recuperação observada -> alerta
    recover_timeout_s: float = 600
    logout_at_end: bool = False
    logout_hotkey: Optional[str] = None
    stamina_stop_below_min: Optional[int] = None


class SessionCfg(_M):
    # ciclo: ciclo completo; manutencao: somente cura/mana/comida/emergência (útil para validar
    # a percepção de vida/mana no cliente real antes de qualquer outra automação)
    mode: Literal["ciclo", "manutencao"] = "ciclo"
    max_duration_min: float = 120
    max_hunt_minutes_without_kill: float = 10
    stop_on_player_seen: bool = False
    stop_on_progress_loss: bool = True  # pausa ao detectar queda de XP/nível; não impede a perda
    end_action: Literal["rest", "logout", "stop"] = "rest"
    hunt_only: bool = False               # sem treino entre caçadas


class DangerZone(_M):
    name: str
    rect: list[int]                       # [x1,y1,x2,y2,z]
    forbidden: bool = True                # True: rotas não podem passar; False: só evitar parar

    def r(self) -> Rect:
        return Rect(*self.rect)


class Safety(_M):
    startup_delay_s: float = Field(default=8, ge=0, le=60)
    startup_timeout_s: float = Field(default=120, ge=10, le=600)
    client_window_title: str = ""         # regex do título da janela do cliente
    require_focus: bool = True
    emergency_hotkey: str = "f12"
    min_confidence: float = 0.7
    max_observation_age_s: float = 1.5
    perception_recover_frames: int = 10
    auto_resume_after_perception: bool = True
    watchdog_timeout_s: float = 5.0
    max_state_seconds: dict[str, float] = Field(default_factory=lambda: {
        "IR_PARA_CACA": 600, "REABASTECER": 300, "VENDER": 300, "DEPOSITAR": 300,
        "COLETAR": 60, "EMERGENCIA": 120, "RECUPERAR": 900, "PREPARAR": 60})


class EmergencyCfg(_M):
    escape_hotkey: Optional[str] = None   # ação utilitária configurada (ex.: magia de fuga)
    flee_to_town: bool = True             # foge pela rota conhecida até a cidade


class AutonomyCfg(_M):
    enabled: bool = True
    emergency_cooldown_s: float = Field(default=60, ge=0, le=600)
    emergency_window_s: float = Field(default=600, ge=60, le=3600)
    max_emergencies_per_window: int = Field(default=6, ge=1, le=100)
    learning_min_seconds: float = Field(default=120, gt=0)
    return_seconds: float = Field(default=120, ge=0)
    return_margin_seconds: float = Field(default=60, ge=0)
    consumption_margin: float = Field(default=1.25, ge=1, le=3)
    risk_window_seconds: float = Field(default=10, ge=2, le=60)
    retreat_below_survival_seconds: float = Field(default=5, ge=0, le=30)
    emergency_mana_reserve: int = Field(default=0, ge=0)
    adaptive_targeting: bool = False  # bounded tie-breaking; does not change risk limits
    adaptive_attacks: bool = True     # somente entre ataques configurados e elegíveis
    message_history_limit: int = Field(default=10000, ge=300, le=100000)
    log_retention_events: int = Field(default=100000, ge=1000, le=1000000)
    log_rotate_bytes: int = Field(default=10000000, ge=65536, le=100000000)
    log_backups: int = Field(default=3, ge=1, le=10)
    feedback_interval_s: float = Field(default=60, ge=10, le=3600)
    feedback_history_limit: int = Field(default=2000, ge=10, le=10000)
    recent_consumption_window_s: float = Field(default=300, ge=60, le=3600)
    min_encounters: int = Field(default=5, ge=1)
    memory_enabled: bool = True
    incidents_limit: int = Field(default=100, ge=1, le=1000)
    npc_recovery_attempts: int = Field(default=2, ge=0, le=5)
    recording: bool = False           # opt-in snapshot/image recording, contains game data
    max_recorded_frames: int = Field(default=10000, ge=1, le=100000)


class NavigationCfg(_M):
    # Only explicitly known walkable tiles may be used for autonomous replanning.
    known_tiles: list[tuple[int, int, int]] = Field(default_factory=list)
    max_search_nodes: int = Field(default=10000, ge=1, le=100000)
    tile_seconds: float = Field(default=0.4, gt=0)


class CharacterProfile(_M):
    name: str
    server: str                            # caminho do perfil do servidor
    vocation: str
    level: int
    skills: dict[str, int] = Field(default_factory=dict)
    equipment: dict[str, str] = Field(default_factory=dict)
    utility_hotkeys: dict[str, str] = Field(default_factory=dict)
    vitals: Vitals = Field(default_factory=Vitals)
    healing: list[HealRule] = Field(default_factory=list)
    attacks: list[AttackRule] = Field(default_factory=list)
    targeting: Targeting = Field(default_factory=Targeting)
    supplies: dict[str, SupplyRule] = Field(default_factory=dict)
    capacity: CapacityCfg = Field(default_factory=CapacityCfg)
    loot: LootRules = Field(default_factory=LootRules)
    locations: Locations
    routes: RoutesCfg
    trade: TradeCfg = Field(default_factory=TradeCfg)
    training: TrainingCfg = Field(default_factory=TrainingCfg)
    equipment_optimizer: EquipmentCfg = Field(default_factory=EquipmentCfg)
    rest: RestCfg = Field(default_factory=RestCfg)
    session: SessionCfg = Field(default_factory=SessionCfg)
    danger_zones: list[DangerZone] = Field(default_factory=list)
    safety: Safety = Field(default_factory=Safety)
    emergency: EmergencyCfg = Field(default_factory=EmergencyCfg)
    autonomy: AutonomyCfg = Field(default_factory=AutonomyCfg)
    navigation: NavigationCfg = Field(default_factory=NavigationCfg)

    @field_validator("name")
    @classmethod
    def _no_secret(cls, v):
        return v.strip()

    def protected_items(self) -> set:
        p = set(self.loot.protected) | set(self.equipment.values())
        return p


# ===========================================================================
# Rotas
# ===========================================================================
class Waypoint(_M):
    type: Literal["walk", "floor_change", "use", "wait", "say", "npc", "label"]
    pos: Optional[list[int]] = None
    expect_z: Optional[int] = None        # floor_change/use: andar esperado após a ação
    seconds: Optional[float] = None
    text: Optional[str] = None
    lines: Optional[list[str]] = None
    name: Optional[str] = None
    tolerance: int = 0                    # distância aceita para considerar atingido

    @model_validator(mode="after")
    def _req(self):
        if self.type in ("walk", "floor_change", "use") and not self.pos:
            raise ValueError(f"waypoint {self.type} exige pos")
        if self.type == "wait" and self.seconds is None:
            raise ValueError("waypoint wait exige seconds")
        if self.type == "say" and not self.text:
            raise ValueError("waypoint say exige text")
        if self.type == "npc" and not self.lines:
            raise ValueError("waypoint npc exige lines")
        return self

    def position(self) -> Optional[Position]:
        return Position.of(self.pos) if self.pos else None


class Route(_M):
    name: str
    loop: bool = False
    waypoints: list[Waypoint]
