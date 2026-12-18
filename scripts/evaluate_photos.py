"""사진 평가 세트 채점: 글자를 얼마나 맞게 읽는지, 사진으로 판정했을 때 얼마나 맞히는지.

실행:
  python scripts/evaluate_photos.py                          # data/eval/photo (직접 찍은 사진)
  python scripts/evaluate_photos.py --set data/eval/photo_synth   # 합성 사진 (흐름 확인용)

두 가지를 나란히 채점한다.
  photo : 사진 → 글자 읽기 → 판정 (실제 앱 흐름, 글자를 고치지 않고 전부 포함)
  gold  : 정답 글자를 그대로 넣고 판정 (글자 읽기 손실이 없을 때)
둘의 차이가 '글자 읽기 때문에 잃는 점수'다. 작은 글씨 지적은 글자 크기를 알아야 해서 사진에서만 나올 수 있다.

결과: reports/eval-<세트>-<프롬프트>-<시각>.{json,md}, reports/latest-<세트>.{json,md}
글자 읽기·판정 결과는 .eval_cache/photo/에 캐시된다 (사진·모델·프롬프트가 같으면 다시 호출하지 않음).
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
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]

from evaluate import ENGINE_NAMES, pct, to_markdown  # noqa: E402
from review.config import load_settings  # noqa: E402
from review.evaluation import score_case, summarize  # noqa: E402
from review.judge import PROMPT_VERSION, Reviewer  # noqa: E402
from review.photo_eval import char_accuracy, load_photo_cases, relocate  # noqa: E402
from review.vision import judge_blocks, prepare_image, read_blocks  # noqa: E402

MIME = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp"}
KEEP = ("span", "category", "type", "risk", "source")
# 판정 결과 캐시는 규칙·판정 코드가 바뀌면 무효 (글자 읽기 캐시는 사진·모델만 같으면 재사용)
CODE_TAG = hashlib.sha1(b"".join((ROOT / "review" / f).read_bytes() for f in
                                ("rules.py", "judge.py", "vision.py", "factcheck.py", "checklist.py"))).hexdigest()[:8]


def _retry(fn, *args):
    for attempt in range(4):  # 429·연결 끊김은 잠시 쉬었다 다시
        try:
            return fn(*args)
        except Exception:
            if attempt == 3:
                raise
            time.sleep(2 ** attempt * 4)


def _cached(path: Path, make):
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    data = make()
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return data


def run_case(reviewer: Reviewer, folder: Path, case: dict, cache: Path) -> dict:
    s = reviewer.settings
    raw = (folder / "images" / case["file"]).read_bytes()
    image, mime = prepare_image(raw, MIME.get(Path(case["file"]).suffix.lower(), "image/jpeg"))
    h = hashlib.sha1(image).hexdigest()[:16]
    out = {"id": case["id"], "error": None}
    try:
        read = _cached(cache / f"read-{h}-{s.vision_model}.json".replace("/", "_"),
                       lambda: dict(zip(("blocks", "how"), _retry(read_blocks, image, mime, s))))
        blocks = [{**b, "include": True} for b in read["blocks"]]
        out["read_text"] = "\n".join(str(b["text"]).strip() for b in blocks)

        def judge():
            res = _retry(judge_blocks, reviewer, image, blocks, read["how"])
            return {"engine": res["engine"], "findings": [{k: f[k] for k in KEEP} for f in res["findings"]]}
        photo = _cached(cache / f"judge-{h}-{s.chat_model}-{PROMPT_VERSION}-{CODE_TAG}.json".replace("/", "_"), judge)
        out["photo"] = photo["findings"]
        out["photo_engine"] = photo["engine"]
    except Exception as e:
        out["error"] = f"{type(e).__name__}: {str(e)[:160]}"
        out["read_text"], out["photo"] = "", []

    th = hashlib.sha1(case["text"].encode()).hexdigest()[:16]

    def gold():
        res = _retry(reviewer.review, case["text"])
        return {"findings": [{k: f[k] for k in KEEP} for f in res["findings"]]}
    out["gold"] = _cached(cache / f"text-{th}-{s.chat_model}-{PROMPT_VERSION}-{CODE_TAG}.json".replace("/", "_"), gold)["findings"]
    return out


def ocr_markdown(report: dict) -> str:
    o = report["ocr"]
    L = ["", "## 글자 읽기", "",
         f"- 평균 글자 정확도: **{pct(o['mean'])}** (띄어쓰기·줄바꿈 무시, 정답 글자 대비 고쳐야 하는 글자 수로 계산)",
         f"- 글자 읽기 실패: {o['failed']}건", "",
         "| 사진 | 출처 | 글자 정확도 | 실패 |", "|---|---|---|---|"]
    L += [f"| {c['id']} | {c['source']} | {pct(c['acc'])} | {c['error'] or ''} |" for c in o["cases"]]
    L += ["", "## 출처별 평균 글자 정확도", "", "| 출처 | 사진 수 | 글자 정확도 |", "|---|---|---|"]
    L += [f"| {k} | {v['n']} | {pct(v['mean'])} |" for k, v in o["by_source"].items()]
    return "\n".join(L) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", default=str(ROOT / "data" / "eval" / "photo"))
    ap.add_argument("--workers", type=int, default=2)
    args = ap.parse_args()

    folder = Path(args.set).resolve()
    settings = load_settings()
    if not settings.vision_model:
        sys.exit("사진 평가에는 글자를 읽는 Vision LLM이 필요해요. GEMINI_API_KEY 또는 OPENAI_API_KEY를 설정하세요.")
    cases = load_photo_cases(folder)
    if not cases:
        sys.exit(f"{folder / 'labels.jsonl'}에 정답이 없어요. 정답 만들기 화면(frontend/label_photos.py)으로 먼저 만들어 주세요.")

    reviewer = Reviewer(settings)
    cache = ROOT / ".eval_cache" / "photo"
    cache.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        runs = list(pool.map(lambda c: run_case(reviewer, folder, c, cache), cases))

    stem = folder.name
    ocr_cases = [{"id": c["id"], "source": c.get("source", "기타"), "error": r["error"],
                  "acc": round(char_accuracy(c["text"], r["read_text"]), 3)} for c, r in zip(cases, runs)]
    by_source: dict[str, list[float]] = {}
    for o in ocr_cases:
        by_source.setdefault(o["source"], []).append(o["acc"])
    report = {
        "run_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "model": settings.chat_model, "vision_model": settings.vision_model,
        "embedding": reviewer.index.embedding_name, "prompt_version": PROMPT_VERSION,
        "kind": "photo",
        "dataset": folder.relative_to(ROOT).as_posix() if folder.is_relative_to(ROOT) else str(folder),
        "n_cases": len(cases),
        "n_violation": sum(c["label"] == "위반" for c in cases),
        "n_compliant": sum(c["label"] == "준수" for c in cases),
        "llm_errors": sum(r["error"] is not None for r in runs),
        "seconds": round(time.time() - t0, 1),
        "ocr": {"mean": round(sum(o["acc"] for o in ocr_cases) / len(ocr_cases), 3),
                "failed": sum(o["error"] is not None for o in ocr_cases), "cases": ocr_cases,
                "by_source": {k: {"n": len(v), "mean": round(sum(v) / len(v), 3)} for k, v in by_source.items()}},
        "engines": {},
    }
    for e in ("photo", "gold"):
        scores = [score_case(c, relocate(r[e], c["text"])) for c, r in zip(cases, runs)]
        report["engines"][e] = {"summary": summarize(scores), "scores": scores}

    out_dir = ROOT / "reports"
    out_dir.mkdir(exist_ok=True)
    name = f"eval-{stem}-{PROMPT_VERSION}-{datetime.now().strftime('%Y%m%d-%H%M')}"
    (out_dir / f"{name}.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    md = to_markdown(report).replace("# 판정 엔진 평가 보고서", "# 사진 평가 보고서", 1)
    (out_dir / f"{name}.md").write_text(md + ocr_markdown(report), encoding="utf-8")
    shutil.copy(out_dir / f"{name}.json", out_dir / f"latest-{stem}.json")
    shutil.copy(out_dir / f"{name}.md", out_dir / f"latest-{stem}.md")

    print(f"[{stem}] 사진 {len(cases)}장, {report['seconds']}초, 실패 {report['llm_errors']}건, 프롬프트 {PROMPT_VERSION}")
    print(f"  글자 정확도 평균 {pct(report['ocr']['mean'])}")
    for e in ("photo", "gold"):
        sm = report["engines"][e]["summary"]
        print(f"  {ENGINE_NAMES[e]:<14} 위반탐지 {pct(sm['case_recall'])}  준수오탐 {pct(sm['case_false_positive_rate'])}  "
              f"지적 P {pct(sm['finding_precision'])} R {pct(sm['finding_recall'])} F1 {sm['finding_f1']:.2f}")
    print(f"  보고서: reports/{name}.md")


if __name__ == "__main__":
    main()
