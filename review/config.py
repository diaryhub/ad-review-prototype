"""실행 설정. 환경 변수 또는 프로젝트 루트의 .env에서 읽는다."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
GEMINI_OPENAI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"


def _load_dotenv(path: Path) -> None:
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, _, value = line.partition("=")
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_dotenv(ROOT / ".env")


@dataclass(frozen=True)
class Settings:
    provider: str               # "openai" | "gemini" | "offline"
    chat_model: str | None      # 판정 LLM (텍스트)
    vision_model: str | None    # 이미지 글자 읽기 LLM
    embed_model: str | None     # None이면 로컬 n-gram 임베딩
    api_key: str | None
    base_url: str | None

    @property
    def label(self) -> str:
        if self.provider == "offline":
            return "offline (규칙 기반 판정 · 로컬 임베딩)"
        return f"{self.provider} · 판정 {self.chat_model} · 임베딩 {self.embed_model or 'local'}"


def load_settings() -> Settings:
    provider = os.getenv("LLM_PROVIDER", "auto").strip().lower()
    if provider == "auto":
        provider = "openai" if os.getenv("OPENAI_API_KEY") else "gemini" if os.getenv("GEMINI_API_KEY") else "offline"

    if provider == "openai":
        chat = os.getenv("OPENAI_MODEL", "gpt-4.1-mini")
        return Settings("openai", chat, os.getenv("OPENAI_VISION_MODEL", chat),
                        os.getenv("OPENAI_EMBED_MODEL", "text-embedding-3-small"),
                        os.getenv("OPENAI_API_KEY"), os.getenv("OPENAI_BASE_URL"))
    if provider == "gemini":
        chat = os.getenv("GEMINI_MODEL", "gemini-flash-latest")
        return Settings("gemini", chat, os.getenv("GEMINI_VISION_MODEL", chat),
                        os.getenv("GEMINI_EMBED_MODEL", "gemini-embedding-001"),
                        os.getenv("GEMINI_API_KEY"), GEMINI_OPENAI_BASE_URL)
    return Settings("offline", None, None, None, None, None)
