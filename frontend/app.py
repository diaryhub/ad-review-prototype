"""광고·문구 심의 화면 (Streamlit). 실행: streamlit run frontend/app.py"""

from __future__ import annotations

import base64
import hashlib
import html
import json
import sys
from pathlib import Path

import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))  # Streamlit Cloud에서도 review 패키지를 찾게 한다

from capture import camera_uploader  # noqa: E402
from device import is_phone  # noqa: E402
from engine import EngineError, get_engine, secrets_to_env  # noqa: E402
from menu import page, page_menu  # noqa: E402

secrets_to_env()  # review 설정을 읽기 전에 Secrets의 API 키를 환경 변수로

from review import checklist, factcheck  # noqa: E402

SAMPLE_BANNER = ROOT / "data" / "samples" / "banner.png"
SIZE_KO = {"large": "큰 글씨", "medium": "보통", "small": "작은 글씨"}
REPORTS = ROOT / "reports"
ENGINE_NAMES = {"rules": "규칙만", "llm": "LLM만", "hybrid": "LLM + 규칙",
                "photo": "사진 → 판정", "gold": "정답 글자 → 판정"}  # 뒤의 둘은 사진 평가 (evaluate_photos.py)
NL = chr(10)
SAMPLES = {
    "슬라이드 예시": "원금 걱정 없는 최고 연 5% 적금!",
    "시간 압박·혜택": "지금 가입하면 혜택 두 배! 무조건 이득인 업계 최고 금리, 오늘만 드려요.",
    "숫자 불일치": "스마트 자유적금, 월 50만 원까지! 기본 연 2.5%, 우대조건 충족 시 최고 연 5.5%(세전).",
    "대출 광고": "내 통장에 비상금이 90초면 뚝딱! 직장인 신용대출 최저 연 3.9%, 하루 이자 330원이면 돼요.",
    "준수 문구": "하늘은행 든든 정기예금, 기본 연 2.8% (우대조건 충족 시 최고 연 3.2%, 12개월·세전·단리). "
                "예금자보호법에 따라 1인당 1억 원까지 보호. 가입 전 상품설명서와 약관을 확인하세요. "
                "준법감시인 심의필 제2026-0412호(2027.12.31까지)",
}
RISK_STYLE = {"높음": ("#e53e3e", "rgba(229,62,62,.22)"),
              "중간": ("#dd6b20", "rgba(237,137,54,.24)"),
              "낮음": ("#b7950b", "rgba(214,178,0,.24)")}

st.set_page_config(page_title="광고·문구 심의", page_icon="🔍", layout="wide",
                   initial_sidebar_state="collapsed")
st.markdown(
    """
    <style>
      .block-container {padding-top: 2rem; max-width: 1250px;}
      .ad-text {font-size: 1.35rem; line-height: 2.3rem; padding: 14px 18px; border-radius: 10px;
                border: 1px solid rgba(128,128,128,.3);}
      .ad-text mark {color: inherit; padding: 2px 3px; border-radius: 4px;}
      .ad-text sup {font-size: .7rem; font-weight: 700; margin-left: 2px;}
      .badge {display: inline-block; color: white; font-size: .78rem; font-weight: 700;
              padding: 1px 9px; border-radius: 10px; margin-right: 6px;}
      .num {display: inline-block; width: 22px; height: 22px; border-radius: 11px; color: white;
            text-align: center; font-size: .8rem; font-weight: 700; line-height: 22px; margin-right: 6px;}
      .ftype {font-weight: 700;}
      .ground {font-size: .85rem; opacity: .8; margin-top: 4px;}
      .suggest {background: rgba(56,161,105,.15); border-radius: 8px; padding: 8px 12px; margin-top: 8px;
                font-size: .92rem;}
      .src {font-size: .72rem; opacity: .6; float: right;}
      .chips {display: flex; flex-wrap: wrap; gap: 8px; margin: 4px 0 14px;}
      .chip {padding: 5px 12px; border-radius: 16px; font-weight: 700; font-size: .92rem;
             background: rgba(128,128,128,.15);}
      .chip.bad {background: rgba(229,62,62,.2);}
      .chip.ok {background: rgba(56,161,105,.2);}
      .steps {font-size: 1rem; margin: 2px 0 12px;}
      .steps .off {opacity: .4;}
      @media (max-width: 640px) {
        .block-container {padding: 3.2rem .8rem 3rem;}  /* 위쪽 햄버거 버튼 줄만큼 띄운다 */
        .ad-text {font-size: 1.1rem; line-height: 1.9rem;}
      }
    </style>
    """,
    unsafe_allow_html=True,
)
ss = st.session_state
ss.setdefault("text_result", None)
ss.setdefault("image_result", None)
ss.setdefault("ad_text", SAMPLES["슬라이드 예시"])
ss.setdefault("img_read", None)   # ② 글자 확인 단계 데이터
ss.setdefault("img_hash", None)   # 지금 읽은 사진 (같은 사진을 다시 읽지 않게)
ss.setdefault("cam_key", 0)       # 카메라·업로드 위젯 초기화용
ss.setdefault("img_error", None)  # 글자 읽기 실패 문구 (다시 그린 뒤에도 보이게)


