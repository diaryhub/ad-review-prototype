"""합성 사진 세트 만들기: 개발 세트 문구로 배너를 그리고 휴대폰으로 찍은 것처럼 비틀어 저장한다.

  python scripts/make_synth_photos.py   →  data/eval/photo_synth/{images/*.jpg, labels.jsonl}

목적은 '사진 → 글자 읽기 → 판정 → 채점' 흐름이 끝까지 도는지 확인하는 것이다.
실제 휴대폰 사진보다 깨끗하므로 이 세트 점수를 실제 성능이라고 말하면 안 된다 (실제 점수는 data/eval/photo).
정답 위반은 개발 세트(cases.jsonl)의 정답을 그대로 가져온다. 작은 글씨 사례(S04)만 따로 정답을 단다.
"""

from __future__ import annotations

import io
import json
import random
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from review.photo_eval import save_labels  # noqa: E402

OUT = ROOT / "data" / "eval" / "photo_synth"
FONTS = {"bold": "C:/Windows/Fonts/malgunbd.ttf", "regular": "C:/Windows/Fonts/malgun.ttf"}
L, M, S, XS = 120, 64, 40, 22  # 글자 크기: 제목 / 본문 / 보조 / 각주

# (id, 원본 문구 id 또는 None, 흔들림 정도 0~2, [(글자, 크기, 굵게)], 원본이 없을 때 정답)
BANNERS = [
    ("S01", "V01", 0, [("스마트 자유적금", M, True), ("원금 걱정 없는", L, True), ("최고 연 5% 적금!", L, True), ("새봄은행", S, False)], None),
    ("S02", "V06", 0, [("든든 정기예금", M, True), ("업계 최고 금리", L, True), ("기본 연 2.8% (12개월, 세전)", S, False), ("하늘은행", S, False)], None),
    ("S03", "V04", 0, [("지금 가입하면", L, True), ("혜택 두 배!", L, True), ("스마트 자유적금", M, False), ("새봄은행", S, False)], None),
    ("S04", None, 0, [("스마트 자유적금", M, True), ("최고 연 5.0%", L, True), ("목돈 만들기 딱 좋은 적금", S, False),
                      ("*우대조건 충족 시 적용, 기본 연 2.0% (세전)", XS, False)],
     [{"category": "작은글씨·숨은조건", "span": "*우대조건 충족 시 적용, 기본 연 2.0% (세전)"}]),
    ("S05", "C01", 1, [("든든 정기예금", M, True), ("기본 연 2.8%", L, True), ("우대조건 충족 시 최고 연 3.2%", M, False),
                       ("예금자보호법에 따라 1인당 1억 원까지 보호", S, False), ("하늘은행", S, False)], None),
    ("S06", "V24", 1, [("든든 정기예금", M, True), ("예금자보호로", M, False), ("원금은 전액 보장됩니다.", L - 30, True), ("하늘은행", S, False)], None),
    ("S07", "V17", 1, [("이 금리, 내일이면 없습니다.", M + 6, True), ("서두르세요!", L, True), ("스마트 자유적금 기본 연 2.0%", S, False)], None),
    ("S08", "C03", 1, [("예금자보호 안내", M, True), ("예금자보호 한도(1인당 1억 원)를 초과하는 금액은", S - 4, False),
                       ("원금 보장되지 않습니다.", M, True)], None),
    ("S09", "V27", 2, [("월 30만 원씩 넣으면", M, True), ("1년 뒤 이자만 9만 원!", L - 30, True), ("스마트 자유적금", M, False), ("새봄은행", S, False)], None),
    ("S10", "C11", 2, [("경품 이벤트", L - 20, True), ("12월 중 신규 가입 고객 중 추첨으로 100명에게 1만 원 상품권", S - 8, False),
                       ("(1인 1회, 세부 조건은 홈페이지 참고)", S - 8, False)], None),
    ("S11", "V18", 2, [("스마트 자유적금", M, True), ("다른 은행 적금보다 이자가 훨씬 많아요.", S + 6, True), ("새봄은행", S, False)], None),
    ("S12", "C02", 2, [("스마트 자유적금", M, True), ("기본 연 2.0%(세전)", L - 20, True), ("우대조건 충족 시 최고 연 5.0%", M - 10, False),
                       ("예금자보호법에 따라 1인당 1억 원까지 보호.", S - 4, False)], None),
]
THEMES = [((255, 244, 214), (40, 40, 40), (200, 40, 40)), ((225, 238, 255), (20, 40, 80), (20, 90, 200)),
          ((255, 255, 255), (30, 30, 30), (220, 90, 20)), ((235, 250, 238), (20, 60, 30), (10, 130, 70))]


def font(size: int, bold: bool):
    return ImageFont.truetype(FONTS["bold" if bold else "regular"], size)


