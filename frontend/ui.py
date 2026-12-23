"""화면 모양: 공통 스타일과 결과 카드·점검표·비교표를 그리는 함수. 심의 내용은 바꾸지 않고 보여 주기만 한다.

색은 currentColor와 섞어 만들어서 밝은 화면과 어두운 화면에서 모두 읽힌다.
사용자가 넣은 문구나 AI 답은 반드시 esc()를 거쳐 HTML에 넣는다.
"""

from __future__ import annotations

import html

import streamlit as st

RISK_CLASS = {"높음": "hi", "중간": "mid", "낮음": "lo"}

CSS = """
<style>
  .stApp {--red: #c53a48; --amber: #c96a12; --gold: #a98600; --green: #2f7d5b;
          --line: rgba(128,128,128,.28); --soft: rgba(128,128,128,.08);}
  .hi {--c: var(--red);} .mid {--c: var(--amber);} .lo {--c: var(--gold);}
  .good {--c: var(--green);} .bad {--c: var(--red);} .warn {--c: var(--amber);} .na {--c: #8a92a0;}

  .block-container {padding-top: 4.2rem; padding-bottom: 5rem; max-width: 1180px;}
  [data-testid="stHeader"]::before {content: "광고·문구 심의"; position: absolute; left: 76px; top: 0; line-height: 60px;
                                    font-weight: 700; font-size: .98rem; pointer-events: none;}
  [data-testid="InputInstructions"] {display: none;}  /* 영어 안내(Press Ctrl+Enter…) */
  [data-testid="stBaseButton-primary"] {min-height: 46px; padding: 0 26px; font-weight: 700;}
  [data-testid="stTextArea"] textarea {font-size: 1.05rem; line-height: 1.65;}
  .u h1, .u h2, .u h3, .u p, .u ul, .u table {margin: 0; padding: 0;}
  .u {line-height: 1.55; word-break: keep-all; overflow-wrap: anywhere;}
  .u .u-h {font-size: 1.15rem; font-weight: 700; margin: 0;}
  .u > .u-h {margin-top: 14px;}
  .u-h small {font-size: .92rem; font-weight: 500; opacity: .7; margin-left: 6px;}
  .u-dim {opacity: .72; font-size: .92rem;}

  .st-key-samples [data-testid="stBaseButton-tertiary"] {border: 1px solid var(--line); border-radius: 99px; padding: 5px 14px; min-height: 36px;}
  .st-key-samples [data-testid="stBaseButton-tertiary"]:hover {background: var(--soft);}
  .st-key-page_image [data-testid="stHorizontalBlock"] [data-testid="stBaseButton-secondary"] {min-height: 46px;}

  /* 화면 제목 */
  .u-head h1 {font-size: 2rem; font-weight: 800; letter-spacing: -.02em; line-height: 1.25;}
  .u-head p {margin-top: 6px; opacity: .75; font-size: 1rem;}

  /* 단계 표시 */
  .steps {display: flex; align-items: center; gap: 10px; font-size: .96rem;}
  .steps span {display: flex; align-items: center; gap: 8px; white-space: nowrap; opacity: .55;}
  .steps b {display: grid; place-items: center; width: 28px; height: 28px; border-radius: 50%; font-size: .86rem;
            border: 1.5px solid currentColor;}
  .steps i {flex: 0 1 56px; height: 1.5px; background: var(--line);}
  .steps .now {opacity: 1; font-weight: 700;}
  .steps .now b {background: var(--red); border-color: var(--red); color: #fff;}
  .steps .past {opacity: .9;}
  .steps .past b {background: var(--soft);}

  /* 한눈에 보기 */
  .tiles {display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); border: 1px solid var(--line); border-radius: 14px;}
  .tiles {margin: 10px 0 4px;}
  .tiles > div {padding: 16px 20px;}
  .tiles > div + div {border-left: 1px solid var(--line);}
  .tiles strong {display: block; font-size: 1.7rem; line-height: 1.3; font-weight: 800;
                 color: color-mix(in srgb, var(--c) 78%, currentColor);}

  /* 문구 표시 */
  .ad-text {font-size: 1.3rem; line-height: 2.25rem; padding: 18px 22px; border-radius: 14px; background: var(--soft);}
  .ad-text mark {color: inherit; background: color-mix(in srgb, var(--c) 22%, transparent); padding: 3px 4px; border-radius: 5px;
                 box-decoration-break: clone; -webkit-box-decoration-break: clone;}
  .num {display: inline-grid; place-items: center; width: 22px; height: 22px; border-radius: 50%; background: var(--c); color: #fff;
        font-size: .78rem; font-weight: 700; line-height: 1; flex: none;}
  .ad-text .num {width: 19px; height: 19px; font-size: .7rem; margin-left: 4px; vertical-align: 3px;}
  .legend {display: flex; gap: 16px; margin-top: 10px; font-size: .88rem; opacity: .8;}
  .legend span::before {content: ""; display: inline-block; width: 12px; height: 12px; border-radius: 3px; margin-right: 6px;
                        vertical-align: -1px; background: color-mix(in srgb, var(--c) 60%, transparent);}

  /* 지적 카드 */
  .fx {border: 1px solid var(--line); border-radius: 14px; padding: 18px 20px; margin-top: 12px;}
  .fx-top {display: flex; align-items: center; gap: 8px;}
  .fx-top b {font-size: 1.02rem; flex: 1;}
  .tag {font-size: .8rem; font-weight: 700; padding: 2px 10px; border-radius: 99px; white-space: nowrap;
        background: color-mix(in srgb, var(--c) 16%, transparent); color: color-mix(in srgb, var(--c) 72%, currentColor);}
  .fx-q {font-size: 1.12rem; font-weight: 700; margin: 12px 0 4px !important;}
  .fx-fix {margin-top: 14px; padding: 12px 14px; border-radius: 10px; background: color-mix(in srgb, var(--green) 13%, transparent);}
  .fx-fix small {display: block; font-size: .84rem; font-weight: 700; color: color-mix(in srgb, var(--green) 72%, currentColor);}
  .u details {margin-top: 12px; font-size: .92rem;}
  .u summary {cursor: pointer; padding: 6px 0; opacity: .85;}
  .u summary:hover {opacity: 1; text-decoration: underline;}
  .u details p {padding: 8px 0; border-top: 1px solid var(--line);}
  .fx-by {font-size: .82rem; opacity: .65; white-space: nowrap;}

  /* 점검표 */
  .panel {border: 1px solid var(--line); border-radius: 14px; padding: 18px 20px;}
  .row {display: flex; gap: 12px; padding: 11px 0; border-top: 1px solid var(--line);}
  .panel .u-h + .row {margin-top: 12px;}
  .u > .row:first-child {border-top: 0; padding-top: 0;}
  .row > div {flex: 1; min-width: 0;}
  .mark {display: grid; place-items: center; width: 22px; height: 22px; border-radius: 50%; flex: none; margin-top: 1px; font-size: .8rem;
         font-weight: 800; background: color-mix(in srgb, var(--c) 18%, transparent); color: color-mix(in srgb, var(--c) 75%, currentColor);}
  .panel > .u-dim {margin-top: 12px !important;}

  /* 표 */
  .cmp {width: 100%; border-collapse: collapse; font-size: .98rem;}
  .cmp th, .cmp td {text-align: left; padding: 11px 10px 11px 0; border: 0; border-top: 1px solid var(--line); vertical-align: top;}
  .cmp thead th {border-top: 0; font-weight: 600; opacity: .72; font-size: .9rem;}
  .cmp tbody th {font-weight: 600;}
  .cmp tbody th small {display: block; font-weight: 400; opacity: .7; font-size: .86rem;}
  .cmp .v {white-space: nowrap; font-size: 1.3rem; font-weight: 700; line-height: 1.3;}
  .cmp .best .v {color: color-mix(in srgb, var(--red) 82%, currentColor);}
  .cmp .diff {font-size: .84rem; opacity: .75; margin-left: 6px; font-weight: 500;}
  .cmp .bar {height: 5px; border-radius: 3px; background: var(--soft); margin-top: 5px; max-width: 170px;}
  .cmp .bar i {display: block; height: 100%; border-radius: 3px; background: #8a92a0;}
  .cmp .best .bar i {background: var(--red);}
  .cmp .off {color: color-mix(in srgb, var(--red) 80%, currentColor); font-weight: 700;}

  .empty {border: 1.5px dashed var(--line); border-radius: 14px; padding: 26px 24px;}
  .empty ul {list-style: none; display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 18px; margin-top: 14px;}
  .empty li {margin: 0;} .empty li b {display: block;}

  /* 고친 문구: 코드 글꼴 대신 본문 글꼴, 복사 버튼은 그대로 */
  [class*="st-key-revised_"] :is(pre, code, code *) {font-family: inherit !important; font-size: 1.08rem; line-height: 1.8; word-break: keep-all !important;}
  [class*="st-key-revised_"] pre {border-radius: 14px; padding: 18px 20px;}

  /* 사진은 화면 높이를 넘지 않게 */
  [class*="st-key-photo_"] img {max-height: 72vh; object-fit: contain; border-radius: 12px;}

  /* 파일 올리기 칸의 영어 글자를 한국어로 */
  .st-key-file_up [data-testid="stFileUploaderDropzone"] {padding: 26px 22px; border: 1.5px dashed var(--line);}
  .st-key-file_up [data-testid="stFileUploaderDropzone"] > span button, .st-key-file_up [data-testid="stFileUploaderDropzone"] > button {font-size: 0; min-height: 46px; padding: 0 22px;}
  .st-key-file_up [data-testid="stFileUploaderDropzone"] > span button > *, .st-key-file_up [data-testid="stFileUploaderDropzone"] > button > * {display: none;}
  .st-key-file_up [data-testid="stFileUploaderDropzone"] > span button::after, .st-key-file_up [data-testid="stFileUploaderDropzone"] > button::after {content: "파일 고르기"; font-size: 1rem; font-weight: 700;}
  .st-key-file_up [data-testid="stFileUploaderDropzoneInstructions"] > * {display: none;}
  .st-key-file_up [data-testid="stFileUploaderDropzoneInstructions"]::after {content: "PNG, JPG, WEBP · 25MB까지"; font-size: .92rem; opacity: .75;}

  .side-brand {font-size: 1.15rem; font-weight: 800; line-height: 1.35;}
  .side-brand small {display: block; font-size: .88rem; font-weight: 400; opacity: .7; margin-top: 2px;}

  @media (hover: hover) and (min-width: 768px) {
    .st-key-file_up [data-testid="stFileUploaderDropzoneInstructions"]::after {content: "여기로 끌어다 놓아도 됩니다 (PNG, JPG, WEBP · 25MB까지)";}
  }
  @media (max-width: 767.98px) {
    .block-container {padding: 3.6rem 1rem 4rem;}
    [data-testid="stHeader"]::before {content: none;}  /* 온라인 앱의 Share 버튼 자리와 겹치지 않게 */
    .u-head h1 {font-size: 1.65rem;}
    .u-head p {font-size: .95rem;}
    .steps {gap: 7px; font-size: .88rem;} .steps span {gap: 5px;} .steps b {width: 24px; height: 24px; font-size: .78rem;}
    .steps i {flex-basis: 16px;}
    .tiles {grid-template-columns: 1fr 1fr;}
    .tiles > div {padding: 12px 16px;}
    .tiles > div:first-child {grid-column: 1 / -1; border-bottom: 1px solid var(--line);}
    .tiles > div:nth-child(2) {border-left: 0;}
    .tiles strong {font-size: 1.4rem;}
    .ad-text {font-size: 1.12rem; line-height: 2rem; padding: 14px 16px;}
    .fx, .panel {padding: 15px 16px;}
    .empty ul {grid-template-columns: 1fr; gap: 10px;}
    .cmp {font-size: .9rem;} .cmp .v {font-size: 1.08rem;} .cmp tbody th small {display: none;} .cmp .diff {display: block; margin: 0;}
    [class*="st-key-photo_"] img {max-height: 50vh;}
  }
</style>
"""


