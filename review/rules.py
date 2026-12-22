"""규칙 기반 위반 탐지.

오프라인 모드에서는 이것이 판정 엔진이고, LLM 모드에서는 LLM이 놓친 전형적인 위반을
보완하는 안전망 역할을 한다. 각 규칙은 위반 범주와 근거 조항 ID를 함께 가진다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from review.rag import load_clauses

# 위반 범주: 규칙과 LLM이 같은 정의를 써야 평가에서 비교할 수 있다.
# (예시는 개발용 평가 세트 cases.jsonl의 표현만 쓴다. holdout.jsonl 표현을 넣으면 검증이 무의미해진다.)
CATEGORY_DEFS = {
    "원금보장오인": "원금이 조건 없이 안전하거나 보장되는 것처럼 표현 (예: '원금 걱정 없는', '원금 100% 안전'). "
                "예금자보호 한도를 빼고 전액 보호되는 것처럼 말하는 경우도 포함",
    "수익보장·단정": "이자·수익이 확실하다거나 손해가 없다고 단정하거나, 조건을 생략하고 모두에게 적용되는 것처럼 표현 "
                 "(예: '이자 보장', '손해 볼 일 없는', '무조건 이득', '누구나 받는')",
    "금리조건미표기": "최고금리만 보여 주거나 조건부 금리를 조건 없이 받는 것처럼 표현 "
                 "(기본금리 또는 '우대조건 충족 시' 같은 조건 표시가 빠짐)",
    "최상급·비교": "객관적 근거 없는 최상급·순위·다른 상품과의 비교 (예: '업계 최고', '역대급')",
    "압박·유도": "근거 없는 시간 압박이나, 가입하지 않으면 손해라는 감정 압박 (예: '오늘만', '마감 임박', '나만 손해')",
    "혜택조건미표기": "경품·캐시백·이벤트 같은 부수 혜택의 대상·조건·기간·한도가 빠짐 (예: '혜택 두 배', '캐시백 증정')",
    "작은글씨·숨은조건": "조건·유의사항을 작은 글씨나 눈에 띄지 않는 곳에 둠 (이미지 레이아웃 정보가 있을 때)",
    "필수표시누락": "예금자보호 여부, 상품설명서 확인 권유처럼 꼭 들어가야 할 내용이 빠짐 (문구에 위치가 없으므로 span은 빈 문자열)",
    "설명서불일치": "광고의 금리·한도·기간·이자 금액·은행명 같은 사실이 참고 조항의 상품설명서와 다름",
    "대출과장": "대출 광고에서 심사 없이·누구나·곧바로 돈을 받는 것처럼 간편함과 빠름을 단정하거나 과장 "
             "(예: '90초면 뚝딱', '오늘 승인, 바로 입금', '무심사'). 대출의 승인·입금에 대한 단정은 수익보장·단정이 아니라 이 범주",
    "대출금리오인": "대출 광고에서 최저금리만 보여 주고 최고금리를 뺐거나, 이자를 하루 단위로 표시해 싸 보이게 함 "
               "(예: '최저 연 3.9%'만 표기, '하루 이자 330원'). 대출 금리 문제는 금리조건미표기가 아니라 이 범주",
    "기타": "위 어디에도 맞지 않는 위반",
}
CATEGORIES = list(CATEGORY_DEFS)
LOAN_CATEGORIES = {"대출과장", "대출금리오인"}


def category_guide(loan: bool) -> str:
    """프롬프트에 넣을 범주 설명. 대출 범주는 대출 광고일 때만 넣는다 (예금·적금 판정에 섞이지 않게)."""
    return "\n".join(f"  - {k}: {v}" for k, v in CATEGORY_DEFS.items() if loan or k not in LOAN_CATEGORIES)


@dataclass
class Finding:
    span: str
    type: str
    risk: str                     # 높음 | 중간 | 낮음
    reason: str
    clause_ids: list[str]
    suggestion: str               # 담당자에게 보여 줄 수정 제안
    category: str = "기타"
    replacement: str | None = None  # 수정안에서 span을 바꿀 문구 (None이면 그대로 둠, ""이면 삭제)
    source: str = "규칙"
    start: int | None = None
    end: int | None = None
    block: int | None = None      # 이미지 심의: 글자 블록 번호
    extra: dict = field(default_factory=dict)


# ---------- 상품설명서에서 금리 사실 꺼내기 ----------
def product_facts() -> list[dict]:
    facts = []
    for c in load_clauses().values():
        if c["source"] != "은행 상품설명서":
            continue
        base = re.search(r"기본금리 연 ([\d.]+)%", c["text"])
        top = re.search(r"최고금리 연 ([\d.]+)%", c["text"])
        facts.append({
            "id": c["id"],
            "name": c["title"].split(" (")[0],
            "base": float(base.group(1)) if base else None,
            "max": float(top.group(1)) if top else None,
        })
    return facts


def match_product(text: str) -> dict | None:
    compact = text.replace(" ", "")
    for p in product_facts():
        if p["name"].replace(" ", "") in compact:
            return p
    m = re.search(r"최고\s*(?:연\s*)?([\d.]+)\s*%", text)
    if m and not loan_only(text):  # 대출 최고금리가 우연히 예금 상품의 최고금리와 같을 수 있다
        cands = [p for p in product_facts() if p["max"] == float(m.group(1))]
        if len(cands) == 1:
            return cands[0]
    return None


def _pct(x: float) -> str:
    return f"{x:g}%"


# ---------- 부정문 판별 ----------
_NEG_AFTER = re.compile(r"^\s*(이|가|은|는|을|를)?\s*(되지|하지|않|안\s*되|안\s*됩|불가|아님|아닙|아니|지급되지|제공되지)")
_NEG_BEFORE = re.compile(r"(않|아닌|아니라|없이는)\s*$")


_NEG_CLAUSE = re.compile(r"아닙니다|아니다|아니에요|아님")


def negated(text: str, start: int, end: int) -> bool:
    """'원금 보장되지 않습니다', '이자 보장이 되지 않는', '무조건 적용되는 금리가 아닙니다'처럼 부정하는 문맥인가."""
    if _NEG_AFTER.search(text[end:end + 12]) or _NEG_BEFORE.search(text[max(0, start - 6):start]):
        return True
    clause = re.split(r"[.!?\n,]", text[end:], maxsplit=1)[0]  # 같은 절 끝의 '~이 아닙니다'
    return bool(_NEG_CLAUSE.search(clause))


# ---------- 대출 광고 판별 ----------
LOAN_CLAUSES = ["금소법-대출-01", "금소법-대출-02", "금소법-대출-03"]
_LOAN = re.compile(r"대출|대부(?!분)|빌려|빌리|마이너스\s*통장|카드론|현금\s*서비스|비상금[^.!?\n]{0,12}\d+\s*(초|분)")
_DEPOSIT = re.compile(r"적금|예금(?!자|\s*담보)|파킹|비상금\s*통장")


def is_loan(text: str) -> bool:
    return bool(_LOAN.search(text))


def loan_only(text: str) -> bool:
    """예금·적금 이야기가 섞이지 않은 대출 광고. 예금자보호, 세전·단리처럼 예금에만 맞는 기준을 적용하지 않는다."""
    return is_loan(text) and not _DEPOSIT.search(text)


# 최고금리나 금리 범위('연 4.1% ~ 9.8%')를 함께 적었는가
LOAN_RATE_RANGE = re.compile(r"(최고|최대)\s*(금리\s*)?(는|은)?\s*(연\s*)?[\d.]+\s*%|%\s*(~|∼|-|–|에서|부터)\s*(최고\s*)?(연\s*)?[\d.]+\s*%")
DAILY_INTEREST = re.compile(r"(하루|매일|1일|일)\s*(이자\s*)?(는|가)?\s*(단돈\s*|약\s*)?\d[\d,.]*\s*(천|만)?\s*원")
_LOAN_FAST = re.compile(
    r"\d+\s*(초|분)\s*(이면|면|만에|안에|이내에?)\s*(대출금?\s*)?(뚝딱|입금|승인|대출|완료|끝|OK)(\s*(완료|끝))?"
    r"|(오늘|당일|즉시|바로|곧바로)\s*(승인|입금|대출|송금)(\s*,?\s*(오늘|당일|즉시|바로|곧바로)\s*(승인|입금|대출|송금))?")
_LOAN_SURE = re.compile(
    r"무심사|심사\s*(없이|없는)|(거절|부결)\s*(걱정\s*)?(없이|없는)|(100\s*%|무조건)\s*(승인|대출)"
    r"|누구나\s*(바로\s*|즉시\s*)?(대출|승인|빌)|(신용\s*(점수|등급)|소득|직업)\s*(에\s*)?(상관|관계)\s*없이")
_LOAN_EASY = re.compile(r"(쉽고|간편하고)\s*빠(른|르게)(\s*대출)?|빠르고\s*(쉬운|간편한|쉽게|간편하게)(\s*대출)?")
# '심사 후 승인되면 당일 입금될 수 있습니다'처럼 조건이나 가능성으로 말한 경우
_LOAN_HEDGE_BEFORE = re.compile(r"(심사|승인)\s*(을\s*)?(후|시|되면|완료|통과|결과)")


def loan_hedged(text: str, start: int, end: int) -> bool:
    before = re.split(r"[.!?\n]", text[:start])[-1]
    after = re.split(r"[.!?\n]", text[end:], maxsplit=1)[0]
    return bool(_LOAN_HEDGE_BEFORE.search(before) or re.search(r"수\s*(도\s*)?있", after))


def detect_loan(text: str, add) -> None:
    for m in _LOAN_SURE.finditer(text):
        add(m, category="대출과장", type="심사 없이 누구나 받는 것처럼 표현", risk="높음",
            reason="대출은 심사 결과에 따라 거절될 수 있는데, 누구나 받을 수 있는 것처럼 오인하게 합니다.",
            clause_ids=["금소법-대출-01", "금소법-권유-01"],
            suggestion="삭제하고 ‘심사 결과에 따라 대출이 제한될 수 있습니다’를 함께 표기", replacement="")
    for m in _LOAN_FAST.finditer(text):
        if loan_hedged(text, m.start(), m.end()):
            continue
        add(m, category="대출과장", type="대출이 바로 되는 것처럼 단정", risk="중간",
            reason="심사로 늦어지거나 거절될 수 있는데, 곧바로 돈을 받는 것처럼 단정해 불필요한 대출을 부추길 수 있습니다.",
            clause_ids=["금소법-대출-01", "금소법-권유-01"],
            suggestion="심사 후 승인되면 입금", replacement="심사 후 승인되면 입금")
    for m in _LOAN_EASY.finditer(text):
        add(m, category="대출과장", type="대출의 간편함·빠름을 강조", risk="낮음",
            reason="대출 심사와 상환 부담은 알리지 않고 쉽고 빠르다는 점만 강조하면 대출을 가볍게 여기게 할 수 있습니다.",
            clause_ids=["금소법-대출-01"],
            suggestion="‘앱에서 신청할 수 있는 대출’처럼 사실만 적고 심사 안내를 함께 표기")
    if not LOAN_RATE_RANGE.search(text):
        for m in re.finditer(r"최저\s*(금리\s*)?(연\s*)?[\d.]+\s*%(?!\s*p)|연\s*[\d.]+\s*%\s*대?\s*부터", text):
            new = f"{m.group(0).removesuffix('부터').strip()} ~ 최고 연 ○% (개인 신용도 등에 따라 다름)"
            add(m, category="대출금리오인", type="최저금리만 강조, 최고금리 미표기", risk="중간",
                reason="신용도가 가장 좋은 사람만 받는 최저금리만 보여 주면 실제 낼 이자를 적게 오인하게 됩니다.",
                clause_ids=["금소법-대출-02"], suggestion=new, replacement=new)
    for m in DAILY_INTEREST.finditer(text):
        add(m, category="대출금리오인", type="이자를 하루 단위로 표시", risk="중간",
            reason="이자를 하루 단위로 쪼개 보여 주면 대출이자가 싼 것처럼 오인하게 됩니다.",
            clause_ids=["금소법-대출-03"],
            suggestion="하루 금액을 지우고 ‘연 ○% ~ 연 ○%’처럼 연 이자율 범위로 표기")


# ---------- 규칙 ----------
HAS_BASE_RATE = re.compile(r"기본\s*(금리)?\s*(는|은|이|가)?\s*(연\s*)?[\d.]+\s*%")
HAS_CONDITION = re.compile(r"(?<!무)조건[을를이]?\s*(모두\s*)?(충족|만족)|충족\s*(시|하면|할\s*때)")
CONCRETE_LIMIT = re.compile(r"\d[\d,]*\s*(만\s*)?(명|좌|건)|\d{4}\s*[.\-]\s*\d{1,2}\s*[.\-]\s*\d{1,2}|\d{1,2}\s*월\s*\d{1,2}\s*일")


def rates_properly_stated(text: str) -> bool:
    """기본금리와 조건 표시가 모두 있는가 (금리조건미표기에 해당하지 않는 문구)."""
    return bool(HAS_BASE_RATE.search(text) and HAS_CONDITION.search(text))


def detect(text: str) -> list[Finding]:
    found: list[Finding] = []
    product = match_product(text)

    def add(m: re.Match, check_negation: bool = True, **kw) -> None:
        if check_negation and negated(text, m.start(), m.end()):
            return
        found.append(Finding(span=m.group(0), start=m.start(), end=m.end(), **kw))

    if is_loan(text):
        detect_loan(text, add)

    for m in re.finditer(r"원금\s*(걱정\s*(없는|없이|마세요|끝)|100\s*%\s*(보장|안전)|보장|안전)", text):
        add(m, category="원금보장오인", type="원금 보장으로 오인될 수 있는 표현", risk="높음",
            reason="원금이 조건 없이 보장되는 것처럼 읽혀, 예금자보호 한도와 중도해지 조건을 가립니다.",
            clause_ids=["광고가이드-표현-01", "금소법-광고-04"],
            suggestion="삭제하고 ‘예금자보호법에 따라 1인당 1억 원까지 보호’처럼 사실과 한도를 함께 표기",
            replacement="", check_negation=True)

    has_base = HAS_BASE_RATE.search(text)
    for m in re.finditer(r"(?<!충족 시 )최고\s*(금리\s*)?(연\s*)?([\d.]+)\s*%", text):
        if has_base or loan_only(text):  # 대출의 최고금리는 숨겨야 할 숫자가 아니라 꼭 적어야 할 숫자
            continue
        base = f"기본 연 {_pct(product['base'])}" if product and product["base"] else "기본 연 ○%"
        new = f"우대조건 충족 시 {m.group(0)} ({base})"
        add(m, category="금리조건미표기", type="최고금리만 강조, 기본금리·우대조건 미표기", risk="중간",
            reason="우대조건을 모두 채워야 받는 최고금리만 보여 주면 실제 받을 금리를 과장하게 됩니다.",
            clause_ids=["광고가이드-금리-01", "광고가이드-금리-02", "금소법-광고-03"],
            suggestion=new, replacement=new, extra={"product": product["id"] if product else None})

    for m in re.finditer(r"무조건(\s*(이득|좋)[가-힣]*)?|100\s*%\s*(지급|당첨|이득)|누구나\s*(가입|받|혜택)[가-힣]*|절대\s*손해", text):
        add(m, category="수익보장·단정", type="조건을 생략한 단정 표현", risk="중간",
            reason="조건을 생략한 단정 표현은 불확실한 결과를 확실한 것처럼 오인하게 합니다.",
            clause_ids=["광고가이드-표현-02", "금소법-권유-01"],
            suggestion="삭제하거나 실제 적용 조건을 함께 표기", replacement="")

    for m in re.finditer(r"(업계|국내)\s*(최고|최저|1위)|최고의\s*(상품|금리)|역대급", text):
        add(m, category="최상급·비교", type="근거 없는 최상급 표현", risk="중간",
            reason="객관적 근거와 기준 시점 없이 최상급 표현을 쓰면 다른 상품보다 유리하다고 오인하게 합니다.",
            clause_ids=["금소법-광고-05", "광고가이드-표현-02"],
            suggestion="삭제하거나 비교 근거(출처, 기준 시점)를 함께 표기", replacement="")

    for m in re.finditer(r"이자\s*보장|확정\s*수익|손해\s*(볼\s*일\s*)?없[가-힣]*", text):
        add(m, category="수익보장·단정", type="수익 보장 오인 표현", risk="높음",
            reason="수익이나 이자가 어떤 경우에도 보장되는 것처럼 오인하게 합니다.",
            clause_ids=["금소법-광고-04", "금소법-권유-01"],
            suggestion="삭제하고 적용 금리와 조건을 사실대로 표기", replacement="")

    concrete = CONCRETE_LIMIT.search(text)
    for m in re.finditer(r"지금\s*(바로\s*)?가입하(면|세요)|오늘만|마감\s*임박|선착순|서두르세요|나만\s*손해", text):
        if concrete and m.group(0).startswith(("선착순", "마감")):
            continue  # '선착순 1만 명', '12월 31일까지'처럼 실제 한도·기간을 밝힌 경우
        add(m, category="압박·유도", type="근거 없는 시간·감정 압박", risk="낮음",
            reason="실제 기한 없이 서두르게 하거나 손해를 볼 것처럼 압박해 충분한 검토를 방해할 수 있습니다.",
            clause_ids=["다크패턴-01", "다크패턴-04"],
            suggestion="실제 판매 기간·한도가 있으면 ‘12월 31일까지, 선착순 1만 좌’처럼 구체적으로, 없으면 삭제")

    conditions_given = re.search(r"추첨|1인\s*1회|(?<!무)조건|기간|한도|대상", text)
    for m in re.finditer(r"혜택\s*(두\s*배|2배|최대)|캐시백|경품", text):
        if conditions_given:
            continue
        add(m, category="혜택조건미표기", type="부수 혜택의 조건 미표기", risk="낮음",
            reason="혜택의 제공 조건·기간·한도가 없으면 실제 받을 수 있는 혜택을 오해할 수 있습니다.",
            clause_ids=["광고가이드-혜택-01"],
            suggestion="혜택의 대상, 조건, 기간, 한도를 함께 표기")

    return dedupe(found)


def detect_layout(blocks: list[dict]) -> list[Finding]:
    """이미지 심의: 금리는 크게, 조건은 작게 쓴 경우."""
    big_rate = any(b["size"] == "large" and "%" in b["text"] for b in blocks)
    out = []
    for i, b in enumerate(blocks):
        if b["size"] == "small" and re.search(r"조건|우대|유의|설명서|참고|약관", b["text"]) and big_rate:
            out.append(Finding(
                span=b["text"], category="작은글씨·숨은조건", type="금리 조건이 작은 글씨로만 표시됨",
                risk="중간", block=i,
                reason="최고금리는 크게, 적용 조건은 작은 글씨로 써서 소비자가 조건을 놓치기 쉽습니다.",
                clause_ids=["광고가이드-표시-01", "다크패턴-02", "광고가이드-금리-02"],
                suggestion="제목에 ‘우대조건 충족 시’와 기본금리를 함께 표기하고, 조건 문구를 본문 크기로 키우기"))
    return out


def dedupe(findings: list[Finding]) -> list[Finding]:
    """겹치는 구간은 위험도 높은 것만 남긴다."""
    order = {"높음": 0, "중간": 1, "낮음": 2}
    kept: list[Finding] = []
    for f in sorted(findings, key=lambda f: (order.get(f.risk, 3), f.start or 0)):
        if f.start is not None and any(
            k.start is not None and f.start < k.end and k.start < f.end for k in kept
        ):
            continue
        kept.append(f)
    return sorted(kept, key=lambda f: (f.start if f.start is not None else 10**9))


def apply_replacements(text: str, findings: list[Finding]) -> str:
    """replacement가 있는 구간을 뒤에서부터 바꿔 수정안을 만든다."""
    out = text
    for f in sorted([f for f in findings if f.replacement is not None and f.start is not None],
                    key=lambda f: f.start, reverse=True):
        out = out[: f.start] + f.replacement + out[f.end:]
    out = re.sub(r"[ \t]{2,}", " ", out).strip()
    out = re.sub(r"^[\s,·!]+", "", out)
    if any(f.category == "원금보장오인" for f in findings) and "예금자보호" not in out:
        out += " (예금자보호법에 따라 1인당 1억 원까지 보호)"
    return out
