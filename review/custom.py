"""담당자가 화면에서 직접 넣은 규정.

서버에는 저장하지 않는다. 심의를 요청할 때마다 함께 받아 그 심의에만 근거로 쓴다
(공개 시연 앱에서 한 사람이 넣은 규정이 다른 사람의 심의에 섞이지 않게).
개수가 적어 검색하지 않고 모두 AI에게 보여 준다. 규칙 판정에는 쓰이지 않는다.
"""

from __future__ import annotations

SOURCE = "직접 넣은 규정"
MAX_ITEMS, MAX_TITLE, MAX_TEXT = 20, 60, 1000


def clean(items) -> list[dict]:
    """[{title, text}] → 조항 형식. 형식이 틀린 항목은 버리고, 개수와 길이를 제한한다."""
    out: list[dict] = []
    for it in items if isinstance(items, list) else []:
        if not isinstance(it, dict):
            continue
        text = str(it.get("text") or "").strip()[:MAX_TEXT]
        if not text:
            continue
        title = " ".join(str(it.get("title") or "").split())[:MAX_TITLE] or " ".join(text.split())[:20]
        out.append({"id": f"직접-{len(out) + 1:02d}", "source": SOURCE, "title": title, "text": text})
        if len(out) == MAX_ITEMS:
            break
    return out
