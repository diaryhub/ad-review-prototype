"""상품설명서 숫자 대조.

광고에 나온 금리·월 납입 한도·가입 기간·이자 금액·예금자보호 한도를 상품설명서의 숫자와 비교한다.
숫자 비교는 규칙으로 정확히 할 수 있으므로 LLM을 쓰지 않는다.
광고에 상품명이 직접 나올 때만 대조한다 (어느 상품인지 추측해서 대조하면 오탐이 난다).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from review.rag import load_clauses
from review.rules import Finding

UNITS = {"억": 100_000_000, "천만": 10_000_000, "백만": 1_000_000, "만": 10_000, "천": 1_000}
RATE_RE = re.compile(r"(최고|최대|기본)?\s*(금리\s*)?(는|은|이)?\s*연\s*(\d+(?:\.\d+)?)\s*%(?!\s*p)")
MONTHLY_RE = re.compile(r"(?:매달|매월|월)\s*(최대\s*)?(\d[\d,.]*)\s*(만|천)\s*원")
MONTHS_RE = re.compile(r"(\d+)\s*개월|(\d+)\s*년\s*(만기|동안|뒤|후|간|맡기|예치)")
INTEREST_RE = re.compile(r"이자\S*\s*(최대\s*)?(약\s*)?(?P<num>\d[\d,.]*)\s*(?P<unit>만|천)\s*원")
MIN_AMOUNT_RE = re.compile(r"(\d[\d,.]*)\s*(억|천만|백만|만)\s*원\s*(부터|이상)")
BONUS_RE = re.compile(r"우대\s*(금리)?\s*(는|은)?\s*최대\s*연\s*(\d+(?:\.\d+)?)\s*%\s*p")
DEPOSIT_RE = re.compile(r"(\d[\d,.]*)\s*(억|천만|백만|만)\s*원\s*(을|를)?[^.!?\n]{0,12}?(맡기|예치|넣)")
PROTECT_RE = re.compile(r"(\d[\d,.]*)\s*(억|천만|만)\s*원\s*까지\s*보호")
CLAUSE_IDS = ["금소법-광고-01", "금소법-광고-03"]


@dataclass
class FactRow:
    item: str
    ad: str
    sheet: str
    ok: bool
    note: str = ""


@dataclass
class FactCheck:
    product: dict | None
    rows: list[FactRow] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "product": self.product["name"] if self.product else None,
            "sheet_id": self.product["clause_id"] if self.product else None,
            "rows": [r.__dict__ for r in self.rows],
            "note": None if self.product else "광고에 상품명이 없어 상품설명서 대조를 하지 않았어요.",
        }


def products() -> list[dict]:
    out = []
    for c in load_clauses().values():
        if c.get("facts"):
            out.append({**c["facts"], "clause_id": c["id"]})
    return out


def find_product(text: str) -> dict | None:
    compact = text.replace(" ", "")
    for p in products():
        if p["name"].replace(" ", "") in compact:
            return p
    return None


def _won(num: str, unit: str | None) -> int:
    return int(float(num.replace(",", "")) * UNITS.get(unit or "", 1))


def _r(rate: float) -> str:
    """금리 표기: 2.0, 3.2, 2.25 (상품설명서와 같은 꼴)."""
    s = f"{rate:.2f}".rstrip("0")
    return s + "0" if s.endswith(".") else s


def _fmt_won(n: int) -> str:
    if n >= 100_000_000 and n % 100_000_000 == 0:
        return f"{n // 100_000_000}억 원"
    if n >= 10_000:
        return f"{n / 10_000:g}만 원"
    return f"{n:,}원"


def _max_interest(p: dict, text: str) -> tuple[int, str] | None:
    """설명서 최고금리로 계산한 최대 이자 (광고에 나온 금액·기간 기준)."""
    m_months = MONTHS_RE.search(text)
    months = None
    if m_months:
        months = int(m_months.group(1)) if m_months.group(1) else int(m_months.group(2)) * 12
    months = months or p["max_months"]
    r = p["max_rate"] / 100
    if p["type"] == "적금":
        m = MONTHLY_RE.search(text)
        if not m:
            return None
        monthly = _won(m.group(2), m.group(3))
        return round(monthly * r / 12 * months * (months + 1) / 2), f"월 {_fmt_won(monthly)}·{months}개월·최고 연 {_r(p['max_rate'])}% 단리"
    m = DEPOSIT_RE.search(text)
    if not m:
        return None
    principal = _won(m.group(1), m.group(2))
    return round(principal * r * months / 12), f"{_fmt_won(principal)}·{months}개월·최고 연 {_r(p['max_rate'])}% 단리"


def check(text: str) -> FactCheck:
    p = find_product(text)
    fc = FactCheck(product=p)
    if not p:
        return fc

    def mismatch(m: re.Match, item: str, ad: str, sheet: str, suggestion: str, replacement: str | None = None):
        fc.rows.append(FactRow(item, ad, sheet, False))
        fc.findings.append(Finding(
            span=m.group(0).strip(), start=m.start() + (len(m.group(0)) - len(m.group(0).lstrip())), end=m.end(),
            category="설명서불일치", type=f"상품설명서와 다른 {item}", risk="높음",
            reason=f"광고는 {ad}인데 상품설명서({p['name']})는 {sheet}입니다.",
            clause_ids=[p["clause_id"], *CLAUSE_IDS], suggestion=suggestion, replacement=replacement,
            source="설명서 대조"))

    # 1) 금리
    allowed = {p["base_rate"], p["max_rate"]} | ({p["early_rate"]} if p.get("early_rate") else set())
    for m in RATE_RE.finditer(text):
        label, value = m.group(1), float(m.group(4))
        if label != "기본" and re.search(r"우대\s*(금리)?\s*(는|은)?\s*$", text[max(0, m.start() - 8):m.start()]):
            # '우대금리 최대 연 3.0%'는 최고금리가 아니라 우대 폭이다
            item, expect = "우대금리 폭", round(p["max_rate"] - p["base_rate"], 2)
            ok = value == expect
            sheet = f"최대 연 {_r(expect)}%p"
            label = "우대 최대" if label else "우대"
        elif label == "기본":
            item, expect = "기본금리", p["base_rate"]
            ok = value == expect
            sheet = f"연 {_r(expect)}%"
        elif label in ("최고", "최대"):
            item, expect = "최고금리", p["max_rate"]
            ok = value == expect
            sheet = f"연 {_r(expect)}%"
        else:
            item, expect = "금리", None
            ok = value in allowed
            sheet = f"기본 연 {_r(p['base_rate'])}% / 최고 연 {_r(p['max_rate'])}%" + (
                f" / 중도해지 연 {_r(p['early_rate'])}%" if p.get("early_rate") else "")
        ad = f"{label + ' ' if label else ''}연 {_r(value)}%"
        if ok:
            fc.rows.append(FactRow(item, ad, sheet, True))
        else:
            fixed = m.group(0).replace(m.group(4), f"{_r(expect)}") if expect is not None else None
            mismatch(m, item, ad, sheet, fixed or f"상품설명서 금리({sheet})로 고치기", fixed)

    # 2) 월 납입 한도 (적금)
    if p["type"] == "적금" and p.get("monthly_max"):
        for m in MONTHLY_RE.finditer(text):
            amount = _won(m.group(2), m.group(3))
            if amount > p["monthly_max"] or (m.group(1) and amount != p["monthly_max"]):
                fix = f"월 최대 {_fmt_won(p['monthly_max'])}"
                mismatch(m, "월 납입 한도", f"월 {_fmt_won(amount)}", f"월 최대 {_fmt_won(p['monthly_max'])}", fix, fix)
            else:
                fc.rows.append(FactRow("월 납입액", f"월 {_fmt_won(amount)}", f"월 최대 {_fmt_won(p['monthly_max'])}", True))

    # 3) 가입 기간
    for m in MONTHS_RE.finditer(text):
        months = int(m.group(1)) if m.group(1) else int(m.group(2)) * 12
        rng = (f"{p['min_months']}개월" if p["min_months"] == p["max_months"]
               else f"{p['min_months']}~{p['max_months']}개월")
        if p["min_months"] <= months <= p["max_months"]:
            fc.rows.append(FactRow("가입 기간", f"{months}개월", rng, True))
        else:
            mismatch(m, "가입 기간", f"{months}개월", rng, f"가입 기간 {rng}")

    # 4) 이자 금액
    for m in INTEREST_RE.finditer(text):
        claimed = _won(m.group("num"), m.group("unit"))
        calc = _max_interest(p, text)
        if calc is None:
            continue
        most, basis = calc
        if claimed > most * 1.05:  # 반올림 표기를 감안해 5%까지는 허용
            mismatch(m, "이자 금액", f"이자 {_fmt_won(claimed)}", f"최대 약 {most:,}원 ({basis})",
                     f"이자 최대 약 {_fmt_won(round(most, -3))}(세전, 우대조건 충족 시)")
        else:
            fc.rows.append(FactRow("이자 금액", f"이자 {_fmt_won(claimed)}", f"최대 약 {most:,}원 ({basis})", True))

    # 5) 판매 은행 (다른 상품의 은행 이름을 붙인 경우)
    for other in {q["bank"] for q in products()} - {p["bank"]}:
        for m in re.finditer(re.escape(other), text):
            mismatch(m, "판매 은행", other, p["bank"], p["bank"], p["bank"])
    if p["bank"] in text:
        fc.rows.append(FactRow("판매 은행", p["bank"], p["bank"], True))

    # 6) 최소 가입 금액
    if p.get("min_amount"):
        for m in MIN_AMOUNT_RE.finditer(text):
            amount = _won(m.group(1), m.group(2))
            sheet = f"{_fmt_won(p['min_amount'])} 이상"
            if amount < p["min_amount"]:
                fix = f"{_fmt_won(p['min_amount'])}{m.group(3)}"
                mismatch(m, "최소 가입 금액", f"{_fmt_won(amount)} {m.group(3)}", sheet, fix, fix)
            else:
                fc.rows.append(FactRow("최소 가입 금액", f"{_fmt_won(amount)} {m.group(3)}", sheet, True))

    # 7) 우대금리 폭 (%p)
    for m in BONUS_RE.finditer(text):
        value, expect = float(m.group(3)), round(p["max_rate"] - p["base_rate"], 2)
        if value == expect:
            fc.rows.append(FactRow("우대금리 폭", f"최대 연 {_r(value)}%p", f"최대 연 {_r(expect)}%p", True))
        else:
            fixed = m.group(0).replace(m.group(3), f"{_r(expect)}")
            mismatch(m, "우대금리 폭", f"최대 연 {_r(value)}%p", f"최대 연 {_r(expect)}%p", fixed, fixed)

    # 8) 예금자보호 한도
    for m in PROTECT_RE.finditer(text):
        limit = _won(m.group(1), m.group(2))
        sheet = _fmt_won(p["protection_limit"])
        if limit == p["protection_limit"]:
            fc.rows.append(FactRow("예금자보호 한도", _fmt_won(limit), sheet, True))
        else:
            mismatch(m, "예금자보호 한도", _fmt_won(limit), sheet, f"{sheet}까지 보호", f"{sheet}까지 보호")

    return fc