def esc(x) -> str:
    return html.escape(str(x))


def plain(text: str) -> str:
    """화면에 그대로 나오던 개발 용어를 쉬운 말로."""
    return text.replace("Vision LLM", "AI").replace("LLM", "AI")


def show(body: str) -> None:
    st.html(f'<div class="u">{body}</div>')


def style() -> None:
    st.html(CSS)


def hide_pages(keys: list[str]) -> None:
    """숨긴 화면을 감싼 빈 칸까지 없애서 위쪽 간격이 벌어지지 않게 한다."""
    st.html("<style>" + ", ".join(f":has(> .st-key-page_{k})" for k in keys) + " {display: none !important;}</style>")


def heading(text: str, small: str = "") -> None:
    show(f'<h2 class="u-h">{esc(text)}{f"<small>{esc(small)}</small>" if small else ""}</h2>')


def header(title: str, desc: str) -> None:
    show(f'<div class="u-head"><h1>{esc(title)}</h1><p>{esc(desc)}</p></div>')


def steps(names: list[str], now: int) -> None:
    out = []
    for i, name in enumerate(names):
        cls, sign = ("past", "✓") if i < now else ("now", i + 1) if i == now else ("", i + 1)
        out.append(f'<span class="{cls}"{" aria-current=step" if i == now else ""}><b>{sign}</b>{esc(name)}</span>')
    show(f'<div class="steps">{"<i></i>".join(out)}</div>')


