"""광고·문구 심의 화면 (Streamlit). 실행: streamlit run frontend/app.py"""

from __future__ import annotations

import base64
import hashlib
import json
import sys
from pathlib import Path

import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))  # Streamlit Cloud에서도 review 패키지를 찾게 한다

import ui  # noqa: E402
from capture import camera_uploader  # noqa: E402
from device import is_phone  # noqa: E402
from engine import EngineError, get_engine, secrets_to_env  # noqa: E402
from menu import page, page_menu  # noqa: E402

secrets_to_env()  # review 설정을 읽기 전에 Secrets의 API 키를 환경 변수로

from review import checklist, factcheck  # noqa: E402

SAMPLE_BANNER = ROOT / "data" / "samples" / "banner.png"
SIZE_KO = {"large": "큰 글씨", "medium": "보통", "small": "작은 글씨"}
REPORTS = ROOT / "reports"
ENGINE_NAMES = {"rules": "규칙만", "llm": "AI만", "hybrid": "AI + 규칙",
                "photo": "사진 → 판정", "gold": "정답 글자 → 판정"}  # 뒤의 둘은 사진 평가 (evaluate_photos.py)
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
PAGES = {"📝 문구 심의": "text", "🖼️ 이미지 심의": "image", "📚 규정 문서": "regs", "📊 평가 결과": "eval"}
engine = get_engine()
PHONE = is_phone()  # PC에서는 사진 찍기를 숨기고 파일 올리기를 먼저 보여 준다
ABOUT = {
    "text": "광고 문구를 붙여넣으면 문제 되는 표현과 근거 조항, 고친 문구를 보여 줍니다.",
    "image": ("광고물을 찍거나 캡처를" if PHONE else "광고 사진이나 캡처를") + " 올리면 글자를 먼저 읽어 보여 주고, 확인을 받은 뒤 판정합니다.",
    "regs": "판정할 때 근거로 찾는 문서입니다. 시연용 요약본이라 실제로 쓰려면 원문으로 바꿔야 합니다.",
    "eval": "정답을 아는 시험 문구로 잰 점수입니다. 시험 문구는 직접 만든 초안이라 참고로만 봐 주세요.",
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

# ---------- 본문 ----------
ui.hide_pages([k for name, k in PAGES.items() if name != current])
ui.header(current.split(" ", 1)[1], ABOUT[PAGES[current]])

with page("text"):
    text = st.text_area("심의할 광고 문구", key="ad_text", height=120)
    row = st.container(horizontal=True, vertical_alignment="center", gap="small", key="samples")  # 자리가 모자라면 줄을 바꾼다
    row.caption("예시로 해 보기", width="content")
    for label, sample in SAMPLES.items():
        row.button(label, type="tertiary", on_click=lambda v=sample: ss.update(ad_text=v, text_result=None))
    if st.button("심의하기", type="primary", disabled=not text.strip()):
        with st.spinner("규정을 찾고 판정하는 중…"):
            ss.text_result = run(engine.review_text, text)

    res = ss.text_result
    if not res:
        ui.empty_text()
    else:
        if res["text"].strip() != text.strip():
            st.info("문구가 바뀌었어요. 아래는 바꾸기 전 문구의 결과이니 심의하기를 다시 눌러 주세요.")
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
                    ss.image_result = run(engine.judge_image, rd, blocks)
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
    regs = run(engine.regulations) or []
    word = st.text_input("규정에서 찾기", placeholder="예: 최고금리, 예금자보호", key="reg_word").strip()
    shown = [r for r in regs if word in r["title"] + r["text"] + r["source"] + r["id"]]
    ui.heading("규정 조항", f"{len(shown)}개" + (f" (전체 {len(regs)}개)" if word else ""))
    if not shown:
        st.info(f"‘{word}’이(가) 들어간 조항이 없어요. 더 짧은 낱말로 찾아 보세요.")
    for source in dict.fromkeys(r["source"] for r in shown):
        group = [r for r in shown if r["source"] == source]
        with st.expander(f"{source} ({len(group)})", expanded=bool(word)):
            ui.show("".join(f'<div class="row"><div><b>{ui.esc(r["title"])}</b> <span class="u-dim">{ui.esc(r["id"])}</span>'
                            f'<br>{ui.esc(r["text"])}</div></div>' for r in group))

SET_LABELS = {"cases": "개발 세트",
              "factcheck": "숫자 대조 세트",
              "loan": "대출 세트 (개발)",
              "loan_holdout": "대출 검증 세트 (봉인)",
              "holdout": "검증 세트 1 (사용함)",
              "holdout2": "검증 세트 2 (봉인)",
              "photo": "사진 세트 (직접 촬영)",
              "photo_synth": "합성 사진 (흐름 확인용)"}
SEALED = {"holdout2", "loan_holdout"}  # 틀린 목록을 보지 않는 세트: 점수만 보여 준다 (data/eval/README.md)


def previous_report(stem: str, current_version: str) -> dict | None:
    """같은 세트에서 프롬프트 버전이 다른 가장 최근 보고서 (개선 전후 비교용)."""
    for f in sorted(REPORTS.glob(f"eval-{stem}-*.json"), reverse=True):
        r = json.loads(f.read_text(encoding="utf-8"))
        if r.get("prompt_version") != current_version and "llm" in r["engines"]:
            return r
    return None


with page("eval"):
    latest = sorted(REPORTS.glob("latest-*.json")) if REPORTS.exists() else []
    if not latest:
        st.info("아직 평가 결과가 없어요. `python scripts/evaluate.py`를 실행하면 여기에 표시됩니다.")
    else:
        stems = [f.stem.removeprefix("latest-") for f in latest]
        stem = st.selectbox("시험 문구 묶음", stems, width=420, format_func=lambda s: SET_LABELS.get(s, s))
        rep = json.loads((REPORTS / f"latest-{stem}.json").read_text(encoding="utf-8"))
        prev = previous_report(stem, rep["prompt_version"])
        engines = list(rep["engines"])
        st.caption(f"시험 문구 {rep['n_cases']}건 (위반 {rep['n_violation']}, 준수 {rep['n_compliant']}) · {rep['run_at']} 채점 · "
                   f"{rep['model']} · 지시문 {rep['prompt_version']} · AI 호출 실패 {rep['llm_errors']}건"
                   + (f" · 이전 지시문({prev['prompt_version']})과 달라진 점수는 괄호로 표시" if prev else ""))

        def p(x):
            return None if x is None else round(x * 100)

        if rep.get("kind") == "photo":
            o = rep["ocr"]
            st.markdown("**사진 평가**: 같은 광고를 ① 사진으로 넣었을 때와 ② 정답 글자를 그대로 넣었을 때를 나란히 채점합니다. "
                        "차이가 *글자 읽기 때문에 잃는 점수*이고, 작은 글씨 지적은 글자 크기를 알아야 해서 ①에서만 나올 수 있습니다.")
            if stem == "photo_synth":
                st.warning("합성 사진은 문구를 그려 휴대폰 사진처럼 비튼 것이라 실제 사진보다 깨끗합니다. "
                           "흐름 확인용이며, 실제 성능은 ‘사진 세트 (직접 촬영)’ 점수로 말해 주세요.")
            oc = st.columns(3)
            oc[0].metric("글자 정확도 (평균)", f"{p(o['mean'])}%")
            oc[1].metric("가장 낮은 사진", f"{p(min(c['acc'] for c in o['cases']))}%")
            oc[2].metric("글자 읽기 실패", f"{o['failed']}건")
            with st.expander("사진별 글자 정확도"):
                st.dataframe([{"사진": c["id"], "출처": c["source"], "글자 정확도(%)": p(c["acc"]), "실패": c["error"] or ""}
                              for c in o["cases"]], hide_index=True, width="stretch")

        metrics = [("위반 문구를 찾은 비율", "높을수록 좋음", "case_recall"),
                   ("문제없는 문구를 잘못 지적", "낮을수록 좋음", "case_false_positive_rate"),
                   ("지적이 맞은 비율", "지적한 것 중 정답 (정밀도)", "finding_precision"),
                   ("정답 지적을 찾은 비율", "정답 중 찾아낸 것 (재현율)", "finding_recall"),
                   ("종합 점수 (F1)", "위 두 가지를 합친 점수, 1.00이 만점", "finding_f1")]
        rows = []
        for label, desc, key in metrics:
            cells = []
            for e in engines:
                v = rep["engines"][e]["summary"][key]
                old = ((prev["engines"].get(e, {}).get("summary") or {}).get(key)) if prev else None
                if v is None:
                    cells.append(("–", 0, ""))
                elif key == "finding_f1":
                    d = round(v - old, 2) if old is not None else 0
                    cells.append((f"{v:.2f}", v * 100, f"({d:+.2f})" if d else ""))
                else:
                    d = p(v) - p(old) if old is not None else 0
                    cells.append((f"{p(v)}%", p(v), f"({d:+d}%p)" if d else ""))
            rows.append((label, desc, cells))
        ui.compare_table([ENGINE_NAMES[e] for e in engines], rows, engines.index("photo") if "photo" in engines else len(engines) - 1)

        ui.heading("위반 종류별로 찾은 비율", "%")
        cats = [c for c in rep["engines"][engines[0]]["summary"]["by_category"]
                if rep["engines"][engines[0]]["summary"]["by_category"][c]["expected"]]
        st.bar_chart({ENGINE_NAMES[e]: {c: p(rep["engines"][e]["summary"]["by_category"].get(c, {}).get("recall")) or 0
                                        for c in cats} for e in engines}, stack=False, horizontal=True, height=320,
                     color=[{"rules": "#9AA3B2", "llm": "#E39AA2", "gold": "#9AA3B2"}.get(e, "#C53A48") for e in engines])

        ui.heading("난이도별로 맞게 판정한 비율", "%")
        levels = rep["engines"][engines[0]]["summary"]["by_level"]
        st.dataframe([{"난이도": lv, "건수": v["cases"],
                       **{ENGINE_NAMES[e]: p(rep["engines"][e]["summary"]["by_level"][lv]["case_accuracy"]) for e in engines}}
                      for lv, v in levels.items()], hide_index=True, width="stretch")

        ui.heading("틀린 목록")
        if stem in SEALED:
            st.info("봉인된 검증 세트라 틀린 목록을 보여 주지 않습니다. 이 목록을 보고 고치면 검증 세트 역할을 잃어요. "
                    "수정은 개발 세트의 오류만 보고 하세요.")
        for e in ([] if stem in SEALED else engines):
            sc = rep["engines"][e]["scores"]
            missed = [f"{s['id']} · {m['category']} · “{m['span']}”" for s in sc for m in s["missed"]]
            fa = [f"{s['id']} · {f['category']} · “{f['span']}”" for s in sc for f in s["false_alarms"]]
            with st.expander(f"{ENGINE_NAMES[e]} — 놓친 지적 {len(missed)}건 · 잘못된 지적 {len(fa)}건"):
                c1, c2 = st.columns(2)
                c1.markdown("**놓친 지적**")
                c1.markdown(NL.join(f"- {x}" for x in missed) or "없음")
                c2.markdown("**잘못된 지적**")
                c2.markdown(NL.join(f"- {x}" for x in fa) or "없음")
