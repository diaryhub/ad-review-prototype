"""광고·문구 심의 화면 (Streamlit). 실행: streamlit run frontend/app.py"""

from __future__ import annotations

import base64
import hashlib
import sys
from pathlib import Path

import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))  # Streamlit Cloud에서도 review 패키지를 찾게 한다


def refresh_modules() -> None:
    """코드가 바뀌었으면 이미 읽어 둔 우리 모듈과 캐시(심의 엔진)를 버려 새로 읽게 한다.

    Streamlit Cloud는 새 코드를 받은 뒤에도 app.py만 다시 읽고 나머지 모듈은 예전 것을 계속 쓸 때가 있다.
    그러면 새 app.py가 예전 엔진을 불러 오류가 난다(실제로 발생). app.py는 늘 새로 읽히므로 여기서 확인한다.
    """
    files = [*ROOT.glob("frontend/*.py"), *ROOT.glob("review/*.py"), ROOT / "data" / "regulations.json"]
    now = tuple(sorted((f.name, f.stat().st_mtime_ns, f.stat().st_size) for f in files))
    if getattr(sys, "_adreview_code", None) == now:
        return
    ours = {f.stem for f in files if f.parent.name == "frontend"} - {"app"}
    stale = [n for n in list(sys.modules) if n in ours or n == "review" or n.startswith("review.")]
    for name in stale:
        sys.modules.pop(name, None)
    if stale:
        st.cache_resource.clear()
        st.cache_data.clear()
    sys._adreview_code = now


refresh_modules()

import my_regs  # noqa: E402
import ui  # noqa: E402
from capture import camera_uploader  # noqa: E402
from device import is_phone  # noqa: E402
from engine import EngineError, get_engine, secrets_to_env  # noqa: E402
from menu import page, page_menu  # noqa: E402

secrets_to_env()  # review 설정을 읽기 전에 Secrets의 API 키를 환경 변수로

from review import checklist, factcheck  # noqa: E402

SAMPLE_BANNER = ROOT / "data" / "samples" / "banner.png"
SIZE_KO = {"large": "큰 글씨", "medium": "보통", "small": "작은 글씨"}
NL = chr(10)
SAMPLES = {
    "적금 광고": "원금 걱정 없는 최고 연 5% 적금!",
    "시간 압박·혜택": "지금 가입하면 혜택 두 배! 무조건 이득인 업계 최고 금리, 오늘만 드려요.",
    "숫자 불일치": "스마트 자유적금, 월 50만 원까지! 기본 연 2.5%, 우대조건 충족 시 최고 연 5.5%(세전).",
    "대출 광고": "내 통장에 비상금이 90초면 뚝딱! 직장인 신용대출 최저 연 3.9%, 하루 이자 330원이면 돼요.",
    "준수 문구": "하늘은행 든든 정기예금, 기본 연 2.8% (우대조건 충족 시 최고 연 3.2%, 12개월·세전·단리). "
                "예금자보호법에 따라 1인당 1억 원까지 보호. 가입 전 상품설명서와 약관을 확인하세요. "
                "준법감시인 심의필 제2026-0412호(2027.12.31까지)",
}

st.set_page_config(page_title="광고·문구 심의", page_icon="🔍", layout="wide",
                   initial_sidebar_state="collapsed")
ui.style()
ss = st.session_state
ss.setdefault("text_result", None)
ss.setdefault("image_result", None)
ss.setdefault("ad_text", SAMPLES["적금 광고"])
ss.setdefault("img_read", None)   # ② 글자 확인 단계 데이터
ss.setdefault("img_hash", None)   # 지금 읽은 사진 (같은 사진을 다시 읽지 않게)
ss.setdefault("cam_key", 0)       # 카메라·업로드 위젯 초기화용
ss.setdefault("img_error", None)  # 글자 읽기 실패 문구 (다시 그린 뒤에도 보이게)


