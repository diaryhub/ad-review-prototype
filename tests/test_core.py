import base64
import pathlib

import pytest

from review import rules
from review.config import Settings
from review.judge import Reviewer, locate
from review.vision import assign_sizes, review_image

OFFLINE = Settings("offline", None, None, None, None, None)


@pytest.fixture(scope="module")
def reviewer():
    return Reviewer(OFFLINE)


def test_slide_example_finds_two_violations_with_grounds():
    found = rules.detect("원금 걱정 없는 최고 연 5% 적금!")
    assert [(f.span, f.risk) for f in found] == [("원금 걱정 없는", "높음"), ("최고 연 5%", "중간")]
    assert "광고가이드-표현-01" in found[0].clause_ids
    assert found[1].suggestion == "우대조건 충족 시 최고 연 5% (기본 연 2%)"  # 상품설명서의 기본금리


def test_compliant_text_has_no_findings(reviewer):
    text = ("든든 정기예금, 기본 연 2.8% (우대조건 충족 시 최고 연 3.2%). "
            "예금자보호법에 따라 1인당 1억 원까지 보호.")
    assert reviewer.review(text)["findings"] == []


def test_revised_text_applies_replacements(reviewer):
    res = reviewer.review("원금 걱정 없는 최고 연 5% 적금!")
    assert res["revised_text"].startswith("우대조건 충족 시 최고 연 5% (기본 연 2%) 적금!")
    assert "원금 걱정" not in res["revised_text"]


def test_retrieval_includes_clauses_named_by_rules(reviewer):
    res = reviewer.review("원금 걱정 없는 최고 연 5% 적금!")
    ids = {c["id"] for c in res["retrieved"]}
    assert {"광고가이드-표현-01", "광고가이드-금리-01", "설명서-스마트자유적금"} <= ids


def test_locate_ignores_whitespace():
    assert locate("최고  연 5%", "최고 연 5%") == (0, 8)
    assert locate("abc", "없는 말") is None


def test_layout_rule_flags_small_condition_text():
    blocks = assign_sizes([
        {"text": "최고 연 5%", "box_2d": [450, 60, 650, 660]},
        {"text": "* 우대조건 충족 시", "box_2d": [920, 60, 945, 420]},
    ])
    assert [b["size"] for b in blocks] == ["large", "small"]
    hits = rules.detect_layout(blocks)
    assert len(hits) == 1 and hits[0].block == 1


def test_sample_banner_offline(reviewer):
    img = (pathlib.Path(__file__).parent.parent / "data" / "samples" / "banner.png").read_bytes()
    res = review_image(reviewer, img, "image/png")
    types = {f["type"] for f in res["findings"]}
    assert "금리 조건이 작은 글씨로만 표시됨" in types
    assert all(f["block"] is not None for f in res["findings"])
    assert res["annotated_png"]


# ---------- 부정문 오탐 수정 ----------
@pytest.mark.parametrize("text", [
    "예금자보호 한도(1인당 1억 원)를 초과하는 금액은 원금 보장되지 않습니다.",
    "이 상품은 이자 보장이 되지 않는 실적배당형 상품입니다.",
    "우대금리는 무조건 지급되지 않으며, 조건 충족 여부에 따라 달라집니다.",
    "최고 연 5.0%는 우대조건을 모두 충족할 때 적용되며, 기본금리는 연 2.0%입니다.",
    "경품 이벤트: 추첨으로 100명에게 상품권 (1인 1회)",
])
def test_rules_do_not_flag_correct_disclosures(text):
    assert rules.detect(text) == []


def test_rules_assign_categories():
    cats = {f.span: f.category for f in rules.detect("지금 가입하면 혜택 두 배! 무조건 이득인 업계 최고 금리")}
    assert cats == {"지금 가입하면": "압박·유도", "혜택 두 배": "혜택조건미표기",
                    "무조건 이득인": "수익보장·단정", "업계 최고": "최상급·비교"}


# ---------- 평가 채점 ----------
def test_eval_set_is_valid():
    from review.evaluation import load_cases
    cases = load_cases(pathlib.Path(__file__).parent.parent / "data" / "eval" / "cases.jsonl")
    assert len(cases) >= 40 and {c["label"] for c in cases} == {"위반", "준수"}


