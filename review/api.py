"""심의 API (FastAPI). 실행: uvicorn review.api:app --port 8000"""

from __future__ import annotations

import base64
import logging
from contextlib import asynccontextmanager
from functools import lru_cache

from fastapi import FastAPI, File, HTTPException, UploadFile
from pydantic import BaseModel, Field

from review.config import load_settings
from review.judge import Reviewer
from review.rag import load_clauses
from review.vision import SAMPLE_PNG, VisionUnavailable, judge_blocks, read_image, review_image

log = logging.getLogger("review")
settings = load_settings()
MAX_IMAGE = 25 * 1024 * 1024  # 휴대폰 원본 사진 (서버에서 1600px로 줄임)


@lru_cache(maxsize=1)
def reviewer() -> Reviewer:
    return Reviewer(settings)


class TextRequest(BaseModel):
    text: str = Field(min_length=1, max_length=3000)
    custom: list[dict] = Field(default=[], max_length=50, description="직접 넣은 규정: title, text")


class JudgeRequest(BaseModel):
    image_b64: str = Field(description="/image/read가 돌려준 (줄인) 이미지")
    blocks: list[dict] = Field(description="확인·수정한 글자 블록: text, box_2d, include")
    ocr: str = ""
    custom: list[dict] = Field(default=[], max_length=50, description="직접 넣은 규정: title, text")


async def _image(file: UploadFile) -> tuple[bytes, str]:
    data = await file.read()
    if len(data) > MAX_IMAGE:
        raise HTTPException(413, "이미지는 25MB 이하만 올릴 수 있어요.")
    mime = file.content_type or "image/png"
    if not mime.startswith("image/"):
        raise HTTPException(415, "이미지 파일(PNG, JPG)만 올릴 수 있어요.")
    return data, mime


def _run(fn, *args):
    try:
        return fn(*args)
    except VisionUnavailable as e:
        raise HTTPException(400, str(e)) from e
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    except Exception as e:
        log.exception("image review failed")
        raise HTTPException(502, f"이미지 심의 실패: {type(e).__name__}: {e}") from e


@asynccontextmanager
async def lifespan(_app: FastAPI):
    reviewer()  # 시작할 때 규정 색인을 미리 만든다
    yield


app = FastAPI(title="금소법 광고·문구 심의 AI", lifespan=lifespan)


@app.get("/health")
def health() -> dict:
    r = reviewer()
    return {"status": "ok", "mode": settings.label, "embedding": r.index.embedding_name,
            "clauses": len(load_clauses()), "vision": bool(settings.vision_model)}


@app.get("/regulations")
def regulations() -> list[dict]:
    return list(load_clauses().values())


@app.post("/review/text")
def review_text(req: TextRequest) -> dict:
    return reviewer().review(req.text, extra=req.custom)


@app.post("/review/image")
async def review_image_api(file: UploadFile = File(...)) -> dict:
    """한 번에: 글자 읽기 → 판정."""
    data, mime = await _image(file)
    return _run(review_image, reviewer(), data, mime)


@app.post("/image/read")
async def image_read(file: UploadFile = File(...)) -> dict:
    """1단계: 사진을 줄이고 글자 블록을 읽는다 (판정 전 담당자 확인용)."""
    data, mime = await _image(file)
    return _run(read_image, settings, data, mime)


@app.post("/image/judge")
def image_judge(req: JudgeRequest) -> dict:
    """2단계: 확인·수정한 글자 블록으로 판정한다."""
    return _run(judge_blocks, reviewer(), base64.b64decode(req.image_b64), req.blocks, req.ocr, req.custom)


@app.get("/samples/banner.png")
def sample_banner():
    from fastapi.responses import FileResponse
    return FileResponse(SAMPLE_PNG, media_type="image/png")
