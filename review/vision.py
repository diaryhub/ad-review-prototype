"""이미지 심의: Vision LLM으로 글자·위치를 읽고, 문구 심의와 같은 엔진으로 판정한 뒤 이미지에 번호를 표시한다."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import logging

from langchain_core.messages import HumanMessage
from langchain_openai import ChatOpenAI
from PIL import Image, ImageDraw, ImageFont, ImageOps

from review.config import DATA, Settings
from review.judge import Reviewer, _parse_json

log = logging.getLogger(__name__)
SAMPLE_PNG = DATA / "samples" / "banner.png"
SAMPLE_JSON = DATA / "samples" / "banner.json"
MAX_SIDE = 1600  # 휴대폰 사진은 크다: 글자 읽기에 충분한 크기로 줄여 보낸다
BLOCK_COLOR = (49, 130, 206)
RISK_COLORS = {"높음": (229, 62, 62), "중간": (237, 137, 54), "낮음": (214, 178, 0)}

OCR_PROMPT = """이 금융 광고 이미지에 보이는 글자를 빠짐없이 읽어라. 한 줄 또는 한 덩어리를 블록 하나로 한다.
버튼, 각주, 로고 글자도 포함한다. 다음 JSON만 출력한다:
{"blocks":[{"text":"이미지에 적힌 그대로","box_2d":[ymin,xmin,ymax,xmax]}]}
box_2d는 이미지 크기를 0~1000으로 정규화한 정수 좌표다. 위에서 아래, 왼쪽에서 오른쪽 순서로 적는다."""


class VisionUnavailable(RuntimeError):
    pass


def prepare_image(image: bytes, mime: str) -> tuple[bytes, str]:
    """휴대폰 사진의 회전 정보(EXIF)를 반영하고, 긴 변이 MAX_SIDE를 넘으면 줄여 JPEG로 바꾼다.

    이미 작고 회전 정보가 없는 이미지(캡처·샘플 배너)는 그대로 둔다.
    """
    img = Image.open(io.BytesIO(image))
    rotated = img.getexif().get(0x0112, 1) not in (None, 1)
    if max(img.size) <= MAX_SIDE and not rotated:
        return image, mime
    img = ImageOps.exif_transpose(img).convert("RGB")
    img.thumbnail((MAX_SIDE, MAX_SIDE))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=88)
    return buf.getvalue(), "image/jpeg"


def _font(size: int):
    for path in ("C:/Windows/Fonts/malgunbd.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"):
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    return ImageFont.load_default(size=size)


def _marker(d: ImageDraw.ImageDraw, cx: int, cy: int, r: int, label: str, color, font) -> None:
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=color, outline="white", width=2)
    d.text((cx, cy), label, font=font, fill="white", anchor="mm")


def _px_box(box: list[int], W: int, H: int, pad: int = 0) -> tuple[float, float, float, float]:
    y0, x0, y1, x1 = box
    return (x0 * W / 1000 - pad, y0 * H / 1000 - pad, x1 * W / 1000 + pad, y1 * H / 1000 + pad)


def draw_blocks(image: bytes, blocks: list[dict]) -> bytes:
    """글자 확인 단계: 읽은 글자 블록마다 파란 상자와 블록 번호를 그린다. 제외한 블록은 회색 점선 느낌으로."""
    img = Image.open(io.BytesIO(image)).convert("RGB")
    W, H = img.size
    d = ImageDraw.Draw(img)
    r = max(11, W // 70)
    font = _font(int(r * 1.1))
    for i, b in enumerate(blocks):
        if not b.get("box_2d"):
            continue
        color = BLOCK_COLOR if b.get("include", True) else (150, 150, 150)
        box = _px_box(b["box_2d"], W, H, 3)
        d.rectangle(box, outline=color, width=max(2, W // 400))
        _marker(d, int(box[0] + r), int(box[1] - r - 2) if box[1] > 2 * r + 4 else int(box[3] + r + 2),
                r, str(i + 1), color, font)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _sample_blocks(image: bytes) -> list[dict] | None:
    if SAMPLE_PNG.exists() and SAMPLE_JSON.exists() and \
            hashlib.sha256(image).digest() == hashlib.sha256(SAMPLE_PNG.read_bytes()).digest():
        return json.loads(SAMPLE_JSON.read_text(encoding="utf-8"))["blocks"]
    return None


def read_blocks(image: bytes, mime: str, settings: Settings) -> tuple[list[dict], str]:
    """(블록 목록, 글자 읽은 방법)"""
    if settings.vision_model:
        llm = ChatOpenAI(model=settings.vision_model, api_key=settings.api_key, base_url=settings.base_url,
                         temperature=0, timeout=90)
        url = f"data:{mime};base64,{base64.b64encode(image).decode()}"
        msg = HumanMessage(content=[{"type": "text", "text": OCR_PROMPT},
                                    {"type": "image_url", "image_url": {"url": url}}])
        resp = llm.bind(response_format={"type": "json_object"}).invoke([msg])
        data = _parse_json(resp.content if isinstance(resp.content, str) else str(resp.content))
        blocks = [b for b in data.get("blocks", []) if str(b.get("text", "")).strip()]
        return blocks, f"Vision LLM ({settings.vision_model})"
    sample = _sample_blocks(image)
    if sample is not None:
        return sample, "샘플 배너에 저장된 글자 위치 (오프라인)"
    raise VisionUnavailable("이미지 심의에는 Vision LLM이 필요해요. OPENAI_API_KEY 또는 GEMINI_API_KEY를 설정하거나, "
                            "샘플 배너로 시험해 보세요.")


def _char_weight(text: str) -> float:
    """글자 수 (한글 1자 = 1, 숫자·영문·기호 = 0.55, 띄어쓰기 = 0)."""
    return sum(1.0 if "가" <= ch <= "힣" else 0.0 if ch.isspace() else 0.55 for ch in text)


def glyph_size(b: dict) -> float:
    """글자 한 자의 크기 추정: √(상자 넓이 / 글자 수).

    상자 높이만 쓰면 AI가 작은 글씨 상자를 실제보다 넉넉하게 그려 작은 글씨가 커 보인다
    (합성 사진에서 각주 실제 0.18 → 높이로 0.30). 넓이를 글자 수로 나누면 오차가 절반쯤으로 줄고
    여러 줄로 묶인 블록에도 덜 흔들린다 (scripts/make_synth_photos.py 세트로 확인).
    """
    box = b.get("box_2d") or [0, 0, 0, 0]
    h, w = max(1, box[2] - box[0]), max(1, box[3] - box[1])
    return (h * w / max(_char_weight(str(b.get("text", ""))), 1.0)) ** 0.5


def assign_sizes(blocks: list[dict]) -> list[dict]:
    """글자 크기를 가장 큰 글자와 비교해 large / medium / small로 나눈다."""
    smax = max((glyph_size(b) for b in blocks), default=1)
    out = []
    for b in blocks:
        r = glyph_size(b) / smax
        out.append({"text": str(b["text"]).strip(), "box_2d": b.get("box_2d"),
                    "size": "large" if r >= 0.5 else "small" if r <= 0.25 else "medium"})
    return out


def _block_ranges(blocks: list[dict]) -> tuple[str, list[tuple[int, int]]]:
    text, ranges = "", []
    for b in blocks:
        if text:
            text += "\n"
        ranges.append((len(text), len(text) + len(b["text"])))
        text += b["text"]
    return text, ranges


def annotate(image: bytes, blocks: list[dict], findings: list[dict]) -> bytes:
    img = Image.open(io.BytesIO(image)).convert("RGB")
    W, H = img.size
    d = ImageDraw.Draw(img)
    r = max(14, W // 50)
    f = _font(int(r * 1.2))
    placed: list[tuple[int, int]] = []
    for fd in findings:
        if fd.get("block") is None or not blocks[fd["block"]].get("box_2d"):
            continue
        box = _px_box(blocks[fd["block"]]["box_2d"], W, H, 5)
        color = RISK_COLORS.get(fd["risk"], (229, 62, 62))
        d.rectangle(box, outline=color, width=max(3, W // 300))
        cx, cy = int(box[2] + r + 4), int((box[1] + box[3]) / 2)
        while any(abs(cx - px) < 2 * r and abs(cy - py) < 2 * r for px, py in placed):
            cx += 2 * r + 4  # 같은 블록에 여러 건이면 오른쪽으로 비킨다
        if cx > W - r - 2:  # 오른쪽 끝을 넘으면 상자 아래에 둔다
            cx, cy = int(box[0] + r), int(box[3] + r + 4)
        placed.append((cx, cy))
        _marker(d, cx, cy, r, str(fd["no"]), color, f)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def read_image(settings: Settings, image: bytes, mime: str) -> dict:
    """1단계: 사진을 다듬고 글자 블록(글자 + 위치 + 크기)을 읽는다. 판정은 하지 않는다."""
    image, mime = prepare_image(image, mime)
    raw, how = read_blocks(image, mime, settings)
    blocks = [{**b, "include": True} for b in assign_sizes(raw)]
    if not blocks:
        raise ValueError("이미지에서 글자를 찾지 못했어요. 광고 부분이 화면에 꽉 차게 다시 찍어 보세요.")
    return {"image_b64": base64.b64encode(image).decode(), "mime": mime, "ocr": how, "blocks": blocks,
            "boxed_png": base64.b64encode(draw_blocks(image, blocks)).decode()}


def judge_blocks(reviewer: Reviewer, image: bytes, blocks: list[dict], how: str = "",
                 extra: list[dict] | None = None) -> dict:
    """2단계: 담당자가 확인·수정한 글자 블록으로 판정하고, 사진에 지적 번호를 그린다.

    include가 False인 블록(배경 간판 등)은 빼고, 남은 블록끼리 글자 크기를 다시 비교한다.
    """
    kept = [{"text": str(b["text"]).strip(), "box_2d": b.get("box_2d")}
            for b in blocks if b.get("include", True) and str(b.get("text", "")).strip()]
    blocks = assign_sizes(kept)
    if not blocks:
        raise ValueError("판정할 글자가 없어요. 글자 블록을 하나 이상 포함해 주세요.")
    text, ranges = _block_ranges(blocks)
    result = reviewer.review(text, layout=blocks, extra=extra)

    # 판정 구간을 글자 블록에 연결
    for fd in result["findings"]:
        if fd["block"] is None and fd["start"] is not None:
            fd["block"] = next((i for i, (s, e) in enumerate(ranges) if s <= fd["start"] < e), None)
        if fd["block"] is None:
            compact = fd["span"].replace(" ", "")
            fd["block"] = next((i for i, b in enumerate(blocks)
                                if compact and (compact in b["text"].replace(" ", "")
                                                or b["text"].replace(" ", "") in compact)), None)

    result["blocks"] = blocks
    result["ocr"] = how
    result["annotated_png"] = base64.b64encode(annotate(image, blocks, result["findings"])).decode()
    return result


def review_image(reviewer: Reviewer, image: bytes, mime: str) -> dict:
    """한 번에: 글자 읽기 → 판정 (API의 /review/image)."""
    read = read_image(reviewer.settings, image, mime)
    return judge_blocks(reviewer, base64.b64decode(read["image_b64"]), read["blocks"], read["ocr"])