def test_scoring_requires_category_and_overlap():
    from review.evaluation import score_case, summarize
    from review.rules import Finding
    case = {"id": "X", "label": "위반", "level": "기본", "text": "원금 걱정 없는 최고 연 5% 적금!",
            "expected": [{"category": "원금보장오인", "span": "원금 걱정 없는", "start": 0, "end": 8},
                         {"category": "금리조건미표기", "span": "최고 연 5%", "start": 9, "end": 16}]}
    right = Finding("원금 걱정 없는", "t", "높음", "", [], "", category="원금보장오인", start=0, end=8)
    wrong_cat = Finding("최고 연 5%", "t", "중간", "", [], "", category="압박·유도", start=9, end=16)
    s = score_case(case, [right, wrong_cat])
    assert (s["pred_correct"], s["exp_found"], s["exp_found_loose"]) == (1, 1, 2)
    m = summarize([s])
    assert m["finding_precision"] == 0.5 and m["finding_recall"] == 0.5 and m["case_recall"] == 1.0


# ---------- LLM + 규칙 병합 ----------
def _f(span, cat, text, source="LLM"):
    from review.rules import Finding
    i = text.find(span)
    return Finding(span, "t", "중간", "", [], "", category=cat, source=source, start=i, end=i + len(span))


def test_merge_keeps_rule_finding_when_category_differs():
    from review.judge import merge
    text = "손해 볼 일 없는 정기예금"
    llm = [_f("손해 볼 일 없는", "원금보장오인", text)]
    rule = [_f("손해 볼 일 없는", "수익보장·단정", text, "규칙")]
    assert {f.category for f in merge(llm, rule, [], text)} == {"원금보장오인", "수익보장·단정"}
    same = [_f("손해 볼 일 없는", "원금보장오인", text, "규칙")]
    assert len(merge(llm, same, [], text)) == 1


def test_veto_drops_rate_finding_when_base_and_condition_stated():
    from review.judge import merge
    text = "스마트 자유적금 기본 연 2.0%, 우대조건 충족 시 최고 연 5.0%"
    assert merge([_f("우대조건 충족 시", "금리조건미표기", text)], [], [], text) == []
    text2 = "최고 연 5% 적금"
    assert len(merge([_f("최고 연 5%", "금리조건미표기", text2)], [], [], text2)) == 1


def test_negation_within_clause_and_concrete_limits():
    assert rules.detect("우대금리는 무조건 적용되는 금리가 아닙니다.") == []
    assert rules.detect("선착순 1만 명에게 쿠폰 1매 제공 (2026.12.1~12.31)") == []
    assert [f.span for f in rules.detect("선착순 마감 임박! 최고 연 3.2% 정기예금")][:2] == ["선착순", "마감 임박"]


# ---------- 상품설명서 숫자 대조 ----------
@pytest.mark.parametrize("text, span, fix", [
    ("든든 정기예금 기본 연 3.0%, 우대조건 충족 시 최고 연 3.2%", "기본 연 3.0%", "기본 연 2.8%"),
    ("스마트 자유적금, 월 50만 원까지. 기본 연 2.0%, 우대조건 충족 시 최고 연 5.0%", "월 50만 원", "월 최대 30만 원"),
    ("든든 정기예금, 예금자보호법에 따라 1인당 5천만 원까지 보호", "5천만 원까지 보호", "1억 원까지 보호"),
    ("하늘은행 스마트 자유적금 기본 연 2.0%", "하늘은행", "새봄은행"),
    ("스마트 자유적금 기본 연 2.5%", "기본 연 2.5%", "기본 연 2.0%"),
    ("든든 정기예금 50만 원부터 가입", "50만 원부터", "100만 원부터"),
])
def test_factcheck_flags_numbers_that_differ_from_sheet(text, span, fix):
    from review.factcheck import check
    fc = check(text)
    assert [(f.span, f.category, f.suggestion) for f in fc.findings] == [(span, "설명서불일치", fix)]


@pytest.mark.parametrize("text", [
    "스마트 자유적금 기본 연 2.0%(세전), 우대조건 충족 시 최고 연 5.0%. 월 최대 30만 원, 12개월.",
    "든든 정기예금 비대면 가입 시 연 0.2%p 우대! 기본 연 2.8%, 우대조건 충족 시 최고 연 3.2%.",
    "스마트 자유적금 월 30만 원씩 12개월이면 이자 최대 약 9.7만 원(세전).",
    "스마트 자유적금 우대금리 최대 연 3.0%p, 기본 연 2.0%.",
    "원금 걱정 없는 최고 연 5.5% 적금!",  # 상품명이 없으면 대조하지 않는다
])
def test_factcheck_passes_matching_numbers(text):
    from review.factcheck import check
    assert check(text).findings == []


