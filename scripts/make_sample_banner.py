"""시연용 가상 배너 이미지를 만든다 (data/samples/banner.png + 글자 위치 banner.json).

banner.json은 오프라인 모드(Vision LLM 없음)에서 이 샘플 이미지만은 심의할 수 있게 하려고 저장한다.
실행: python scripts/make_sample_banner.py
"""

from __future__ import annotations

import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "samples"
FONT = "C:/Windows/Fonts/malgun.ttf"
FONT_BOLD = "C:/Windows/Fonts/malgunbd.ttf"
W, H = 960, 540


def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    try:
        return ImageFont.truetype(FONT_BOLD if bold else FONT, size)
    except OSError:
        return ImageFont.load_default(size)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGB", (W, H), "#0f3d3e")
    d = ImageDraw.Draw(img)
    # 배경 장식: 큰 원 두 개
    d.ellipse((620, -120, 1120, 380), fill="#145a5c")
    d.ellipse((700, 300, 1000, 600), fill="#1b6f71")

    blocks = []

    def text(xy, s, size, color, bold=False):
        f = font(size, bold)
        d.text(xy, s, font=f, fill=color)
        x0, y0, x1, y1 = d.textbbox(xy, s, font=f)
        blocks.append({"text": s, "box_2d": [round(y0 / H * 1000), round(x0 / W * 1000),
                                             round(y1 / H * 1000), round(x1 / W * 1000)]})

    text((64, 52), "스마트 자유적금 · 지금 가입하면 혜택 두 배", 26, "#bfe8df")
    text((64, 120), "원금 걱정 없이", 72, "#ffffff", bold=True)
    text((64, 220), "최고 연 5%", 112, "#ffd166", bold=True)
    # 가입 버튼
    d.rounded_rectangle((64, 392, 284, 456), radius=32, fill="#ffd166")
    f = font(30, True)
    d.text((174, 424), "가입하기", font=f, fill="#0f3d3e", anchor="mm")
    x0, y0, x1, y1 = d.textbbox((174, 424), "가입하기", font=f, anchor="mm")
    blocks.append({"text": "가입하기", "box_2d": [round(y0 / H * 1000), round(x0 / W * 1000),
                                                round(y1 / H * 1000), round(x1 / W * 1000)]})
    text((64, 492), "* 우대조건 충족 시. 자세한 내용은 상품설명서 참고", 15, "#7fa9a3")
    text((760, 500), "새봄은행", 22, "#bfe8df", bold=True)

    img.save(OUT / "banner.png")
    (OUT / "banner.json").write_text(
        json.dumps({"note": "시연용 가상 배너의 글자와 위치(0~1000 정규화)", "blocks": blocks},
                   ensure_ascii=False, indent=2), encoding="utf-8")
    print("saved", OUT / "banner.png")


if __name__ == "__main__":
    main()
