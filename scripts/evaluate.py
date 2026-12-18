"""평가 세트로 판정 엔진(규칙만 / LLM만 / LLM+규칙)을 채점하고 보고서를 만든다.

실행:
  python scripts/evaluate.py              # 설정된 LLM으로 세 엔진 모두 (cases + holdout)
  python scripts/evaluate.py --offline    # 규칙만 (API 호출 없음)
  python scripts/evaluate.py --no-cache   # LLM 응답 캐시를 쓰지 않고 다시 호출

결과: reports/eval-<세트>-<프롬프트>-<시각>.{json,md}, reports/latest-<세트>.{json,md}
LLM 응답은 .eval_cache/에 캐시되어, 채점 기준만 바꿀 때는 다시 호출하지 않는다.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from review.config import Settings, load_settings  # noqa: E402
from review.evaluation import load_cases, score_case, summarize  # noqa: E402
from review.judge import PROMPT_VERSION, Reviewer, findings_from_json, merge, rule_hints  # noqa: E402

ENGINE_NAMES = {"rules": "규칙만", "llm": "LLM만", "hybrid": "LLM + 규칙",
                "photo": "사진 → 판정", "gold": "정답 글자 → 판정"}  # 뒤의 둘은 사진 평가 (evaluate_photos.py)


def run_case(reviewer: Reviewer, case: dict, cache_dir: Path | None) -> dict:
    text = case["text"]
    hints, _ = rule_hints(text)
    out = {"rules": hints}
    if reviewer.llm is None:
        return {"preds": out, "error": None}

    for attempt in range(4):  # 임베딩 API도 가끔 연결이 끊긴다
        try:
            ctx = reviewer.retrieve(text, hints)
            break
        except Exception:
            if attempt == 3:
                raise
            time.sleep(2 ** attempt * 3)
    cache = cache_dir / f"{hashlib.sha1(text.encode()).hexdigest()}.json" if cache_dir else None
    data, error = None, None
    if cache and cache.exists():
        data = json.loads(cache.read_text(encoding="utf-8"))
    else:
        for attempt in range(4):
            try:
                data = reviewer.llm_raw(text, ctx)
                break
            except Exception as e:  # 429 등은 잠시 쉬었다 다시
                error = f"{type(e).__name__}: {str(e)[:120]}"
                time.sleep(2 ** attempt * 3)
        if data is not None and cache:
            cache.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    if data is None:
        out["llm"], out["hybrid"] = [], hints  # LLM이 끝내 실패하면 LLM만은 0건, 혼합은 규칙 결과
        return {"preds": out, "error": error}
    llm_found = findings_from_json(text, data, {c["id"] for c in ctx})
    out["llm"], out["hybrid"] = llm_found, merge(llm_found, hints, [], text)
    return {"preds": out, "error": None}


def pct(x) -> str:
    return "–" if x is None else f"{x * 100:.0f}%"


def to_markdown(report: dict) -> str:
    eng = list(report["engines"])
    L = [f"# 판정 엔진 평가 보고서",
         "",
         f"- 실행: {report['run_at']} · 모델: {report['model']} · 임베딩: {report['embedding']}",
         f"- 평가 세트: {report['dataset']} ({report['n_cases']}건: 위반 {report['n_violation']}, 준수 {report['n_compliant']})",
         f"- LLM 호출 실패: {report['llm_errors']}건",
         "- 평가 세트는 초안입니다. 실제 상품설명서 문구를 고친 샘플로 늘려야 수치가 의미를 가집니다.",
         "",
         "## 요약",
         "",
         "| 지표 | " + " | ".join(ENGINE_NAMES[e] for e in eng) + " |",
         "|---|" + "---|" * len(eng)]
    rows = [("위반 문구 탐지율", "case_recall"), ("준수 문구 오탐률 (낮을수록 좋음)", "case_false_positive_rate"),
            ("문구 단위 정확도", "case_accuracy"), ("지적 정밀도", "finding_precision"),
            ("지적 재현율", "finding_recall"), ("지적 F1", "finding_f1"),
            ("지적 재현율 (범주 무시, 위치만)", "finding_recall_loose")]
    for label, key in rows:
        vals = [pct(report["engines"][e]["summary"][key]) if key != "finding_f1"
                else f"{report['engines'][e]['summary'][key]:.2f}" for e in eng]
        L.append(f"| {label} | " + " | ".join(vals) + " |")

    L += ["", "## 범주별 재현율 (정답 수)", "",
          "| 범주 | 정답 수 | " + " | ".join(ENGINE_NAMES[e] for e in eng) + " |", "|---|---|" + "---|" * len(eng)]
    cats = report["engines"][eng[0]]["summary"]["by_category"]
    all_cats = list(dict.fromkeys([c for e in eng for c in report["engines"][e]["summary"]["by_category"]]))
    for c in all_cats:
        n = cats.get(c, {}).get("expected", 0)
        if not n:
            continue
        L.append(f"| {c} | {n} | " + " | ".join(
            pct(report["engines"][e]["summary"]["by_category"].get(c, {}).get("recall")) for e in eng) + " |")

    L += ["", "## 난이도별 문구 정확도", "",
          "| 난이도 | 건수 | " + " | ".join(ENGINE_NAMES[e] for e in eng) + " |", "|---|---|" + "---|" * len(eng)]
    for lv, v in report["engines"][eng[0]]["summary"]["by_level"].items():
        L.append(f"| {lv} | {v['cases']} | " + " | ".join(
            pct(report["engines"][e]["summary"]["by_level"][lv]["case_accuracy"]) for e in eng) + " |")

    for e in eng:
        sc = report["engines"][e]["scores"]
        L += ["", f"## 오류 목록 — {ENGINE_NAMES[e]}", "", "**놓친 지적**", ""]
        missed = [(s["id"], m) for s in sc for m in s["missed"]]
        L += [f"- {i} · {m['category']} · “{m['span']}”" for i, m in missed] or ["- 없음"]
        L += ["", "**잘못된 지적** (범주가 다르거나 정답에 없는 구간)", ""]
        fa = [(s["id"], f) for s in sc for f in s["false_alarms"]]
        L += [f"- {i} · {f['category']} · “{f['span']}”" + ("" if f["located"] else " (원문에서 위치 못 찾음)")
              for i, f in fa] or ["- 없음"]
    return "\n".join(L) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cases", nargs="+", default=[str(ROOT / "data" / "eval" / "cases.jsonl"),
                                                  str(ROOT / "data" / "eval" / "holdout.jsonl")])
    ap.add_argument("--offline", action="store_true", help="LLM 없이 규칙만 평가")
    ap.add_argument("--no-cache", action="store_true")
    ap.add_argument("--workers", type=int, default=3)
    args = ap.parse_args()

    settings = Settings("offline", None, None, None, None, None) if args.offline else load_settings()
    reviewer = Reviewer(settings)
    cache_dir = None
    if reviewer.llm is not None and not args.no_cache:
        cache_dir = ROOT / ".eval_cache" / f"{settings.chat_model}-{PROMPT_VERSION}".replace("/", "_")
        cache_dir.mkdir(parents=True, exist_ok=True)
    for path in args.cases:
        evaluate_set(reviewer, settings, Path(path), cache_dir, args.workers)


def evaluate_set(reviewer: Reviewer, settings: Settings, path: Path, cache_dir: Path | None, workers: int) -> None:
    cases = load_cases(path)
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=workers) as pool:
        runs = list(pool.map(lambda c: run_case(reviewer, c, cache_dir), cases))
    engines = ["rules"] + (["llm", "hybrid"] if reviewer.llm is not None else [])

    report = {
        "run_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "model": settings.chat_model or "없음 (규칙만)",
        "embedding": reviewer.index.embedding_name,
        "prompt_version": PROMPT_VERSION,
        "dataset": path.resolve().relative_to(ROOT).as_posix() if path.resolve().is_relative_to(ROOT) else str(path),
        "n_cases": len(cases),
        "n_violation": sum(c["label"] == "위반" for c in cases),
        "n_compliant": sum(c["label"] == "준수" for c in cases),
        "llm_errors": sum(r["error"] is not None for r in runs),
        "seconds": round(time.time() - t0, 1),
        "engines": {},
    }
    for e in engines:
        scores = [score_case(c, r["preds"][e]) for c, r in zip(cases, runs)]
        report["engines"][e] = {"summary": summarize(scores), "scores": scores}

    out_dir = ROOT / "reports"
    out_dir.mkdir(exist_ok=True)
    name = f"eval-{path.stem}-{PROMPT_VERSION}-{datetime.now().strftime('%Y%m%d-%H%M')}"
    (out_dir / f"{name}.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / f"{name}.md").write_text(to_markdown(report), encoding="utf-8")
    shutil.copy(out_dir / f"{name}.json", out_dir / f"latest-{path.stem}.json")
    shutil.copy(out_dir / f"{name}.md", out_dir / f"latest-{path.stem}.md")

    print(f"[{path.stem}] {len(cases)}건, {report['seconds']}초, LLM 실패 {report['llm_errors']}건, 프롬프트 {PROMPT_VERSION}")
    for e in engines:
        sm = report["engines"][e]["summary"]
        print(f"  {ENGINE_NAMES[e]:<8} 위반탐지 {pct(sm['case_recall'])}  준수오탐 {pct(sm['case_false_positive_rate'])}  "
              f"지적 P {pct(sm['finding_precision'])} R {pct(sm['finding_recall'])} F1 {sm['finding_f1']:.2f}")
    print(f"  보고서: reports/{name}.md")


if __name__ == "__main__":
    main()