def test_factcheck_fix_and_rate_rule_fix_combine_in_revised_text(reviewer):
    out = reviewer.review("스마트 자유적금, 최고 연 5.5% 적금")
    assert "우대조건 충족 시 최고 연 5.0% (기본 연 2%)" in out["revised_text"]
    assert "5.5" not in out["revised_text"]
    assert {f["category"] for f in out["findings"]} == {"설명서불일치", "금리조건미표기"}


# ---------- 필수 표시사항 체크리스트 ----------
def test_checklist():
    from review.checklist import check
    full = check("새봄은행 스마트 자유적금 기본 연 2.0%(세전, 단리). 가입 전 상품설명서와 약관을 읽어 보시기 바랍니다. "
                 "예금자보호법에 따라 1인당 1억 원까지 보호. 준법감시인 심의필 제2026-1호")
    assert (full["passed"], full["total"]) == (5, 5)
    bare = check("하늘은행 든든 정기예금, 지금 가입하세요.")
    status = {r["key"]: r["status"] for r in bare["rows"]}
    assert status == {"seller": "있음", "read_docs": "없음", "protection": "없음",
                      "approval": "없음", "rate_basis": "해당 없음"}
    assert check("최고 연 5%(세전)")["rows"][-1]["status"] == "일부"


# ---------- 촬영 → 글자 확인 → 판정 ----------
def test_read_then_judge_with_edits(reviewer):
    from review.vision import SAMPLE_PNG, judge_blocks, read_image
    rd = read_image(OFFLINE, SAMPLE_PNG.read_bytes(), "image/png")
    assert rd["mime"] == "image/png" and rd["blocks"] and rd["boxed_png"]
    image = base64.b64decode(rd["image_b64"])
    full = judge_blocks(reviewer, image, rd["blocks"], rd["ocr"])
    # 담당자가 '원금 걱정 없이' 블록을 뺐다면 그 지적은 사라진다
    blocks = [{**b, "include": "원금" not in b["text"]} for b in rd["blocks"]]
    fewer = judge_blocks(reviewer, image, blocks, rd["ocr"])
    assert any(f["category"] == "원금보장오인" for f in full["findings"])
    assert not any(f["category"] == "원금보장오인" for f in fewer["findings"])
    # 글자를 고치면 고친 글자로 판정한다
    fixed = [{**b, "text": b["text"].replace("최고 연 5%", "최고 연 5.5%")} for b in rd["blocks"]]
    out = judge_blocks(reviewer, image, fixed, rd["ocr"])
    assert any(f["category"] == "설명서불일치" for f in out["findings"])


def test_phone_photo_is_rotated_and_shrunk():
    import io
    from PIL import Image
    from review.vision import MAX_SIDE, prepare_image
    img = Image.new("RGB", (4000, 3000), "white")
    exif = img.getexif()
    exif[0x0112] = 6  # 휴대폰 세로 촬영: 90도 돌려 보여야 함
    buf = io.BytesIO()
    img.save(buf, format="JPEG", exif=exif)
    data, mime = prepare_image(buf.getvalue(), "image/jpeg")
    out = Image.open(io.BytesIO(data))
    assert mime == "image/jpeg" and max(out.size) == MAX_SIDE and out.size[1] > out.size[0]
    small = Image.new("RGB", (900, 500))
    buf2 = io.BytesIO()
    small.save(buf2, format="PNG")
    assert prepare_image(buf2.getvalue(), "image/png") == (buf2.getvalue(), "image/png")


def test_empty_llm_span_does_not_hide_layout_finding():
    from review.judge import merge
    from review.rules import Finding
    text = "최고 연 5%\n* 우대조건 충족 시"
    llm = [Finding("", "필수 표시 누락", "중간", "", [], "", category="필수표시누락", source="LLM")]
    layout = [Finding("* 우대조건 충족 시", "작은 글씨", "중간", "", [], "", category="작은글씨·숨은조건",
                      start=8, end=18)]
    assert [f.category for f in merge(llm, [], layout, text)] == ["필수표시누락", "작은글씨·숨은조건"]


