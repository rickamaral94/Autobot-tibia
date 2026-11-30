"""Carregamento e validação dos perfis (YAML)."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml

from .models import CharacterProfile, Route, ServerProfile


class ConfigError(Exception):
    pass


@dataclass
class Bundle:
    profile: CharacterProfile
    server: ServerProfile
    routes: dict = field(default_factory=dict)     # nome lógico -> Route
    profile_path: Path | None = None
    server_path: Path | None = None
    route_paths: dict = field(default_factory=dict)
    warnings: list = field(default_factory=list)


def read_yaml(path: Path) -> dict:
    with open(path, encoding="utf-8") as fh:
        data = yaml.safe_load(fh) or {}
    if not isinstance(data, dict):
        raise ConfigError(f"{path}: conteúdo deve ser um mapa YAML")
    return data


def write_yaml(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        yaml.safe_dump(data, fh, allow_unicode=True, sort_keys=False)


def _resolve(base: Path, ref: str) -> Path:
    p = Path(ref)
    if p.is_absolute():
        return p
    cand = (base / p).resolve()
    if cand.exists():
        return cand
    # fallback: pasta profiles/ (pai do diretório do perfil)
    alt = (base.parent / p).resolve()
    return alt if alt.exists() else cand


def load_route(path: Path) -> Route:
    try:
        return Route.model_validate(read_yaml(path))
    except ConfigError:
        raise
    except Exception as exc:
        raise ConfigError(f"rota {path}: {exc}") from exc


def validate_bundle(b: Bundle) -> list:
    """Validações cruzadas. Retorna avisos; levanta ConfigError para erros."""
    warnings = []
    p, s = b.profile, b.server
    forbidden = [z for z in p.danger_zones if z.forbidden]
    for lname, route in b.routes.items():
        for i, wp in enumerate(route.waypoints):
            pos = wp.position()
            if pos is None:
                continue
            for z in forbidden:
                if z.r().contains(pos):
                    raise ConfigError(f"rota '{lname}' waypoint {i} {pos} está na zona proibida "
                                      f"'{z.name}'")
    for rule in list(p.healing) + list(p.attacks):
        group = rule.cooldown_group
        if group not in s.cooldown_groups:
            warnings.append(f"grupo de cooldown '{group}' (regra '{rule.name}') não definido no "
                            f"servidor; usando default_cooldown={s.default_cooldown}s")
        if rule.consumes and rule.consumes not in p.supplies:
            warnings.append(f"regra '{rule.name}' consome '{rule.consumes}' sem regra de suprimento")
    for item, rule in p.supplies.items():
        info = s.items.get(item)
        if rule.buy and (info is None or info.buy_price is None):
            warnings.append(f"suprimento '{item}' sem preço de compra confirmado: compra desativada")
    overlap = set(p.loot.sell) & p.protected_items()
    if overlap:
        raise ConfigError(f"itens protegidos não podem estar na lista de venda: {sorted(overlap)}")
    overlap = set(p.loot.deposit) & set(p.supplies)
    if overlap:
        warnings.append(f"itens de suprimento na lista de depósito (serão mantidos até a reserva): "
                        f"{sorted(overlap)}")
    if not s.client.verified:
        warnings.append("cliente/versão do servidor ainda não verificados (client.verified=false)")
    if not p.safety.client_window_title:
        warnings.append("safety.client_window_title vazio: backend real não enviará comandos")
    return warnings


def load_bundle(profile_path: str | Path) -> Bundle:
    profile_path = Path(profile_path).resolve()
    try:
        profile = CharacterProfile.model_validate(read_yaml(profile_path))
    except ConfigError:
        raise
    except Exception as exc:
        raise ConfigError(f"perfil {profile_path}: {exc}") from exc
    server_path = _resolve(profile_path.parent, profile.server)
    try:
        server = ServerProfile.model_validate(read_yaml(server_path))
    except Exception as exc:
        raise ConfigError(f"servidor {server_path}: {exc}") from exc
    b = Bundle(profile=profile, server=server, profile_path=profile_path, server_path=server_path)
    for lname in ("to_hunt", "to_town", "hunt_loop"):
        ref = getattr(profile.routes, lname)
        rp = _resolve(profile_path.parent, ref)
        b.routes[lname] = load_route(rp)
        b.route_paths[lname] = rp
    b.warnings = validate_bundle(b)
    return b
