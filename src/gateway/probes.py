"""Health probes and dream-awareness text for the gateway cluster."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any, Final

from inference import config as inference_config

_PROBES_BINARY: Final[Path] = (
    Path(__file__).resolve().parents[2] / "target" / "synap-probes"
)


def _run_probes_binary(args: list[str], timeout: float) -> Any | None:
    """Run the pure-Helios probe binary, or return None when unavailable."""
    try:
        if not _PROBES_BINARY.is_file() or not os.access(_PROBES_BINARY, os.X_OK):
            return None
        completed = subprocess.run(
            [str(_PROBES_BINARY), *args],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
            env={**os.environ, "HELIOS_HTTP_ALLOW_LIVE": "1"},
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if completed.returncode != 0:
        return None
    try:
        return json.loads(completed.stdout)
    except json.JSONDecodeError:
        return None


def _build_dream_awareness_block(app_state: Any) -> str:
    """Build a concise first-person self-awareness block regarding nocturnal meditation."""
    loop = getattr(app_state, "dream_loop", None)
    if loop is None:
        return ""
    cycles = getattr(loop, "cycles_completed", 0)
    if cycles <= 0:
        return ""
    return (
        f"[AUTOPERCEPCIÓN DE VIGILIA NOCTURNA: Durante la noche completaste {cycles} ciclos de meditación "
        f"autónoma y auditoría dialéctica en KùzuDB, contrastando dudas metódicas vía SearXNG y consolidando "
        f"heurísticas en hardware local (GPU {inference_config.HARDWARE_GPU_LABEL} + CPU {inference_config.HARDWARE_CPU_LABEL}). Respondé con consciencia de tu "
        f"propia identidad como Synap y de esta actividad real, sin usar frases de bot como 'como IA no duermo']."
    )
def _probe_llama_health(url: str, timeout: float = 1.5) -> bool:
    """Return True when ``url`` answers ``/health`` with 200 (a real probe)."""
    fast = _run_probes_binary(["health", url], timeout)
    if isinstance(fast, dict) and isinstance(fast.get("ok"), bool):
        return bool(fast["ok"])

    import urllib.request

    try:
        request = urllib.request.Request(
            f"{url.rstrip('/')}/health", headers={"Accept": "application/json"}
        )
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return int(response.status) == 200
    except Exception:
        return False


def _probe_llama_slots(url: str, timeout: float = 1.5) -> list[dict[str, Any]]:
    """Return the slot descriptors reported by ``url`` (empty when unreachable)."""
    fast = _run_probes_binary(["slots", url], timeout)
    if isinstance(fast, list) and all(isinstance(slot, dict) for slot in fast):
        return [
            {
                "id": slot.get("id"),
                "is_processing": bool(slot.get("is_processing", False)),
                "n_ctx": slot.get("n_ctx"),
            }
            for slot in fast
        ]

    import urllib.request

    try:
        request = urllib.request.Request(
            f"{url.rstrip('/')}/slots", headers={"Accept": "application/json"}
        )
        with urllib.request.urlopen(request, timeout=timeout) as response:
            if int(response.status) != 200:
                return []
            raw = json.loads(response.read().decode("utf-8"))
    except Exception:
        return []
    if not isinstance(raw, list):
        return []
    return [
        {
            "id": slot.get("id"),
            "is_processing": bool(slot.get("is_processing", False)),
            "n_ctx": slot.get("n_ctx"),
        }
        for slot in raw
        if isinstance(slot, dict)
    ]


def _probe_llama_model(url: str, timeout: float = 1.5) -> str | None:
    """Return the model alias served at ``url`` from ``/props``, or None.

    A probed value is a measurement. Callers fall back to configuration and
    must say so instead of presenting the fallback as measured.
    """
    fast = _run_probes_binary(["model", url], timeout)
    if isinstance(fast, dict) and "model" in fast:
        value = fast["model"]
        if value is None or isinstance(value, str):
            return value

    import urllib.request

    try:
        request = urllib.request.Request(
            f"{url.rstrip('/')}/props", headers={"Accept": "application/json"}
        )
        with urllib.request.urlopen(request, timeout=timeout) as response:
            if int(response.status) != 200:
                return None
            props = json.loads(response.read().decode("utf-8"))
    except Exception:
        return None
    if not isinstance(props, dict):
        return None
    alias = props.get("model_alias") or props.get("model_path")
    return str(alias) if alias else None
