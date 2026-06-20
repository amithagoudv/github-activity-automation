"""
ai_generator.py — Optional AI-powered project description generator.

Tries the HuggingFace Inference API (free tier).
Falls back gracefully to built-in descriptions when the API is
unavailable, the token is missing, or quota is exceeded.
"""

from __future__ import annotations

import os
import re

import requests

from utils import get_logger

logger = get_logger("ai_generator")

_HF_API = "https://api-inference.huggingface.co/models/{model}"
_TIMEOUT = 15  # seconds


def _call_huggingface(model: str, prompt: str, token: str) -> str | None:
    """Call the HuggingFace Inference API and return generated text, or None on failure."""
    url = _HF_API.format(model=model)
    headers = {"Authorization": f"Bearer {token}"}
    payload = {
        "inputs": prompt,
        "parameters": {
            "max_new_tokens": 120,
            "temperature": 0.85,
            "do_sample": True,
            "return_full_text": False,
        },
        "options": {"wait_for_model": True},
    }

    try:
        resp = requests.post(url, headers=headers, json=payload, timeout=_TIMEOUT)
    except requests.exceptions.RequestException as exc:
        logger.warning("HuggingFace API network error: %s", exc)
        return None

    if resp.status_code == 503:
        logger.warning("HuggingFace model is loading (503). Falling back to built-in description.")
        return None

    if not resp.ok:
        logger.warning(
            "HuggingFace API returned HTTP %s: %s", resp.status_code, resp.text[:200]
        )
        return None

    try:
        data = resp.json()
        # Response shape: [{"generated_text": "..."}]
        if isinstance(data, list) and data:
            raw = data[0].get("generated_text", "")
            return _clean(raw)
        if isinstance(data, dict) and "generated_text" in data:
            return _clean(data["generated_text"])
    except Exception as exc:
        logger.warning("Failed to parse HuggingFace response: %s", exc)

    return None


def _clean(text: str) -> str:
    """Strip leading/trailing whitespace and truncate to ~200 chars cleanly."""
    text = text.strip()
    # Remove anything after a double newline (model often adds rambling)
    text = text.split("\n\n")[0].strip()
    # Limit to 200 chars at a word boundary
    if len(text) > 200:
        text = text[:200].rsplit(" ", 1)[0].rstrip(".,;:") + "."
    return text


def generate_project_description(
    project_name: str,
    language: str,
    model: str,
    provider: str = "huggingface",
) -> str | None:
    """
    Generate a short project description using an external AI API.

    Returns a string on success, or None if the API is unavailable
    (caller should fall back to built-in descriptions).

    Args:
        project_name: Slug-style name of the project (e.g. "cli-todo-manager").
        language:     Programming language (e.g. "python", "javascript").
        model:        Model identifier to use.
        provider:     AI provider — currently only "huggingface" is supported.
    """
    if provider == "none":
        return None

    hf_token = os.getenv("HUGGINGFACE_TOKEN", "").strip()
    if not hf_token:
        logger.debug(
            "HUGGINGFACE_TOKEN not set — skipping AI description generation."
        )
        return None

    human_name = project_name.replace("-", " ").replace("_", " ").title()
    prompt = (
        f"Write a single concise sentence (max 25 words) describing a {language} "
        f"open-source project called '{human_name}'. "
        "Focus on what the project does, not how to use it. "
        "Output only the description sentence, nothing else."
    )

    logger.info(
        "Requesting AI-generated description from %s (model: %s) …", provider, model
    )

    if provider == "huggingface":
        result = _call_huggingface(model, prompt, hf_token)
        if result:
            logger.info("AI description: %s", result)
            return result

    logger.info("AI description unavailable — caller will use built-in fallback.")
    return None
