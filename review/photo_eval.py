"""사진 평가 세트: 불러오기와 채점 보조.

사진 판정은 '사진에서 읽은 글자' 위에서 구간을 가리키는데, 정답은 '실제 광고 글자' 위에 달려 있다.
읽은 글자가 한두 자 다르거나 띄어쓰기가 달라도 같은 표현을 가리키면 맞은 것으로 쳐야 하므로,
지적 구간을 정답 글자 위의 위치로 옮긴 뒤(relocate) 문구 세트와 같은 채점(score_case)을 쓴다.

폴더 구조 (data/eval/photo/README.md 참고):
  <세트 폴더>/labels.jsonl   한 줄에 사진 하나의 정답
  <세트 폴더>/images/<파일>   줄여서 저장한 사진 (위치 정보 등 사진 정보는 지워짐)
"""

from __future__ import annotations

import json
import re
from dataclasses import replace
from difflib import SequenceMatcher
from pathlib import Path

from review.evaluation import load_cases
from review.rules import Finding

SOURCES = ["전단·포스터", "배너·현수막", "앱 화면", "홈페이지", "기타", "합성"]
_SKIP = re.compile(r"\s")


def load_photo_cases(folder: Path) -> list[dict]:
    """labels.jsonl을 문구 세트와 같은 규칙으로 검사해 불러오고, 사진 파일이 있는지 확인한다."""
    path = folder / "labels.jsonl"
    if not path.exists() or not path.read_text(encoding="utf-8").strip():
        return []
    cases = load_cases(path)
    for c in cases:
        c.setdefault("level", "사진")
        assert (folder / "images" / c["file"]).exists(), f"{c['id']}: 사진 파일 {c['file']}이 없음"
    return cases


def _squeeze(text: str) -> tuple[str, list[int]]:
    """띄어쓰기·줄바꿈을 뺀 글자와, 각 글자의 원래 위치."""
    keep = [(i, ch) for i, ch in enumerate(text) if not _SKIP.match(ch)]
    return "".join(ch for _, ch in keep), [i for i, _ in keep]


def char_accuracy(gold: str, read: str) -> float:
    """글자 정확도 = 1 - (고치는 데 필요한 글자 수 / 정답 글자 수). 띄어쓰기·줄바꿈은 무시한다."""
    g, _ = _squeeze(gold)
    r, _ = _squeeze(read)
    if not g:
        return 1.0 if not r else 0.0
    prev = list(range(len(r) + 1))  # 편집 거리 (글자 넣기·빼기·바꾸기)
    for i, gc in enumerate(g, 1):
        cur = [i] + [0] * len(r)
        for j, rc in enumerate(r, 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (gc != rc))
        prev = cur
    return max(0.0, 1 - prev[-1] / len(g))


def locate_fuzzy(gold: str, span: str, min_ratio: float = 0.6) -> tuple[int, int] | None:
    """정답 글자에서 span과 가장 비슷한 곳을 찾는다. 띄어쓰기는 무시하고, 겹치는 글자가 span의 60% 이상이어야 한다."""
    g, gpos = _squeeze(gold)
    s, _ = _squeeze(span)
    if not s or not g:
        return None
    i = g.find(s)
    if i >= 0:
        return gpos[i], gpos[i + len(s) - 1] + 1
    blocks = [b for b in SequenceMatcher(None, g, s, autojunk=False).get_matching_blocks() if b.size]
    if not blocks:
        return None
    # 가장 긴 일치 덩어리를 중심으로, 그 근처(span 길이 안쪽)의 덩어리만 모은다
    best = max(blocks, key=lambda b: b.size)
    near = [b for b in blocks if abs((b.a - b.b) - (best.a - best.b)) <= max(2, len(s) // 3)]
    if sum(b.size for b in near) < max(2, min_ratio * len(s)):
        return None
    a0, a1 = min(b.a for b in near), max(b.a + b.size for b in near)
    return gpos[a0], gpos[a1 - 1] + 1


def relocate(findings: list[dict | Finding], gold: str) -> list[Finding]:
    """판정 결과의 지적을 정답 글자 위의 위치로 옮긴다. 찾지 못하면 위치 없음(= 채점에서 잘못된 지적)."""
    out = []
    for f in findings:
        if isinstance(f, dict):
            f = Finding(span=f["span"], type=f.get("type", ""), risk=f.get("risk", ""), reason="",
                        clause_ids=[], suggestion="", category=f["category"], source=f.get("source", ""))
        pos = locate_fuzzy(gold, f.span) if f.span else None
        out.append(replace(f, start=pos[0] if pos else None, end=pos[1] if pos else None))
    return out


def save_labels(folder: Path, cases: list[dict]) -> None:
    """정답 목록을 labels.jsonl로 저장한다 (불러올 때 붙는 start·end는 빼고, id 순서로)."""
    rows = []
    for c in sorted(cases, key=lambda c: c["id"]):
        c = {k: v for k, v in c.items()}
        c["expected"] = [{"category": e["category"], "span": e["span"]} for e in c["expected"]]
        rows.append(json.dumps(c, ensure_ascii=False))
    (folder / "labels.jsonl").write_text("\n".join(rows) + ("\n" if rows else ""), encoding="utf-8")