# ---------- 공통 표시 ----------
def badge(risk: str) -> str:
    return f'<span class="badge" style="background:{RISK_STYLE.get(risk, RISK_STYLE["중간"])[0]}">{html.escape(risk)}</span>'


def num(n: int, risk: str) -> str:
    return f'<span class="num" style="background:{RISK_STYLE.get(risk, RISK_STYLE["중간"])[0]}">{n}</span>'


def highlighted(text: str, findings: list[dict]) -> str:
    spans = sorted([f for f in findings if f.get("start") is not None], key=lambda f: f["start"])
    out, pos = [], 0
    for f in spans:
        if f["start"] < pos:
            continue
        color, bg = RISK_STYLE.get(f["risk"], RISK_STYLE["중간"])
        out.append(html.escape(text[pos:f["start"]]))
        out.append(f'<mark style="background:{bg}; border-bottom:3px solid {color}">'
                   f'{html.escape(text[f["start"]:f["end"]])}<sup style="color:{color}">{f["no"]}</sup></mark>')
        pos = f["end"]
    out.append(html.escape(text[pos:]))
    return '<div class="ad-text">' + "".join(out).replace("\n", "<br>") + "</div>"


def finding_cards(findings: list[dict]) -> None:
    st.markdown(f"#### 검토 결과 {len(findings)}건")
    if not findings:
        st.success("위반 소지를 찾지 못했어요.")
    for f in findings:
        with st.container(border=True):
            st.markdown(
                f'<span class="src">{html.escape(f["source"])}</span>{num(f["no"], f["risk"])}{badge(f["risk"])}'
                f'<span class="ftype">{html.escape(f["type"])}</span>'
                f'<div class="ground">“{html.escape(f["span"])}” — {html.escape(f["reason"])}</div>',
                unsafe_allow_html=True)
            if f["clauses"]:
                names = " · ".join(dict.fromkeys(c["source"] for c in f["clauses"]))
                with st.expander(f"근거: {names}"):
                    for c in f["clauses"]:
                        st.markdown(f"**[{c['id']}] {c['title']}**  \n{c['text']}")
            if f["suggestion"]:
                st.markdown(f'<div class="suggest">✏️ <b>수정 제안</b><br>{html.escape(f["suggestion"])}</div>',
                            unsafe_allow_html=True)


def revised_box(result: dict) -> None:
    st.markdown("#### 전체 수정안")
    st.code(result["revised_text"] or "(수정할 내용 없음)", language=None, wrap_lines=True)
    st.caption(f"판정: {result['engine']} · {result['summary']}")


CHECK_ICON = {"있음": "✅", "없음": "❌", "일부": "⚠️", "해당 없음": "➖"}


