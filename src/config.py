"""Configuration management for local .env and Streamlit Cloud secrets."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
SAMPLES_DIR = DATA_DIR / "samples"
DB_PATH = DATA_DIR / "procurement.db"
EVAL_DATASET_PATH = DATA_DIR / "eval_dataset.json"

load_dotenv(BASE_DIR / ".env")


def _get_secret(key: str, default: str = "") -> str:
    """Read from environment first, falling back to Streamlit secrets if available."""
    val = os.getenv(key)
    if val:
        return val.strip()
    try:
        import streamlit as st

        if key in st.secrets:
            return str(st.secrets[key]).strip()
    except Exception:
        pass
    return default


@dataclass
class AppConfig:
    provider: str
    gemini_api_key: str
    gemini_model: str
    deepseek_api_key: str
    deepseek_base_url: str
    deepseek_model: str
    openai_api_key: str
    openai_base_url: str
    openai_model: str

    @classmethod
    def load(cls, override_provider: str | None = None, override_api_key: str | None = None) -> "AppConfig":
        provider = (override_provider or _get_secret("LLM_PROVIDER", "gemini")).lower()
        gemini_key = _get_secret("GEMINI_API_KEY")
        deepseek_key = _get_secret("DEEPSEEK_API_KEY")
        openai_key = _get_secret("OPENAI_API_KEY")

        if override_api_key:
            key_clean = override_api_key.strip()
            if provider == "gemini":
                gemini_key = key_clean
            elif provider == "deepseek":
                deepseek_key = key_clean
            elif provider == "openai":
                openai_key = key_clean

        return cls(
            provider=provider,
            gemini_api_key=gemini_key,
            gemini_model=_get_secret("GEMINI_MODEL", "gemini-3.5-flash-lite"),
            deepseek_api_key=deepseek_key,
            deepseek_base_url=_get_secret("DEEPSEEK_BASE_URL", "https://api.deepseek.com"),
            deepseek_model=_get_secret("DEEPSEEK_MODEL", "deepseek-chat"),
            openai_api_key=openai_key,
            openai_base_url=_get_secret("OPENAI_BASE_URL", "https://api.openai.com/v1"),
            openai_model=_get_secret("OPENAI_MODEL", "gpt-4o-mini"),
        )

    def active_api_key(self) -> str:
        if self.provider == "gemini":
            return self.gemini_api_key
        if self.provider == "deepseek":
            return self.deepseek_api_key
        if self.provider == "openai":
            return self.openai_api_key
        return ""
