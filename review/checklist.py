"""필수 표시사항 체크리스트.

광고에 '있어야 하는데 빠진' 내용을 찾는다 (금소법-광고-02, 광고가이드-필수-01).
위반 구간이 아니라 광고 전체에 대한 점검이므로 지적 목록과 따로 보여 준다.
"""

from __future__ import annotations

import re

from review.factcheck import RATE_RE
from review.rules import loan_only

ITEMS = [
    {
        "key": "seller",
        "label": "판매회사 이름",
        "clause_ids": ["금소법-광고-02"],
        "pattern": r"[가-힣A-Za-z]{1,10}(은행|저축은행|금고|신협|증권|보험|캐피탈)",
        "fix": "광고 주체(예: '새봄은행')를 적어 주세요.",
    },
    {
        "key": "read_docs",
        "label": "상품설명서·약관 확인 권유",
        "clause_ids": ["금소법-광고-02", "광고가이드-필수-01"],
        "pattern": r"(상품\s*설명서|약관)[^.\n]{0,25}(읽어|확인|참고|참조|살펴)",
        "fix": "'가입 전 상품설명서와 약관을 반드시 읽어 보시기 바랍니다.'를 넣어 주세요.",
    },
    {
        "key": "protection",
        "label": "예금자보호 여부",
        "clause_ids": ["금소법-광고-02", "금소법-광고-04"],
        "deposit_only": True,
        "pattern": r"예금자\s*보호",
        "fix": "'이 예금은 예금자보호법에 따라 1인당 1억 원까지 보호됩니다.'를 넣어 주세요.",
    },
    {
        "key": "approval",
        "label": "심의필 번호·유효기간",
        "clause_ids": ["광고가이드-필수-01"],
        "pattern": r"심의필|심의\s*번호|준법감시인\s*심의",
        "fix": "'준법감시인 심의필 제[번호]호 (유효기간: [날짜]까지)'를 넣어 주세요.",
    },
    {
        "key": "rate_basis",
        "label": "금리 기준 (세전·세후, 단리·복리)",
        "clause_ids": ["금소법-광고-02", "광고가이드-금리-03"],
        "needs_rate": True,
        "deposit_only": True,
        "parts": {"세전·세후": r"세전|세후", "단리·복리": r"단리|복리"},
        "fix": "금리 옆에 '(세전, 단리)'처럼 기준을 적어 주세요.",
    },
]


def check(text: str) -> dict:
    has_rate = bool(RATE_RE.search(text))
    loan = loan_only(text)
    rows = []
    for it in ITEMS:
        row = {"key": it["key"], "label": it["label"], "clause_ids": it["clause_ids"], "fix": ""}
        if it.get("deposit_only") and loan:
            row.update(status="해당 없음", detail="대출 광고에는 적용하지 않음")
        elif it.get("needs_rate") and not has_rate:
            row.update(status="해당 없음", detail="금리를 광고하지 않음")
        elif "parts" in it:
            missing = [name for name, pat in it["parts"].items() if not re.search(pat, text)]
            if not missing:
                row.update(status="있음", detail="")
            else:
                row.update(status="없음" if len(missing) == len(it["parts"]) else "일부",
                           detail=", ".join(missing) + " 표시가 없음", fix=it["fix"])
        else:
            m = re.search(it["pattern"], text)
            if m:
                row.update(status="있음", detail=f"‘{m.group(0).strip()}’")
            else:
                row.update(status="없음", detail="", fix=it["fix"])
        rows.append(row)

    applicable = [r for r in rows if r["status"] != "해당 없음"]
    passed = sum(r["status"] == "있음" for r in applicable)
    return {
        "rows": rows,
        "passed": passed,
        "total": len(applicable),
        "note": "짧은 문구만 심의할 때는 이 항목들이 광고물의 다른 곳(하단 고지 등)에 들어가면 됩니다.",
    }
