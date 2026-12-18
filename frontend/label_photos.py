"""사진 평가 세트 정답 만들기 (내 컴퓨터에서만 실행).

  .\\.venv\\Scripts\\streamlit run frontend\\label_photos.py

- 휴대폰 사진을 넣으면 1600px로 줄이고 사진 정보(촬영 위치 등)를 지워 images/에 저장한다.
- 글자는 AI 초안을 받아 사진을 보며 고친다. 위반 여부·범주·문제 표현은 사람이 정한다.
- 정답이 AI 판정 쪽으로 기울지 않도록 이 화면은 AI 판정 결과를 보여 주지 않는다.
"""

from __future__ import annotations

import io
import json
import re
import sys
from pathlib import Path

import pandas as pd
import streamlit as st
from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from review.config import load_settings  # noqa: E402
from review.evaluation import EXCLUDED  # noqa: E402
from review.photo_eval import SOURCES, save_labels  # noqa: E402
from review.rules import CATEGORIES, CATEGORY_DEFS  # noqa: E402
from review.vision import read_blocks  # noqa: E402

st.set_page_config(page_title="사진 평가 정답 만들기", page_icon="📸", layout="wide")
FOLDER = ROOT / "data" / "eval" / "photo"
IMAGES, INBOX = FOLDER / "images", FOLDER / "inbox"
IMAGES.mkdir(parents=True, exist_ok=True)
INBOX.mkdir(exist_ok=True)
LABEL_CATS = [c for c in CATEGORIES if c not in EXCLUDED]
LEVELS = ["기본", "변형", "함정"]
ss = st.session_state


def clean_photo(data: bytes) -> bytes:
    """회전 보정 → 긴 변 1600px → 사진 정보 없이 JPEG로 다시 저장."""
    img = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB")
    img.thumbnail((1600, 1600))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=88)  # exif를 넘기지 않으므로 위치 정보가 남지 않는다
    return buf.getvalue()


def next_id() -> str:
    nums = [int(m.group(1)) for p in IMAGES.iterdir() if (m := re.fullmatch(r"P(\d+)\.jpg", p.name))]
    return f"P{max(nums, default=0) + 1:02d}"


def add_photo(data: bytes) -> str:
    pid = next_id()
    (IMAGES / f"{pid}.jpg").write_bytes(clean_photo(data))
    return pid


def load_labels() -> dict[str, dict]:
    path = FOLDER / "labels.jsonl"
    if not path.exists():
        return {}
    return {c["id"]: c for c in (json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip())}


def problems(text: str, rows: list[dict]) -> list[str]:
    out = []
    if not text.strip():
        out.append("광고 글자를 적어 주세요.")
    for i, r in enumerate(rows, 1):
        if not r.get("범주") or not str(r.get("문제 표현") or "").strip():
            out.append(f"{i}번째 위반: 범주와 문제 표현을 모두 적어 주세요.")
        elif str(r["문제 표현"]).strip() not in text:
            out.append(f"{i}번째 위반: “{r['문제 표현']}”이 위 글자에 그대로 없어요. 글자를 복사해 붙여 넣으세요.")
    return out


st.title("📸 사진 평가 정답 만들기")
st.caption("공개된 광고만 넣어 주세요. 회사 내부 시안, 사람 얼굴·전화번호가 보이는 사진은 넣지 않습니다. "
           "자세한 기준은 data/eval/photo/README.md")

labels = load_labels()
photos = sorted(p.stem for p in IMAGES.glob("P*.jpg"))

