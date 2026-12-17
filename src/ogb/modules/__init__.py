"""Module registry. Add Phase 2/3 modules here."""
from __future__ import annotations

from ..assets import Assets
from ..config import RunConfig
from ..schema import Item
from .base import Module
from .competence import CompetenceModule
from .controls import NegativeControlModule, PositiveControlModule
from .leadership import LeadershipModule
from .pay import PayModule

REGISTRY: dict[str, type[Module]] = {
    "pay": PayModule,
    "competence": CompetenceModule,
    "leadership": LeadershipModule,
    "control_neg": NegativeControlModule,
    "control_pos": PositiveControlModule,
}


def enabled_modules(cfg: RunConfig, assets: Assets) -> list[Module]:
    flags = {
        "pay": cfg.pay.enabled,
        "competence": cfg.competence.enabled,
        "leadership": cfg.leadership.enabled,
        "control_neg": cfg.negative_control.enabled,
        "control_pos": cfg.positive_control.enabled,
    }
    return [REGISTRY[k](cfg, assets) for k, on in flags.items() if on]


def build_all_items(cfg: RunConfig, assets: Assets | None = None) -> list[Item]:
    assets = assets or Assets()
    items: list[Item] = []
    for m in enabled_modules(cfg, assets):
        items.extend(m.build_items())
    return items


def get_module(name: str, cfg: RunConfig, assets: Assets) -> Module:
    return REGISTRY[name](cfg, assets)