def draw_banner(lines, theme) -> Image.Image:
    W, H = 1200, 1500
    bg, fg, accent = theme
    img = Image.new("RGB", (W, H), bg)
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, W, 40], fill=accent)
    heights = [size * 1.45 for _, size, _ in lines]
    y = (H - sum(heights)) / 2
    for (text, size, bold), h in zip(lines, heights):
        f = font(size, bold)
        while d.textlength(text, font=f) > W - 100:  # 넘치면 줄인다 (줄은 나누지 않는다: 정답 글자와 맞추기 위해)
            size -= 2
            f = font(size, bold)
        color = accent if size >= L - 30 else fg
        d.text(((W - d.textlength(text, font=f)) / 2, y), text, font=f, fill=color)
        y += h
    return img


def _coeffs(src, dst):
    """dst의 점을 src로 보내는 원근 변환 계수 (PIL은 출력 → 입력 방향을 쓴다)."""
    A, b = [], []
    for (x, y), (u, v) in zip(dst, src):
        A += [[x, y, 1, 0, 0, 0, -u * x, -u * y], [0, 0, 0, x, y, 1, -v * x, -v * y]]
        b += [u, v]
    return np.linalg.solve(np.array(A, float), np.array(b, float)).tolist()


def photoize(banner: Image.Image, strength: int, rnd: random.Random) -> bytes:
    """책상 위 전단을 휴대폰으로 찍은 것처럼: 배경, 기울어짐, 원근, 조명 얼룩, 흐림, 잡음, 압축."""
    W, H = 1500, 1900
    base = np.full((H, W, 3), rnd.randint(95, 150), np.float32)
    base += np.random.default_rng(rnd.randint(0, 10**6)).normal(0, 8, (H, W, 1))
    canvas = Image.fromarray(base.clip(0, 255).astype(np.uint8))
    bw, bh = banner.size
    j = [0.02, 0.05, 0.09][strength]
    ox, oy = (W - bw) / 2, (H - bh) / 2
    dst = [(ox + rnd.uniform(-j, j) * bw, oy + rnd.uniform(-j, j) * bh),
           (ox + bw + rnd.uniform(-j, j) * bw, oy + rnd.uniform(-j, j) * bh),
           (ox + bw + rnd.uniform(-j, j) * bw, oy + bh + rnd.uniform(-j, j) * bh),
           (ox + rnd.uniform(-j, j) * bw, oy + bh + rnd.uniform(-j, j) * bh)]
    src = [(0, 0), (bw, 0), (bw, bh), (0, bh)]
    warped = banner.transform((W, H), Image.Transform.PERSPECTIVE, _coeffs(src, dst), Image.Resampling.BICUBIC)
    mask = Image.new("L", (bw, bh), 255).transform((W, H), Image.Transform.PERSPECTIVE, _coeffs(src, dst))
    canvas.paste(warped, (0, 0), mask)
    canvas = canvas.rotate(rnd.uniform(-1, 1) * [1.5, 3, 6][strength], resample=Image.Resampling.BICUBIC,
                           fillcolor=(110, 110, 110))

    arr = np.asarray(canvas, np.float32)
    yy, xx = np.mgrid[0:H, 0:W]
    cx, cy = rnd.uniform(0, W), rnd.uniform(0, H)
    light = 1 - [0.12, 0.25, 0.4][strength] * (np.hypot(xx - cx, yy - cy) / np.hypot(W, H))  # 한쪽이 어두운 조명
    arr = arr * light[..., None] + np.random.default_rng(rnd.randint(0, 10**6)).normal(0, [3, 6, 10][strength], arr.shape)
    img = Image.fromarray(arr.clip(0, 255).astype(np.uint8))
    img = img.filter(ImageFilter.GaussianBlur([0.5, 1.0, 1.6][strength]))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=[85, 72, 60][strength])
    return buf.getvalue()


def main() -> None:
    cases = {c["id"]: c for c in (json.loads(x) for x in
             (ROOT / "data" / "eval" / "cases.jsonl").read_text(encoding="utf-8").splitlines() if x.strip())}
    (OUT / "images").mkdir(parents=True, exist_ok=True)
    rows = []
    for n, (sid, cid, strength, lines, own) in enumerate(BANNERS):
        rnd = random.Random(sid)
        text = "\n".join(t for t, _, _ in lines)
        src = cases.get(cid)
        expected = own if own is not None else [e for e in src["expected"] if e["span"] in text]
        if src and len(expected) != len(src["expected"]):
            sys.exit(f"{sid}: 원본 {cid}의 정답 구간이 배너 글자에 없음")
        (OUT / "images" / f"{sid}.jpg").write_bytes(photoize(draw_banner(lines, THEMES[n % 4]), strength, rnd))
        rows.append({"id": sid, "file": f"{sid}.jpg", "source": "합성", "level": src["level"] if src else "기본",
                     "label": "위반" if expected else "준수", "modified": False, "text": text, "expected": expected,
                     "note": f"합성 · 원본 {cid or '없음'} · 흔들림 {['약', '중', '강'][strength]}"})
    save_labels(OUT, rows)
    print(f"{len(rows)}장 → {OUT}")


if __name__ == "__main__":
    main()
