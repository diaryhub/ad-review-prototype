"""평가 세트 채점.

지적 하나가 정답으로 인정되려면 (1) 같은 위반 범주이고 (2) 정답 구간과 글자 위치가 겹쳐야 한다(엄격 기준).
범주는 틀렸어도 위치가 겹치면 맞은 것으로 치는 '위치 기준'도 함께 계산한다.
'필수표시누락'은 문구에 위치가 없고 평가 세트에 정답을 달지 않았으므로 채점에서 뺀다.
"""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

from review.rules import CATEGORIES, Finding

EXCLUDED = {"필수표시누락"}


def load_cases(path: Path) -> list[dict]:
    cases = []
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        c = json.loads(line)
        assert c["label"] in ("위반", "준수"), f"{path}:{n} label"
        assert (c["label"] == "준수") == (not c["expected"]), f"{c['id']}: 준수 문구는 expected가 비어야 함"
        for e in c["expected"]:
            assert e["category"] in CATEGORIES, f"{c['id']}: 모르는 범주 {e['category']}"
            i = c["text"].find(e["span"])
            assert i >= 0, f"{c['id']}: span '{e['span']}'이 문구에 없음"
            e["start"], e["end"] = i, i + len(e["span"])
        cases.append(c)
    ids = [c["id"] for c in cases]
    assert len(ids) == len(set(ids)), "중복 id"
    return cases


def _overlap(p: Finding, e: dict) -> bool:
    return p.start is not None and p.start < e["end"] and e["start"] < p.end


def score_case(case: dict, preds: list[Finding]) -> dict:
    preds = [p for p in preds if p.category not in EXCLUDED]
    exp = case["expected"]
    strict = [[_overlap(p, e) and p.category == e["category"] for e in exp] for p in preds]
    loose = [[_overlap(p, e) for e in exp] for p in preds]
    return {
        "id": case["id"], "label": case["label"], "level": case["level"],
        "detected": bool(preds),
        "n_pred": len(preds),
        "pred_correct": sum(any(row) for row in strict),
        "n_exp": len(exp),
        "exp_found": sum(any(strict[i][j] for i in range(len(preds))) for j in range(len(exp))),
        "exp_found_loose": sum(any(loose[i][j] for i in range(len(preds))) for j in range(len(exp))),
        "missed": [{"category": e["category"], "span": e["span"]}
                   for j, e in enumerate(exp) if not any(strict[i][j] for i in range(len(preds)))],
        "false_alarms": [{"category": p.category, "span": p.span, "type": p.type,
                          "located": p.start is not None}
                         for i, p in enumerate(preds) if not any(strict[i])],
        "per_category": [{"category": e["category"],
                          "found": any(strict[i][j] for i in range(len(preds)))} for j, e in enumerate(exp)],
        "pred_categories": [{"category": p.category, "correct": any(strict[i])} for i, p in enumerate(preds)],
    }


def _ratio(a: int, b: int) -> float | None:
    return round(a / b, 3) if b else None


def summarize(scores: list[dict]) -> dict:
    viol = [s for s in scores if s["label"] == "위반"]
    comp = [s for s in scores if s["label"] == "준수"]
    tp_case = sum(s["detected"] for s in viol)
    fp_case = sum(s["detected"] for s in comp)
    n_pred = sum(s["n_pred"] for s in scores)
    pred_ok = sum(s["pred_correct"] for s in scores)
    n_exp = sum(s["n_exp"] for s in scores)
    found = sum(s["exp_found"] for s in scores)
    precision, recall = _ratio(pred_ok, n_pred), _ratio(found, n_exp)
    f1 = round(2 * precision * recall / (precision + recall), 3) if precision and recall else 0.0

    cat = defaultdict(lambda: {"expected": 0, "found": 0, "predicted": 0, "correct": 0})
    for s in scores:
        for e in s["per_category"]:
            cat[e["category"]]["expected"] += 1
            cat[e["category"]]["found"] += e["found"]
        for p in s["pred_categories"]:
            cat[p["category"]]["predicted"] += 1
            cat[p["category"]]["correct"] += p["correct"]
    by_cat = {k: {**v, "recall": _ratio(v["found"], v["expected"]), "precision": _ratio(v["correct"], v["predicted"])}
              for k, v in sorted(cat.items(), key=lambda kv: CATEGORIES.index(kv[0]))}

    by_level = {}
    for level in dict.fromkeys(s["level"] for s in scores):
        group = [s for s in scores if s["level"] == level]
        correct = sum((s["detected"] == (s["label"] == "위반")) for s in group)
        by_level[level] = {"cases": len(group), "case_accuracy": _ratio(correct, len(group))}

    return {
        "cases": len(scores),
        "case_recall": _ratio(tp_case, len(viol)),             # 위반 문구를 위반으로 잡은 비율
        "case_false_positive_rate": _ratio(fp_case, len(comp)),  # 준수 문구를 위반으로 잘못 잡은 비율
        "case_accuracy": _ratio(tp_case + len(comp) - fp_case, len(scores)),
        "finding_precision": precision,
        "finding_recall": recall,
        "finding_f1": f1,
        "finding_recall_loose": _ratio(sum(s["exp_found_loose"] for s in scores), n_exp),
        "by_category": by_cat,
        "by_level": by_level,
    }