# ---------- 사진 평가 ----------
def test_photo_eval_matches_phrase_despite_spacing_and_misread():
    from review.photo_eval import char_accuracy, locate_fuzzy, relocate
    gold = "스마트 자유적금\n원금 걱정 없는 최고 연 5% 적금!"
    for read in ("원금 걱정 없는", "원금걱정없는", "원금 걱정 업는"):
        s, e = locate_fuzzy(gold, read)
        assert gold[s:e] == "원금 걱정 없는"
    assert locate_fuzzy(gold, "전혀 다른 문장입니다") is None
    assert char_accuracy(gold, gold.replace(" ", "")) == 1.0  # 띄어쓰기는 무시
    assert 0.9 < char_accuracy(gold, gold.replace("없", "업")) < 1.0
    moved = relocate([{"span": "최고 연5%", "category": "금리조건미표기"}], gold)[0]
    assert gold[moved.start:moved.end] == "최고 연 5%"


def test_small_print_measured_by_area_per_char():
    """AI가 작은 글씨 상자를 넉넉하게 그려도(높이 0.30) 글자당 넓이로 보면 작은 글씨로 잡힌다."""
    blocks = [{"text": "최고 연 5.0%", "box_2d": [469, 263, 536, 747]},
              {"text": "목돈 만들기 딱 좋은 적금", "box_2d": [554, 353, 582, 658]},
              {"text": "*우대조건 충족 시 적용, 기본 연 2.0% (세전)", "box_2d": [581, 359, 601, 655]}]
    sizes = [b["size"] for b in assign_sizes(blocks)]
    assert sizes == ["large", "medium", "small"]
    assert rules.detect_layout(assign_sizes(blocks))[0].category == "작은글씨·숨은조건"


def test_synthetic_photo_labels_load():
    from review.photo_eval import load_photo_cases
    cases = load_photo_cases(pathlib.Path(__file__).parent.parent / "data" / "eval" / "photo_synth")
    assert len(cases) == 12 and all(c["source"] == "합성" for c in cases)


# ---------- 대출 광고 ----------
@pytest.mark.parametrize("text, expected", [
    ("내 통장에 비상금이 90초면 뚝딱", [("90초면 뚝딱", "대출과장", "금소법-대출-01")]),
    ("오늘 승인, 바로 입금되는 직장인 신용대출", [("오늘 승인, 바로 입금", "대출과장", "금소법-대출-01")]),
    ("직장인 신용대출 최저 연 3.9%", [("최저 연 3.9%", "대출금리오인", "금소법-대출-02")]),
    ("하루 이자 330원으로 100만 원 대출", [("하루 이자 330원", "대출금리오인", "금소법-대출-03")]),
])
def test_loan_rules(text, expected):
    assert [(f.span, f.category, f.clause_ids[0]) for f in rules.detect(text)] == expected


@pytest.mark.parametrize("text", [
    "신용대출 최저 연 4.1% ~ 최고 연 9.8%. 금리는 개인 신용도에 따라 달라집니다.",  # 최고금리를 함께 적음
    "대출 심사 후 승인되면 당일 입금될 수 있습니다.",
    "3분이면 대출 한도를 조회할 수 있어요.",
    "대출 연체이자는 하루 단위로 계산됩니다.",
    "적금 하루 1,000원으로 시작하세요.",  # 저축 금액이지 대출이자가 아님
])
def test_loan_rules_leave_factual_text_alone(text):
    assert rules.detect(text) == []


def test_loan_checklist_skips_deposit_only_items():
    from review.checklist import check
    status = {r["key"]: r["status"] for r in check("새봄은행 신용대출 최저 연 4.1% ~ 최고 연 9.8%")["rows"]}
    assert status["protection"] == status["rate_basis"] == "해당 없음"
    # 예금 문구와 '예금자보호'라는 말은 대출로 보지 않는다
    deposit = {r["key"]: r["status"] for r in check("예금자보호 대상 적금, 대출 고객 우대 연 2.0%")["rows"]}
    assert deposit["protection"] == "있음" and deposit["rate_basis"] == "없음"


def test_loan_guidance_is_used_only_for_loan_ads(reviewer):
    from review.judge import system_prompt
    assert "대출과장" in system_prompt(True) and "대출" not in system_prompt(False)
    loan_ids = set(rules.LOAN_CLAUSES)
    assert loan_ids <= {c["id"] for c in reviewer.retrieve("앱으로 신청하는 신용대출", [])}
    deposit = reviewer.retrieve("최저 연 2% 이자를 하루 단위로 주는 적금", [])
    assert len(deposit) >= 4 and not loan_ids & {c["id"] for c in deposit}


def test_loan_eval_sets_load():
    from review.evaluation import load_cases
    for name, n in (("loan", 22), ("loan_holdout", 16)):
        assert len(load_cases(pathlib.Path(__file__).parent.parent / "data" / "eval" / f"{name}.jsonl")) == n