def checks_panel(result: dict) -> None:
    """필수 표시사항 체크리스트 + 상품설명서 숫자 대조표."""
    left, right = st.columns(2, gap="medium")
    cl = result.get("checklist")
    if cl:
        with left.container(border=True):
            st.markdown(f"**필수 표시사항** {cl['passed']}/{cl['total']}")
            for r in cl["rows"]:
                line = f"{CHECK_ICON[r['status']]} {r['label']}"
                if r["status"] in ("없음", "일부"):
                    line += f"  \n<span class='ground'>→ {html.escape(r['fix'])}</span>"
                elif r["detail"]:
                    line += f" <span class='ground'>{html.escape(r['detail'])}</span>"
                st.markdown(line, unsafe_allow_html=True)
            st.caption(cl["note"])
    fc = result.get("factcheck")
    if fc:
        with right.container(border=True):
            if not fc["product"]:
                st.markdown("**상품설명서 대조**")
                st.caption(fc["note"])
            else:
                bad = sum(not r["ok"] for r in fc["rows"])
                st.markdown(f"**상품설명서 대조** · {fc['product']} " + (f"(불일치 {bad}건)" if bad else "(모두 일치)"))
                for r in fc["rows"]:
                    st.markdown(
                        f"{'✅' if r['ok'] else '❌'} {html.escape(r['item'])}<br>"
                        f"<span class='ground'>광고 {html.escape(r['ad'])} · 설명서 {html.escape(r['sheet'])}</span>",
                        unsafe_allow_html=True)
                if fc["rows"]:
                    st.caption(f"근거: {fc['sheet_id']}")
                else:
                    st.caption("광고에 대조할 숫자가 없어요.")


def retrieved_table(result: dict) -> None:
    with st.expander(f"검색된 규정 {len(result['retrieved'])}개 (RAG)"):
        st.dataframe(
            [{"판정에 사용": "✅" if c["used"] else "", "ID": c["id"], "출처": c["source"], "제목": c["title"],
              "유사도": c["score"], "경로": c["via"]} for c in result["retrieved"]],
            hide_index=True, width="stretch")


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


def summary_chips(res: dict) -> None:
    """결과 한 줄 요약 (휴대폰에서 먼저 보이도록 결과 맨 위에)."""
    f = res["findings"]
    high = sum(x["risk"] == "높음" for x in f)
    chips = [(f"위반 소지 {len(f)}건" + (f" (높음 {high})" if high else ""), "bad" if f else "ok")]
    cl = res.get("checklist")
    if cl:
        chips.append((f"필수 표시 {cl['passed']}/{cl['total']}", "ok" if cl["passed"] == cl["total"] else "bad"))
    fc = res.get("factcheck")
    if fc and fc["product"]:
        bad = sum(not r["ok"] for r in fc["rows"])
        chips.append((f"설명서 대조 " + (f"불일치 {bad}" if bad else "일치"), "bad" if bad else "ok"))
    st.markdown('<div class="chips">' + "".join(f'<span class="chip {c}">{html.escape(t)}</span>'
                                                for t, c in chips) + "</div>", unsafe_allow_html=True)


# ---------- 사이드바 ----------
PAGES = {"📝 문구 심의": "text", "🖼️ 이미지 심의": "image", "📚 규정 문서": "regs", "📊 평가 결과": "eval"}
engine = get_engine()
with st.sidebar:
    current = page_menu(PAGES)
    st.divider()
    st.subheader("실행 정보")
    h = run(engine.health)
    if h:
        st.success(f"심의 엔진: {engine.kind}" + NL + NL + f"**모드**: {h['mode']}" + NL + NL
                   + f"**규정 조항**: {h['clauses']}개 (임베딩 {h['embedding']})" + NL + NL
                   + f"**이미지 판독**: {'Vision LLM' if h['vision'] else '샘플 배너만'}")
    st.markdown("**흐름**  \n① 문구·이미지 입력 → ② 규정 검색(RAG) → ③ 위반 판정 → ④ 결과 표시")
    st.caption("규정 문서는 시연용 요약본이고, 상품·배너는 가상입니다. 최종 판단은 준법감시 담당자가 합니다.")