def empty_text() -> None:
    show('<div class="empty"><h2 class="u-h">심의하기를 누르면 여기에 결과가 나옵니다</h2><ul>'
         '<li><b>문제 되는 표현</b><span class="u-dim">위험도에 따라 색으로 표시합니다</span></li>'
         '<li><b>근거와 수정 제안</b><span class="u-dim">어느 조항에 걸리는지, 어떻게 고칠지 알려 줍니다</span></li>'
         '<li><b>빠진 표시와 숫자</b><span class="u-dim">필수 표시와 상품설명서 숫자를 확인합니다</span></li></ul></div>')


# ---------- 심의 결과 ----------
def tiles(res: dict) -> None:
    """결과를 한눈에: 위반 소지 · 필수 표시 · 상품설명서 숫자."""
    found, cl, fc = res["findings"], res.get("checklist"), res.get("factcheck")
    risks = " · ".join(f"{r} {n}" for r in RISK_CLASS if (n := sum(f["risk"] == r for f in found)))
    cells = [("위반 소지", f"{len(found)}건" if found else "없음", risks or "문제 되는 표현을 찾지 못했어요", "bad" if found else "good")]
    if cl:
        left = cl["total"] - cl["passed"]
        cells.append(("필수 표시", f"{cl['passed']}/{cl['total']}", f"{left}개를 확인해 주세요" if left else "모두 있어요",
                      "warn" if left else "good"))
    if fc:
        wrong = sum(not r["ok"] for r in fc["rows"])
        value, note, cls = (("비교 안 함", "광고에 상품명이 없어요", "na") if not fc["product"]
                            else ("비교 안 함", "광고에 비교할 숫자가 없어요", "na") if not fc["rows"]
                            else (f"{wrong}곳 다름", fc["product"], "bad") if wrong else ("모두 일치", fc["product"], "good"))
        cells.append(("상품설명서 숫자", value, note, cls))
    show('<div class="tiles">' + "".join(
        f'<div class="{c}"><span class="u-dim">{esc(a)}</span><strong>{esc(b)}</strong><span class="u-dim">{esc(d)}</span></div>'
        for a, b, d, c in cells) + "</div>")


