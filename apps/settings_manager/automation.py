"""Workspace automation settings: one schema drives the form and the readers."""

from __future__ import annotations

from .helpers import get_setting
from .models import WorkspaceSetting

# (key, kind, label, help)
SCHEMA = [
    (
        "Difundir video",
        [
            (
                "broadcast.stagger_minutes",
                int,
                "Minutos entre una red y la siguiente",
                "Evita que todas las redes publiquen en el mismo segundo.",
            ),
            (
                "broadcast.also_story",
                bool,
                "Subir también como historia (Instagram y Facebook)",
                "Viene marcado por defecto en Difundir.",
            ),
            (
                "broadcast.caption_suffix",
                str,
                "Texto final en cada publicación",
                "Hashtags o firma. Se agrega al final del texto, menos en historias.",
            ),
            (
                "broadcast.reel_max_seconds",
                int,
                "Segundos máximos de un Reel en Facebook",
                "Más largo que esto va como video normal.",
            ),
            (
                "broadcast.short_max_seconds",
                int,
                "Segundos máximos de un Short de YouTube",
                "Más largo que esto va como video normal.",
            ),
        ],
    ),
    (
        "Historias y recuerdos",
        [
            (
                "stories.times",
                str,
                "Horarios de publicación (hora de Chile)",
                "Separados por coma, por ejemplo 09:30, 13:30, 19:30.",
            ),
            ("stories.max_batch", int, "Máximo de recuerdos por tanda", ""),
        ],
    ),
    (
        "Respuestas automáticas",
        [
            (
                "autoreply.enabled",
                bool,
                "Respuestas automáticas activadas",
                "Interruptor general: apagado, ninguna regla responde.",
            ),
            (
                "autoreply.max_age_hours",
                int,
                "Solo responder mensajes de las últimas N horas",
                "Evita contestar mensajes viejos.",
            ),
        ],
    ),
    (
        "Clips desde YouTube",
        [
            ("youtube.clip_seconds", int, "Duración del clip", "Segundos que se recortan del video de YouTube."),
            ("youtube.clip_vertical", bool, "Recortar en vertical 9:16", "Si no, se mantiene el formato original."),
        ],
    ),
]

KINDS = {key: kind for _, rows in SCHEMA for key, kind, *_ in rows}


def coerce(key: str, value):
    kind = KINDS[key]
    if kind is bool:
        return bool(value)
    if kind is int:
        return int(value)
    return str(value or "").strip()


def ws(workspace_id, key: str):
    """Current value of ``key`` for the workspace, falling back to the default."""
    value = get_setting(workspace_id, key)
    try:
        return coerce(key, value)
    except (TypeError, ValueError):
        from .defaults import APP_DEFAULTS

        return APP_DEFAULTS[key]


def save(workspace, data: dict) -> list[str]:
    """Store submitted values; returns error messages (nothing saved on error)."""
    errors, clean = [], {}
    for key, kind in KINDS.items():
        raw = data.get(key)
        if kind is bool:
            clean[key] = raw in ("on", "1", "true", True)
            continue
        if kind is int:
            try:
                number = int(raw)
                if number < 0:
                    raise ValueError
            except (TypeError, ValueError):
                errors.append(f"{key}: escribe un número entero (0 o más).")
                continue
            clean[key] = number
            continue
        clean[key] = str(raw or "").strip()
    if not errors:
        for key, value in clean.items():
            WorkspaceSetting.objects.update_or_create(workspace=workspace, key=key, defaults={"value": value})
    return errors