# ---------- 사진 넣기 ----------
with st.expander(f"➕ 사진 넣기 (지금 {len(photos)}장)", expanded=not photos):
    ups = st.file_uploader("휴대폰 사진 (여러 장 가능)", type=["jpg", "jpeg", "png", "webp", "heic"],
                           accept_multiple_files=True, key=f"up{ss.get('up_key', 0)}")
    inbox = [p for p in INBOX.iterdir() if p.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp")]
    st.caption(f"또는 사진을 `data/eval/photo/inbox/` 폴더에 복사한 뒤 가져오기를 누르세요. (지금 {len(inbox)}장)")
    c1, c2 = st.columns(2)
    if c1.button("올린 사진 저장", disabled=not ups, type="primary"):
        added = [add_photo(u.getvalue()) for u in ups]
        ss.up_key = ss.get("up_key", 0) + 1
        st.toast(f"{len(added)}장 저장: {', '.join(added)}")
        st.rerun()
    if c2.button("inbox에서 가져오기", disabled=not inbox):
        done = INBOX / "done"
        done.mkdir(exist_ok=True)
        added = []
        for p in sorted(inbox):
            added.append(add_photo(p.read_bytes()))
            p.rename(done / p.name)  # 원본은 지우지 않고 inbox/done/으로 옮긴다
        st.toast(f"{len(added)}장 가져옴: {', '.join(added)}")
        st.rerun()

if not photos:
    st.stop()

# ---------- 진행 현황 ----------
done_ids = [p for p in photos if p in labels]
viol = sum(labels[p]["label"] == "위반" for p in done_ids)
c = st.columns(4)
c[0].metric("정답 단 사진", f"{len(done_ids)} / {len(photos)}")
c[1].metric("위반", viol)
c[2].metric("준수", len(done_ids) - viol)
c[3].metric("문구를 바꿔 만든 사례", sum(bool(labels[p].get("modified")) for p in done_ids))
st.caption("목표: 15~20장, 위반 10장 이상·준수 5장 이상, 출처(전단·앱 화면·홈페이지 등)를 섞어서.")

# ---------- 정답 달기 ----------
pid = st.selectbox("사진", photos, index=next((i for i, p in enumerate(photos) if p not in labels), 0),
                   format_func=lambda p: f"{'✅' if p in labels else '⬜'} {p}"
                   + (f" · {labels[p]['label']} · {labels[p].get('source', '')}" if p in labels else ""))
cur = labels.get(pid, {})
img_bytes = (IMAGES / f"{pid}.jpg").read_bytes()
left, right = st.columns([2, 3])
left.image(img_bytes, width="stretch")

with right:
    tkey = f"text_{pid}"
    if tkey not in ss:
        ss[tkey] = cur.get("text", "")
    if st.button("🤖 글자 초안 읽기 (AI)", help="AI가 읽은 글자를 아래 칸에 채웁니다. 판정은 하지 않습니다."):
        settings = load_settings()
        if not settings.vision_model:
            st.error("글자를 읽는 AI 키(GEMINI_API_KEY)가 없어요. 글자를 직접 적어 주세요.")
        else:
            with st.spinner("글자를 읽는 중…"):
                blocks, _ = read_blocks(img_bytes, "image/jpeg", settings)
            ss[tkey] = "\n".join(str(b["text"]).strip() for b in blocks)
            st.rerun()
    text = st.text_area("광고에 적힌 글자 (사진을 보며 한 글자씩 확인, 한 줄에 한 덩어리)", key=tkey, height=220)
    if text and not cur.get("text"):
        st.caption("⚠️ AI 초안은 틀릴 수 있어요. 사진과 다른 글자, 빠진 각주가 없는지 꼭 확인하세요.")

    s1, s2, s3 = st.columns(3)
    src_opts = [s for s in SOURCES if s != "합성"]
    source = s1.selectbox("출처", src_opts, key=f"src_{pid}",
                          index=src_opts.index(cur["source"]) if cur.get("source") in src_opts else 0)
    level = s2.selectbox("난이도", LEVELS, index=LEVELS.index(cur.get("level", "기본")), key=f"lv_{pid}",
                         help="기본: 전형적인 위반 / 변형: 같은 위반을 다른 말로 / 함정: 위반처럼 보이지만 준수")
    modified = s3.checkbox("문구를 바꿔 만든 사례", value=bool(cur.get("modified")), key=f"mod_{pid}",
                           help="공개 광고의 문구를 일부러 위반으로 바꿔 출력·촬영한 경우")

    st.markdown("**위반** (없으면 비워 두세요 → 준수로 저장)")
    table = pd.DataFrame([{"범주": e["category"], "문제 표현": e["span"]} for e in cur.get("expected", [])],
                         columns=["범주", "문제 표현"], dtype="object")
    edited = st.data_editor(
        table,
        num_rows="dynamic", width="stretch", hide_index=True, key=f"exp_{pid}",
        column_config={"범주": st.column_config.SelectboxColumn(options=LABEL_CATS, required=True, width="medium"),
                       "문제 표현": st.column_config.TextColumn(help="위 글자에 그대로 있는 부분만 짧게 (상품명·은행명 빼고)")})
    with st.expander("범주 설명"):
        st.markdown("\n".join(f"- **{k}**: {v}" for k, v in CATEGORY_DEFS.items() if k in LABEL_CATS))
    note = st.text_input("메모 (선택)", value=cur.get("note", ""), key=f"note_{pid}")

    rows = [{k: (None if pd.isna(v) else v) for k, v in r.items()} for r in edited.to_dict("records")]
    rows = [r for r in rows if r.get("범주") or r.get("문제 표현")]
    errs = problems(text, rows)
    for e in errs:
        st.warning(e)
    b1, b2 = st.columns(2)
    if b1.button("💾 정답 저장", type="primary", disabled=bool(errs)):
        labels[pid] = {"id": pid, "file": f"{pid}.jpg", "source": source, "level": level,
                       "label": "위반" if rows else "준수", "modified": modified,
                       "text": text.strip(), "expected": [{"category": r["범주"], "span": str(r["문제 표현"]).strip()}
                                                          for r in rows], "note": note}
        save_labels(FOLDER, list(labels.values()))
        st.toast(f"{pid} 저장 ({labels[pid]['label']})")
        st.rerun()
    if b2.button("🗑️ 이 사진 빼기", help="사진과 정답을 지웁니다."):
        labels.pop(pid, None)
        save_labels(FOLDER, list(labels.values()))
        (IMAGES / f"{pid}.jpg").unlink()
        st.rerun()
