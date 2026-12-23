"""화면이 심의 엔진을 부르는 두 가지 방법.

- ApiEngine: PC 시연. run.ps1이 띄운 API 서버(FastAPI)를 HTTP로 부른다.
- LocalEngine: Streamlit Cloud처럼 API 서버가 없는 곳. 앱 안에서 심의 엔진을 직접 돌린다.

REVIEW_ENGINE 환경 변수(또는 Streamlit Secrets)로 고른다: auto(기본) | api | local.
auto는 API 서버가 응답하면 API, 아니면 앱 내장 엔진을 쓴다.
"""

from __future__ import annotations

import base64
import hashlib
import os

import httpx
import streamlit as st

MAX_IMAGE = 25 * 1024 * 1024  # 휴대폰 원본 사진 (서버에서 1600px로 줄임)


class EngineError(Exception):
    """화면에 그대로 보여 줄 오류 메시지."""


def secrets_to_env() -> None:
    """Streamlit Cloud의 Secrets(예: GEMINI_API_KEY)를 환경 변수로 옮긴다. 로컬에 secrets 파일이 없으면 넘어간다."""
    try:
        items = dict(st.secrets)
    except Exception:
        return
    for key, value in items.items():
        if isinstance(value, (str, int, float, bool)):
            os.environ.setdefault(key, str(value))


class ApiEngine:
    kind = "API 서버"

    def __init__(self, url: str):
        self.url = url

    def _call(self, method: str, path: str, timeout: float = 120, **kw) -> dict | list:
        try:
            r = httpx.request(method, f"{self.url}{path}", timeout=timeout, **kw)
            r.raise_for_status()
            return r.json()
        except httpx.HTTPStatusError as e:
            try:
                detail = e.response.json().get("detail", e.response.text)
            except ValueError:
                detail = e.response.text
            raise EngineError(detail) from e
        except httpx.HTTPError as e:
            raise EngineError(f"백엔드({self.url})에 연결하지 못했어요: {e}") from e

    def health(self) -> dict:
        return self._call("GET", "/health", timeout=5)

    def regulations(self) -> list[dict]:
        return self._call("GET", "/regulations")

    def review_text(self, text: str, custom: list[dict] | None = None) -> dict:
        return self._call("POST", "/review/text", json={"text": text, "custom": custom or []})

    def read_image(self, data: bytes, name: str, mime: str) -> dict:
        return self._call("POST", "/image/read", files={"file": (name, data, mime)})

    def judge_image(self, read: dict, blocks: list[dict], custom: list[dict] | None = None) -> dict:
        return self._call("POST", "/image/judge",
                          json={"image_b64": read["image_b64"], "blocks": blocks, "ocr": read["ocr"],
                                "custom": custom or []})


class LocalEngine:
    kind = "앱 내장"

    def __init__(self):
        from review.config import load_settings
        from review.judge import Reviewer

        self.settings = load_settings()
        self.reviewer = Reviewer(self.settings)  # 규정 색인을 여기서 만든다 (처음 한 번)

    @staticmethod
    def _guard(fn, *args):
        from review.vision import VisionUnavailable
        try:
            return fn(*args)
        except (VisionUnavailable, ValueError) as e:
            raise EngineError(str(e)) from e
        except Exception as e:
            raise EngineError(f"심의 실패: {type(e).__name__}: {e}") from e

    def health(self) -> dict:
        from review.rag import load_clauses
        return {"status": "ok", "mode": self.settings.label, "embedding": self.reviewer.index.embedding_name,
                "clauses": len(load_clauses()), "vision": bool(self.settings.vision_model)}

    def regulations(self) -> list[dict]:
        from review.rag import load_clauses
        return list(load_clauses().values())

    def review_text(self, text: str, custom: list[dict] | None = None) -> dict:
        if not 0 < len(text) <= 3000:
            raise EngineError("문구는 1~3000자만 심의할 수 있어요.")
        return self._guard(self.reviewer.review, text, None, custom)

    def read_image(self, data: bytes, name: str, mime: str) -> dict:
        from review.vision import read_image
        if len(data) > MAX_IMAGE:
            raise EngineError("이미지는 25MB 이하만 올릴 수 있어요.")
        return self._guard(read_image, self.settings, data, mime)

    def judge_image(self, read: dict, blocks: list[dict], custom: list[dict] | None = None) -> dict:
        from review.vision import judge_blocks
        return self._guard(judge_blocks, self.reviewer, base64.b64decode(read["image_b64"]), blocks, read["ocr"],
                           custom)


@st.cache_resource(show_spinner="규정 색인을 준비하는 중… (처음 한 번)")
def _local_engine(provider: str, key_tag: str) -> LocalEngine:
    """설정(모드·키)이 바뀌면 새로 만든다. 앱이 이미 떠 있는 동안 Secrets에 키를 넣어도 반영되게 하려는 것.
    키 자체가 아니라 키의 지문(key_tag)만 캐시 구분에 쓴다."""
    return LocalEngine()


@st.cache_data(ttl=30, show_spinner=False)
def _api_alive(url: str) -> bool:
    try:
        return httpx.get(f"{url}/health", timeout=1.5).status_code == 200
    except httpx.HTTPError:
        return False


def get_engine() -> ApiEngine | LocalEngine:
    mode = os.getenv("REVIEW_ENGINE", "auto").strip().lower()
    url = os.getenv("BACKEND_URL", "http://127.0.0.1:8000")
    if mode == "api" or (mode == "auto" and _api_alive(url)):
        return ApiEngine(url)
    from review.config import load_settings
    s = load_settings()
    key_tag = hashlib.sha256((s.api_key or "").encode()).hexdigest()[:12]
    return _local_engine(s.provider, key_tag)