def highlighted(text: str, findings: list[dict]) -> None:
    spans = sorted([f for f in findings if f.get("start") is not None], key=lambda f: f["start"])
    out, pos = [], 0
    for f in spans:
        if f["start"] < pos:
            continue
        out.append(esc(text[pos:f["start"]]))
        span = text[f["start"]:f["end"]]  # 줄이 바뀔 때 번호만 다음 줄로 떨어지지 않게 마지막 글자와 묶는다
        out.append(f'<mark class="{RISK_CLASS.get(f["risk"], "mid")}">{esc(span[:-1])}<span style="white-space:nowrap">{esc(span[-1:])}'
                   f'<span class="num">{esc(f["no"])}</span></span></mark>')
        pos = f["end"]
    out.append(esc(text[pos:]))
    used = [r for r in RISK_CLASS if any(f["risk"] == r for f in spans)]
    legend = '<div class="legend">' + "".join(f'<span class="{RISK_CLASS[r]}">위험도 {r}</span>' for r in used) + "</div>" if used else ""
    show('<div class="ad-text">' + "".join(out).replace("\n", "<br>") + "</div>" + legend)


def finding_cards(findings: list[dict]) -> None:
    if not findings:
        show('<h2 class="u-h">검토 결과</h2><div class="fx good">위반 소지를 찾지 못했어요. 아래 필수 표시도 함께 확인해 주세요.</div>')
        return
    cards = []
    for f in findings:
        by = {"LLM": "AI가 찾음", "규칙": "규칙이 찾음"}.get(f["source"], f["source"])
        fix = "이 표현은 삭제하세요" if f["suggestion"].strip() == "삭제" else f["suggestion"]
        clauses = "".join(f'<p><b>{esc(c["title"])}</b> <span class="u-dim">{esc(c["source"])} · {esc(c["id"])}</span><br>{esc(c["text"])}</p>'
                          for c in f["clauses"])
        cards.append(
            f'<article class="fx {RISK_CLASS.get(f["risk"], "mid")}"><div class="fx-top"><span class="num">{esc(f["no"])}</span>'
            f'<b>{esc(f["type"])}</b><span class="tag">위험도 {esc(f["risk"])}</span></div>'
            f'<p class="fx-q">“{esc(f["span"])}”</p><p>{esc(f["reason"])}</p>'
            + (f'<div class="fx-fix"><small>수정 제안</small>{esc(fix)}</div>' if fix else "")
            + (f'<details><summary>근거 조항 {len(f["clauses"])}개 보기 <span class="fx-by">({esc(by)})</span></summary>{clauses}</details>'
               if clauses else f'<p class="fx-by">{esc(by)}</p>') + "</article>")
    show(f'<h2 class="u-h">검토 결과<small>{len(findings)}건</small></h2>' + "".join(cards))