# ---------- 본문 ----------
st.title("광고·문구 심의")
st.caption("광고 문구나 배너 캡처를 넣으면 관련 규정을 찾아 위반 소지가 있는 구간, 근거 조항, 수정안을 보여 줍니다.")

st.subheader(current)

with page("text"):
    row = st.container(horizontal=True)  # 칸을 나누지 않고 줄바꿈해서 버튼 이름이 잘리지 않는다
    for label, sample in SAMPLES.items():
        if row.button(label):
            ss.ad_text, ss.text_result = sample, None
    text = st.text_area("심의 대상 문구", key="ad_text", height=100)
    if st.button("심의하기", type="primary", disabled=not text.strip()):
        with st.spinner("규정을 찾고 판정하는 중…"):
            ss.text_result = run(engine.review_text, text)

    res = ss.text_result
    if res:
        summary_chips(res)
        # 휴대폰에서는 열이 세로로 쌓이므로: 표시 → 지적 카드 → 체크리스트·수정안 순서가 되게 둔다
        left, right = st.columns([5, 4], gap="large")
        with left:
            st.markdown("#### 위반 구간 표시")
            st.markdown(highlighted(res["text"], res["findings"]), unsafe_allow_html=True)
        with right:
            finding_cards(res["findings"])
        checks_panel(res)
        revised_box(res)
        retrieved_table(res)

PHONE = is_phone()  # PC에서는 사진 찍기를 숨기고 파일 올리기를 먼저 보여 준다
STEPS = ["① 촬영·업로드" if PHONE else "① 업로드", "② 글자 확인", "③ 판정"]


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
    st.markdown(("광고물을 휴대폰으로 찍거나 캡처를" if PHONE else "광고 사진이나 캡처를")
                + " 올리면 **글자를 먼저 읽어 보여 주고**, 확인을 받은 뒤 판정합니다.")
    stage = 0 if not ss.img_read else 2 if ss.image_result else 1
    st.markdown('<div class="steps">' + " → ".join(
        f'<b>{n}</b>' if i == stage else f'<span class="off">{n}</span>' for i, n in enumerate(STEPS))
        + "</div>", unsafe_allow_html=True)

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
            up = st.file_uploader("광고 이미지", type=["png", "jpg", "jpeg", "webp"], key=f"up{ss.cam_key}")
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
            st.image(base64.b64decode(rd["boxed_png"]), width="stretch")
            st.caption(f"글자 판독: {rd['ocr']} · 파란 번호는 표의 블록 번호와 같습니다.")
        with right:
            st.markdown("#### 읽은 글자 확인")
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
            if c1.button("③ 판정하기", type="primary", width="stretch", disabled=not kept_text):
                with st.spinner("규정을 찾고 판정하는 중… (10~20초)"):
                    ss.image_result = run(engine.judge_image, rd, blocks)
                st.rerun()
            if c2.button("다시 찍기" if PHONE else "다시 올리기", width="stretch"):
                reset_image()
                st.rerun()
        if kept_text:
            st.markdown("##### 판정 전 미리 보기 (AI 없이 바로 계산)")
            checks_panel({"checklist": checklist.check(kept_text), "factcheck": factcheck.check(kept_text).to_dict()})

    res = ss.image_result
    if res:
        # ③ 판정 결과
        summary_chips(res)
        left, right = st.columns([5, 4], gap="large")
        with left:
            st.image(base64.b64decode(res["annotated_png"]), width="stretch")
            st.caption(f"글자 판독: {res['ocr']} · 번호는 검토 결과 번호와 같습니다.")
            b1, b2 = st.columns(2)
            if b1.button("글자 다시 고치기", width="stretch"):
                ss.image_result = None
                st.rerun()
            if b2.button("새로 찍기" if PHONE else "새로 올리기", width="stretch"):
                reset_image()
                st.rerun()
        with right:
            finding_cards(res["findings"])
        checks_panel(res)
        revised_box(res)
        retrieved_table(res)

