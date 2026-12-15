"""LaunchDarkly messages-mode completion; proposals never overwrite evidence."""
from __future__ import annotations
import asyncio
import json
import os
import re
from collections.abc import Awaitable, Callable
from .rpe_provider import Disabled, Upstream

DEFAULT_KEY = "melodyfire-rpe-completions"
NUMBER_FIELDS = (
    "width", "height", "aspect_ratio", "mean_luminance", "contrast_p95_p05",
    "edge_density", "symmetry_lr", "symmetry_tb", "transparent_fraction"
)

def config_key() -> str:
    return os.getenv("RPE_LD_CONFIG_KEY", DEFAULT_KEY).strip()

def configured() -> bool:
    return bool(os.getenv("RPE_ALLOW_COMPLETION") == "1"
        and re.fullmatch(r"[A-Za-z0-9._-]{1,128}", config_key())
        and os.getenv("LD_SDK_KEY", "").strip()
        and os.getenv("OPENAI_API_KEY", "").strip())

def evidence(report: dict) -> dict:
    # Explicit projection from app-generated fields only. No images, filenames,
    # hashes, user IDs, editable prompts, or arbitrary model strings.
    m = report["measurements"]
    palette = [
        {k: p[k] for k in ("hex", "hue_family", "fraction")}
        for p in m["palette"][:6]
    ]
    return {
        "measurements": {k: m[k] for k in NUMBER_FIELDS if k in m},
        "sampled_palette": palette,
        "local_tokens": report["tokens"],
        "scope": "derived_from_sampled_pixels_only",
    }

def validate(output: object) -> dict:
    if type(output) is not dict or set(output) != {"prompt", "notes"}:
        raise Upstream("Completion response failed the local shape check.")
    prompt, notes = output["prompt"], output["notes"]
    if type(prompt) is not str or not prompt.strip() or len(prompt) > 3200:
        raise Upstream("Completion prompt is empty or too long.")
    if type(notes) is not list or len(notes) > 12 or any(type(n) is not str or not n.strip() or len(n) > 320 for n in notes):
        raise Upstream("Completion notes failed the local bounds check.")
    return {"prompt": prompt, "notes": notes}

async def invoke_openai_messages(key: str, user_input: str) -> object:
    from launchdarkly_ai_openai_messages import openai_messages
    result = await openai_messages(key, user_input, {"kind": "rpe", "key": "melodyfire-rpe-workbench"})
    return result.response

async def run(report: dict, invoke: Callable[[str, str], Awaitable[object]] = invoke_openai_messages) -> dict:
    if not configured():
        raise Disabled("LaunchDarkly completion is not enabled or configured.")
    user_input = json.dumps(evidence(report), separators=(",", ":"), allow_nan=False)
    if len(user_input) > 6000:
        raise Upstream("Completion evidence exceeds its configured limit.")
    try:
        out = await asyncio.wait_for(invoke(config_key(), user_input), timeout=30)
    except Exception as ex:
        raise Upstream("LaunchDarkly completion was unavailable, disabled, or timed out.") from ex
    return {**validate(out), "config_key": config_key(), "classification": "model_proposed_not_measured", "release_authority": False}