def test_is_phone_by_user_agent():
    """PC에서는 사진 찍기를 숨기고, 휴대폰에서는 꼭 보여 준다."""
    import importlib.util
    from pathlib import Path

    spec = importlib.util.spec_from_file_location(
        "device", Path(__file__).resolve().parent.parent / "frontend" / "device.py")
    device = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(device)

    phones = [
        "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) SamsungBrowser/28.0 "
        "Chrome/130.0.0.0 Mobile Safari/537.36",
        "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) "
        "Version/18.0 Mobile/15E148 Safari/604.1",
        "",  # 기기 이름을 모르면 버튼을 남긴다
    ]
    pcs = [
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 Safari/537.36",
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Safari/605.1.15",
    ]
    assert all(device.is_phone(u) for u in phones)
    assert not any(device.is_phone(u) for u in pcs)


# ---------- 직접 넣은 규정 ----------
def _fake_llm(reviewer, monkeypatch, findings):
    """AI 대신 정해 둔 답을 돌려주고, AI에게 보낸 조항을 기록한다."""
    seen = {}

    def raw(text, ctx, layout=None):
        seen["ctx"] = ctx
        return {"findings": findings, "revised_text": "고친 문구", "summary": ""}

    monkeypatch.setattr(reviewer, "llm", object())
    monkeypatch.setattr(reviewer, "llm_raw", raw)
    return seen


def test_custom_regulations_are_cleaned():
    from review import custom
    got = custom.clean([{"title": "", "text": " 속어를 쓰지 않는다. "}, {"title": "빈 내용", "text": " "}, "글자", None,
                        {"title": "긴 것", "text": "가" * 5000}])
    assert [c["id"] for c in got] == ["직접-01", "직접-02"]
    assert got[0]["title"] == got[0]["text"] == "속어를 쓰지 않는다."
    assert len(got[1]["text"]) == custom.MAX_TEXT
    assert len(custom.clean([{"text": f"규정 {i}"} for i in range(99)])) == custom.MAX_ITEMS
    assert custom.clean(None) == custom.clean("x") == []


def test_custom_regulation_reaches_ai_and_is_shown_as_ground(reviewer, monkeypatch):
    seen = _fake_llm(reviewer, monkeypatch, [
        {"span": "대박", "category": "기타", "risk": "낮음", "clause_ids": ["직접-01"], "suggestion": "좋은"},
        {"span": "", "category": "필수표시누락", "risk": "중간", "clause_ids": ["직접-02"], "suggestion": "고객센터 1588-0000"}])
    res = reviewer.review("대박 적금", extra=[{"title": "속어 금지", "text": "대박 같은 속어를 쓰지 않는다."},
                                          {"title": "고객센터", "text": "고객센터 번호를 넣는다."}])
    assert {"직접-01", "직접-02"} <= {c["id"] for c in seen["ctx"]}
    assert [f["clauses"][0]["title"] for f in res["findings"]] == ["속어 금지", "고객센터"]  # 빠진 내용 지적도 남는다
    assert res["custom"] == {"total": 2, "used": True}


def test_custom_regulation_stays_in_one_request(reviewer, monkeypatch):
    reviewer.review("대박 적금", extra=[{"text": "대박 같은 속어를 쓰지 않는다."}])
    seen = _fake_llm(reviewer, monkeypatch, [{"span": "대박", "clause_ids": ["직접-01"]}])
    res = reviewer.review("대박 적금")
    assert not any(c["id"].startswith("직접-") for c in seen["ctx"])
    assert res["findings"][0]["clauses"] == [] and res["custom"] == {"total": 0, "used": False}


def test_custom_guide_only_when_needed():
    from review.judge import CUSTOM_GUIDE, system_prompt
    for loan in (True, False):
        assert CUSTOM_GUIDE not in system_prompt(loan)
        assert system_prompt(loan, True).replace(CUSTOM_GUIDE, "") == system_prompt(loan)


def test_api_accepts_custom_regulations(monkeypatch):
    from fastapi.testclient import TestClient
    from review import api
    monkeypatch.setattr(api, "reviewer", lambda: Reviewer(OFFLINE))
    c = TestClient(api.app)
    assert c.post("/review/text", json={"text": "대박 적금", "custom": [{"text": "속어 금지"}]}).json()["custom"]["total"] == 1
    assert c.post("/review/text", json={"text": "대박 적금"}).json()["custom"]["total"] == 0
