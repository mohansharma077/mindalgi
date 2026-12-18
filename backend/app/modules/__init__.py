"""Mindalgi product modules.

Each product (the AI Video Clipper today, more later) lives in its own package under app/modules and plugs
into the shared platform through a `Module` manifest: its studio routes (mounted behind sign-in and the
active workspace), its admin routes (platform admins only), its background job kinds and optional startup /
shutdown hooks. Users, workspaces, roles, plans, credits, billing, storage and the job queue are shared.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from fastapi import APIRouter


@dataclass
class Module:
    key: str                     # stable id, also the plan feature key that gates the routes
    name: str                    # product name shown to people
    studio_routers: list[APIRouter] = field(default_factory=list)
    admin_routers: list[APIRouter] = field(default_factory=list)
    jobs: dict[str, Callable] = field(default_factory=dict)  # job kind -> handler(db, kind, payload, progress)
    on_start: Callable[[], None] | None = None
    on_stop: Callable[[], None] | None = None


def all_modules() -> list[Module]:
    from . import clipping, series

    return [clipping.manifest(), series.manifest()]


def job_handler(kind: str) -> Callable | None:
    for m in all_modules():
        if kind in m.jobs:
            return m.jobs[kind]
    return None