def attempt(fn, *args):
    """엔진 호출 → (결과, 오류 문구). 어떤 오류도 화면 전체를 깨뜨리지 않게 문구로 바꾼다.

    EngineError를 클래스로만 잡으면, 코드가 바뀌어 모듈을 다시 읽은 뒤 캐시에 남은 엔진이
    옛 EngineError를 던질 때 놓친다(Streamlit Cloud에서 실제로 발생). 그래서 이름으로도 확인한다.
    """
    try:
        return fn(*args), None
    except Exception as e:
        if isinstance(e, EngineError) or type(e).__name__ == "EngineError":
            return None, str(e)
        return None, f"처리 중 오류가 났어요: {type(e).__name__}: {e}"


def run(fn, *args):
    """엔진 호출. 실패하면 화면에 오류를 보여 주고 None."""
    result, err = attempt(fn, *args)
    if err:
        st.error(err)
    return result


# ---------- 사이드바 ----------
PAGES = {"📝 문구 심의": "text", "🖼️ 이미지 심의": "image", "📚 규정 문서": "regs"}
engine = get_engine()
PHONE = is_phone()  # PC에서는 사진 찍기를 숨기고 파일 올리기를 먼저 보여 준다
ABOUT = {
    "text": "광고 문구를 붙여넣으면 문제 되는 표현과 근거 조항, 고친 문구를 보여 줍니다.",
    "image": ("광고물을 찍거나 캡처를" if PHONE else "광고 사진이나 캡처를") + " 올리면 글자를 먼저 읽어 보여 주고, 확인을 받은 뒤 판정합니다.",
    "regs": "판정할 때 근거로 쓰는 규정입니다. 필요한 규정을 직접 넣을 수도 있습니다.",
}
with st.sidebar:
    ui.show('<div class="side-brand">광고·문구 심의<small>금소법 1차 검토 도우미</small></div>')
    current = page_menu(PAGES)
    st.divider()
    h = run(engine.health)
    st.caption("상품과 배너는 가상 예시입니다. 최종 판단은 준법감시 담당자가 합니다.")
    if h:
        with st.expander("시스템 정보"):
            st.caption(f"심의 엔진: {engine.kind}" + NL + NL + f"모드: {h['mode']}" + NL + NL
                       + f"규정 조항: {h['clauses']}개 ({h['embedding']})" + NL + NL
                       + f"이미지 판독: {'AI' if h['vision'] else '샘플 배너만'}")

# 직접 넣은 규정: 심의할 때마다 함께 보낸다. 없으면 인자를 아예 넘기지 않는다
mine = my_regs.sync()
extra = [mine] if mine else []


def custom_note(res: dict, used: list[dict] | None) -> None:
    """직접 넣은 규정이 이 결과에 어떻게 쓰였는지 알린다."""
    if (used or []) != mine:
        st.info("이 결과가 나온 뒤에 직접 넣은 규정이 바뀌었어요. 새 규정으로 보려면 다시 심의해 주세요.")
    elif mine and not res.get("custom", {}).get("used"):
        st.warning("AI 판정을 하지 못해, 직접 넣은 규정은 이 결과에 쓰이지 않았어요.")


# ---------- 본문 ----------
ui.hide_pages([k for name, k in PAGES.items() if name != current])
ui.header(current.split(" ", 1)[1], ABOUT[PAGES[current]])

with page("text"):
    text = st.text_area("심의할 광고 문구", key="ad_text", height="content")
    row = st.container(horizontal=True, vertical_alignment="center", gap="small", key="samples")  # 자리가 모자라면 줄을 바꾼다
    row.caption("예시로 해 보기", width="content")
    for label, sample in SAMPLES.items():
        row.button(label, type="tertiary", on_click=lambda v=sample: ss.update(ad_text=v, text_result=None))
    if st.button("심의하기", type="primary", disabled=not text.strip()):
        with st.spinner("규정을 찾고 판정하는 중…"):
            ss.text_result = run(engine.review_text, text, *extra)
            ss.text_regs = mine
    if mine:
        st.caption(f"직접 넣은 규정 {len(mine)}개도 함께 봅니다.")

    res = ss.text_result
    if not res:
        ui.empty_text()
    else:
        if res["text"].strip() != text.strip():
            st.info("문구가 바뀌었어요. 아래는 바꾸기 전 문구의 결과이니 심의하기를 다시 눌러 주세요.")
        custom_note(res, ss.get("text_regs"))
        ui.tiles(res)
        # 휴대폰에서는 열이 세로로 쌓인다: 표시 → 전체 수정안 → 지적 카드 → 점검표
        left, right = st.columns([1, 1], gap="large")
        with left:
            ui.heading("문제 되는 표현" if res["findings"] else "심의한 문구")
            ui.highlighted(res["text"], res["findings"])
            ui.revised_box(res, "text")
        with right:
            ui.finding_cards(res["findings"])
        ui.checks_panel(res)
        ui.retrieved_table(res)