MARKS = {"있음": ("good", "✓"), "없음": ("bad", "✕"), "일부": ("warn", "!"), "해당 없음": ("na", "–")}


def checks_panel(result: dict) -> None:
    """필수 표시 점검표 + 상품설명서 숫자 비교표."""
    left, right = st.columns(2, gap="large")
    cl, fc = result.get("checklist"), result.get("factcheck")
    if cl:
        rows = []
        for r in cl["rows"]:
            cls, sign = MARKS[r["status"]]
            note = r["fix"] if r["status"] in ("없음", "일부") else r["detail"]
            rows.append(f'<div class="row"><span class="mark {cls}" title="{esc(r["status"])}">{sign}</span><div><b>{esc(r["label"])}</b>'
                        + (f'<br><span class="u-dim">{esc(note)}</span>' if note else "") + "</div></div>")
        with left:
            show(f'<section class="panel"><h2 class="u-h">필수 표시<small>{cl["passed"]}/{cl["total"]}</small></h2>'
                 + "".join(rows) + f'<p class="u-dim">{esc(cl["note"])}</p></section>')
    if fc:
        if fc["product"] and fc["rows"]:
            body = ('<table class="cmp"><thead><tr><th>항목</th><th>광고</th><th>상품설명서</th></tr></thead><tbody>'
                    + "".join(f'<tr><th>{esc(r["item"])}</th><td class="{"" if r["ok"] else "off"}">{esc(r["ad"])}'
                              f'{"" if r["ok"] else " (다름)"}</td><td>{esc(r["sheet"])}</td></tr>' for r in fc["rows"]) + "</tbody></table>"
                    + f'<p class="u-dim">근거: {esc(fc["sheet_id"])}</p>')
        else:
            body = f'<p class="u-dim">{esc(fc["note"] or "광고에 비교할 숫자가 없어요.")}</p>'
        with right:
            show(f'<section class="panel"><h2 class="u-h">상품설명서 숫자 비교<small>{esc(fc["product"] or "")}</small></h2>{body}</section>')


def revised_box(result: dict, key: str) -> None:
    heading("전체 수정안", "오른쪽 위 버튼으로 복사할 수 있어요")
    with st.container(key=f"revised_{key}"):
        st.code(result["revised_text"] or "(수정할 내용 없음)", language=None, wrap_lines=True)
    st.caption(plain(result["summary"]))


def retrieved_table(result: dict) -> None:
    with st.expander(f"판정에 참고한 규정 {len(result['retrieved'])}개"):
        st.dataframe(
            [{"판정에 사용": "✓" if c["used"] else "", "제목": c["title"], "출처": c["source"], "조항 번호": c["id"],
              "비슷한 정도": c["score"], "찾은 방법": plain(c["via"])} for c in result["retrieved"]],
            hide_index=True, width="stretch")
        st.caption(f"판정 방식: {plain(result['engine'])}")


# ---------- 평가 결과 ----------
def compare_table(names: list[str], rows: list[tuple[str, str, list[tuple[str, float, str]]]], best: int) -> None:
    """방법별 점수 비교. rows = [(지표, 설명, [(값, 막대 0~100, 변화), ...])]. best번째(실제로 쓰는 방식)를 강조한다."""
    cls = lambda i: ' class="best"' if i == best else ""  # noqa: E731
    show('<section class="panel"><table class="cmp"><thead><tr><th>지표</th>' + "".join(f"<th>{esc(n)}</th>" for n in names)
         + "</tr></thead><tbody>" + "".join(
             f'<tr><th>{esc(label)}<small>{esc(desc)}</small></th>' + "".join(
                 f'<td{cls(i)}><span class="v">{esc(v)}</span>' + (f'<span class="diff">{esc(d)}</span>' if d else "")
                 + f'<div class="bar"><i style="width:{max(0, min(100, bar)):.0f}%"></i></div></td>'
                 for i, (v, bar, d) in enumerate(cells)) + "</tr>" for label, desc, cells in rows) + "</tbody></table></section>")