with page("regs"):
    regs = run(engine.regulations) or []
    st.caption("판정 근거로 검색되는 문서입니다. 시연용 요약본이므로 원문으로 교체해야 합니다.")
    for source in dict.fromkeys(r["source"] for r in regs):
        with st.expander(f"{source} ({sum(r['source'] == source for r in regs)})"):
            for r in regs:
                if r["source"] == source:
                    st.markdown(f"**[{r['id']}] {r['title']}**  \n{r['text']}")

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
        stem = st.radio("평가 세트", stems, horizontal=True, format_func=lambda s: SET_LABELS.get(s, s))
        rep = json.loads((REPORTS / f"latest-{stem}.json").read_text(encoding="utf-8"))
        prev = previous_report(stem, rep["prompt_version"])
        engines = list(rep["engines"])
        st.caption(f"{rep['run_at']} · 판정 모델 {rep['model']} · 프롬프트 {rep['prompt_version']} · "
                   f"평가 세트 {rep['n_cases']}건 (위반 {rep['n_violation']}, 준수 {rep['n_compliant']}) · "
                   f"LLM 실패 {rep['llm_errors']}건. 평가 세트는 초안이라 수치는 참고용입니다."
                   + (f" 화살표는 이전 프롬프트({prev['prompt_version']}) 대비 변화입니다." if prev else ""))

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

        metrics = [("위반 문구 탐지율", "case_recall"), ("준수 문구 오탐률 ↓", "case_false_positive_rate"),
                   ("지적 정밀도", "finding_precision"), ("지적 재현율", "finding_recall")]
        cols = st.columns(len(engines))
        for col, e in zip(cols, engines):
            s_ = rep["engines"][e]["summary"]
            ps = prev["engines"].get(e, {}).get("summary") if prev else None
            with col.container(border=True):
                st.markdown(f"**{ENGINE_NAMES[e]}**")
                for label, key in metrics:
                    delta, diff = None, 0
                    if ps and ps.get(key) is not None and s_[key] is not None:
                        diff = p(s_[key]) - p(ps[key])
                        delta = f"{diff:+d}%p"
                    color = "off" if diff == 0 else "inverse" if key == "case_false_positive_rate" else "normal"
                    st.metric(label, f"{p(s_[key])}%", delta=delta, delta_color=color)
                f1_diff = round(s_["finding_f1"] - ps["finding_f1"], 2) if ps else 0
                st.metric("지적 F1", f"{s_['finding_f1']:.2f}", delta=f"{f1_diff:+.2f}" if ps else None,
                          delta_color="off" if f1_diff == 0 else "normal")

        st.markdown("#### 범주별 재현율 (%)")
        cats = [c for c in rep["engines"][engines[0]]["summary"]["by_category"]
                if rep["engines"][engines[0]]["summary"]["by_category"][c]["expected"]]
        st.bar_chart({ENGINE_NAMES[e]: {c: p(rep["engines"][e]["summary"]["by_category"].get(c, {}).get("recall")) or 0
                                        for c in cats} for e in engines}, stack=False, horizontal=True, height=320)

        st.markdown("#### 난이도별 문구 정확도 (%)")
        levels = rep["engines"][engines[0]]["summary"]["by_level"]
        st.dataframe([{"난이도": lv, "건수": v["cases"],
                       **{ENGINE_NAMES[e]: p(rep["engines"][e]["summary"]["by_level"][lv]["case_accuracy"]) for e in engines}}
                      for lv, v in levels.items()], hide_index=True, width="stretch")

        st.markdown("#### 오류 목록")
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