STEPS = ["촬영·업로드" if PHONE else "업로드", "글자 확인", "판정"]


def start_read(data: bytes, name: str, mime: str) -> None:
    """새 사진이 들어오면 바로 글자를 읽는다 (판정은 담당자 확인 뒤에)."""
    ss.image_result, ss.img_error = None, None
    with st.spinner("사진에서 글자를 읽는 중… (5~15초)"):
        ss.img_read, ss.img_error = attempt(engine.read_image, data, name, mime)
    # 다 읽은 뒤에만 '읽은 사진'으로 기록한다. 읽는 도중 화면이 다시 그려져 끊기면
    # 다음 번에 같은 사진을 다시 읽는다 (예전에는 기록만 남고 멈춰 있었다).
    if ss.img_error:
        ss.img_hash = None
        ss.cam_key += 1  # 업로더를 비워 다시 찍을 수 있게
    else:
        ss.img_hash = hashlib.sha1(data).hexdigest()


def reset_image() -> None:
    ss.img_read = ss.img_hash = ss.image_result = None
    ss.cam_key += 1


with page("image"):
    stage = 0 if not ss.img_read else 2 if ss.image_result else 1
    ui.steps(STEPS, stage)

    # ① 촬영·업로드
    if not ss.img_read:
        if h and not h.get("vision"):
            st.warning("지금은 사진 글자를 읽는 AI가 꺼져 있어 🧪 샘플 배너만 시험할 수 있어요. "
                       "Streamlit Cloud라면 앱 설정 → Secrets에 `GEMINI_API_KEY = \"키\"`를 넣어 주세요.")
        if ss.img_error:
            with st.container(key="img_err"):  # 촬영 버튼 스크립트가 이 표시를 보고 다시 올리기를 멈춘다
                st.error(ss.img_error)
        sources = ["📷 사진 찍기"] * PHONE + ["🖼️ 파일", "🧪 샘플 배너"]
        # 고른 버튼을 다시 눌러 선택이 풀리면 맨 앞의 방법을 쓴다
        source = st.segmented_control("입력 방법", sources, default=sources[0], key="img_source",
                                      label_visibility="collapsed") or sources[0]
        if source == "🖼️ 파일":
            with st.container(key="file_up"):
                up = st.file_uploader("광고 이미지", type=["png", "jpg", "jpeg", "webp"], key=f"up{ss.cam_key}",
                                      label_visibility="collapsed")
            if up and hashlib.sha1(up.getvalue()).hexdigest() != ss.img_hash:
                start_read(up.getvalue(), up.name, up.type or "image/png")
                st.rerun()
        elif source == "🧪 샘플 배너":
            if st.button("샘플 배너로 시험", type="primary"):
                start_read(SAMPLE_BANNER.read_bytes(), "banner.png", "image/png")
                st.rerun()
        else:
            # 휴대폰 기본 카메라 앱을 연다 (웹페이지가 카메라를 직접 켜지 않으므로 HTTPS가 아니어도 된다)
            photo = camera_uploader(f"capture{ss.cam_key}", ["png", "jpg", "jpeg", "webp"])
            st.caption("버튼을 누르면 휴대폰 카메라 앱이 열립니다. 광고 부분이 화면에 꽉 차게, 반사 없이 정면에서 찍어 주세요. "
                       "카카오톡 안에서 열면 카메라가 안 열릴 수 있으니 크롬·삼성 인터넷으로 열어 주세요.")
            if photo and hashlib.sha1(photo.getvalue()).hexdigest() != ss.img_hash:
                start_read(photo.getvalue(), photo.name, photo.type or "image/jpeg")
                st.rerun()

    rd = ss.img_read
    if rd and not ss.image_result:
        # ② 글자 확인
        left, right = st.columns([5, 4], gap="large")
        with left:
            with st.container(key="photo_read"):
                st.image(base64.b64decode(rd["boxed_png"]), width="stretch")
            st.caption("사진 속 파란 번호는 표의 번호와 같습니다.")
        with right:
            ui.heading("읽은 글자 확인")
            st.caption("잘못 읽은 글자는 고치고, 광고와 관계없는 글자(배경 간판 등)는 '포함'을 끄세요.")
            table = pd.DataFrame([{"포함": b.get("include", True), "번호": i + 1, "글자": b["text"],
                                   "크기": SIZE_KO.get(b.get("size"), "")} for i, b in enumerate(rd["blocks"])])
            edited = st.data_editor(
                table, hide_index=True, width="stretch", num_rows="fixed", key=f"blocks_{ss.img_hash}",
                disabled=["번호", "크기"],
                column_config={"포함": st.column_config.CheckboxColumn(width="small"),
                               "번호": st.column_config.NumberColumn(width="small"),
                               "글자": st.column_config.TextColumn(width="large")})
            blocks = [{**b, "text": str(row["글자"]), "include": bool(row["포함"])}
                      for b, row in zip(rd["blocks"], edited.to_dict("records"))]
            kept_text = NL.join(b["text"] for b in blocks if b["include"] and b["text"].strip())
            c1, c2 = st.columns(2)
            if c1.button("판정하기", type="primary", width="stretch", disabled=not kept_text):
                with st.spinner("규정을 찾고 판정하는 중… (10~20초)"):
                    ss.image_result = run(engine.judge_image, rd, blocks, *extra)
                    ss.image_regs = mine
                st.rerun()
            if c2.button("다시 찍기" if PHONE else "다시 올리기", width="stretch"):
                reset_image()
                st.rerun()
        if kept_text:
            ui.heading("판정 전 미리 보기", "AI 없이 바로 확인한 내용입니다")
            ui.checks_panel({"checklist": checklist.check(kept_text), "factcheck": factcheck.check(kept_text).to_dict()})

    res = ss.image_result
    if res:
        # ③ 판정 결과
        custom_note(res, ss.get("image_regs"))
        ui.tiles(res)
        left, right = st.columns([1, 1], gap="large")
        with left:
            with st.container(key="photo_done"):
                st.image(base64.b64decode(res["annotated_png"]), width="stretch")
            st.caption("사진 속 번호는 검토 결과의 번호와 같습니다.")
            b1, b2 = st.columns(2)
            if b1.button("글자 다시 고치기", width="stretch"):
                ss.image_result = None
                st.rerun()
            if b2.button("새로 찍기" if PHONE else "새로 올리기", width="stretch"):
                reset_image()
                st.rerun()
        with right:
            ui.finding_cards(res["findings"])
        ui.revised_box(res, "image")
        ui.checks_panel(res)
        ui.retrieved_table(res)

with page("regs"):
    my_regs.section(can_judge=not h or not h["mode"].startswith("offline"))
    regs = run(engine.regulations) or []
    word = st.text_input("기본 규정에서 찾기", placeholder="예: 최고금리, 예금자보호", key="reg_word").strip()
    shown = [r for r in regs if word in r["title"] + r["text"] + r["source"] + r["id"]]
    ui.heading("기본 규정", f"{len(shown)}개" + (f" (전체 {len(regs)}개)" if word else ""))
    st.caption("시연용 요약본입니다. 실제로 쓰려면 원문으로 바꿔야 합니다.")
    if not shown:
        st.info(f"‘{word}’이(가) 들어간 조항이 없어요. 더 짧은 낱말로 찾아 보세요.")
    for source in dict.fromkeys(r["source"] for r in shown):
        group = [r for r in shown if r["source"] == source]
        with st.expander(f"{source} ({len(group)})", expanded=bool(word)):
            ui.show("".join(f'<div class="row"><div><b>{ui.esc(r["title"])}</b> <span class="u-dim">{ui.esc(r["id"])}</span>'
                            f'<br>{ui.esc(r["text"])}</div></div>' for r in group))
