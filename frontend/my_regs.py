"""규정 문서 화면의 '내가 넣은 규정': 넣기·고치기·지우기와 브라우저 저장.

규정은 이 브라우저(localStorage)에만 저장한다. 서버 파일로 저장하면 공개 시연 앱에서 접속한 사람 모두에게
섞이고, Streamlit Cloud에서는 앱이 다시 켜질 때 지워진다.
"""

from __future__ import annotations

import json

import streamlit as st

import ui
from review import custom

ss = st.session_state

# 처음 열면(items가 null) 브라우저에 저장된 규정을 서버로 보내고, 그 뒤로는 바뀔 때마다 브라우저에 저장한다.
# 저장된 것이 없으면 아무것도 보내지 않는다 (사진을 올리는 중에 화면을 다시 그리지 않게).
JS = """
export default function ({ data, setTriggerValue }) {
  const KEY = 'adreview.myregs.v1';
  try {
    if (data.items === null) {
      const saved = localStorage.getItem(KEY);
      if (saved && saved !== '[]') setTriggerValue('loaded', saved);
    } else {
      localStorage.setItem(KEY, JSON.stringify(data.items));
    }
  } catch (e) { /* 저장을 막아 둔 브라우저: 이번 접속 동안만 쓴다 */ }
}
"""
_store = st.components.v2.component("my_regs_store", js=JS, isolate_styles=False)


def _on_loaded() -> None:
    if ss.get("my_regs") is not None:
        return
    try:
        items = json.loads(ss.my_regs_store.loaded)
    except (TypeError, ValueError, AttributeError):
        items = []
    ss.my_regs = _plain(custom.clean(items))


def _plain(clauses: list[dict]) -> list[dict]:
    return [{"title": c["title"], "text": c["text"]} for c in clauses]


def sync() -> list[dict]:
    """브라우저 저장과 맞추고, 지금 쓸 규정을 돌려준다. 화면을 그릴 때마다 한 번 부른다."""
    ss.setdefault("my_regs", None)
    _store(key="my_regs_store", data={"items": ss.my_regs}, on_loaded_change=_on_loaded)
    return list(ss.my_regs or [])


def _save() -> None:
    items, i = list(ss.my_regs or []), ss.get("reg_edit")
    title, text = ss.reg_title.strip(), ss.reg_text.strip()
    ss.reg_msg = None
    if len(text) < 5:
        ss.reg_msg = ("error", "규정 내용을 5자 이상 적어 주세요.")
        return
    if any(it["text"] == text for j, it in enumerate(items) if j != i):
        ss.reg_msg = ("error", "같은 내용의 규정이 이미 있어요.")
        return
    new = {"title": title, "text": text}
    if i is not None and i < len(items):
        items[i] = new
        ss.reg_msg = ("success", "고친 내용을 저장했어요. 다음 심의부터 쓰입니다.")
    else:
        items.append(new)
        ss.reg_msg = ("success", "규정을 넣었어요. 다음 심의부터 근거로 쓰입니다.")
    ss.my_regs = _plain(custom.clean(items))
    _clear()


def _clear() -> None:
    ss.reg_title = ss.reg_text = ""
    ss.reg_edit = None


def _cancel() -> None:
    _clear()
    ss.reg_msg = None


def _start_edit(i: int) -> None:
    ss.reg_edit, ss.reg_msg = i, None
    ss.reg_title, ss.reg_text = ss.my_regs[i]["title"], ss.my_regs[i]["text"]


def _delete(i: int) -> None:
    ss.my_regs = [it for j, it in enumerate(ss.my_regs) if j != i]
    _clear()
    ss.reg_msg = ("success", "규정을 지웠어요.")


def section(can_judge: bool) -> None:
    """규정 문서 화면 위쪽의 '내가 넣은 규정'."""
    items, editing = list(ss.my_regs or []), ss.get("reg_edit")
    ui.heading("내가 넣은 규정", f"{len(items)}개")
    st.caption("심의할 때 아래 기본 규정과 함께 근거로 씁니다. 이 브라우저에만 저장되고 다른 사람에게는 보이지 않습니다. "
               "심의할 때 AI 서비스로 전송되니, 공개하면 안 되는 사내 규정은 넣지 마세요.")
    if not can_judge:
        st.warning("지금은 AI 판정이 꺼져 있어, 직접 넣은 규정이 심의에 쓰이지 않아요.")

    for i, c in enumerate(custom.clean(items)):
        with st.container(border=True, key=f"my_reg_{i}"):
            ui.show(f'<b>{ui.esc(c["title"])}</b><br>{ui.esc(c["text"]).replace(chr(10), "<br>")}')
            row = st.container(horizontal=True, gap="small")
            row.button("고치기", key=f"reg_edit_{i}", on_click=_start_edit, args=(i,))
            row.button("지우기", key=f"reg_del_{i}", on_click=_delete, args=(i,))

    if msg := ss.get("reg_msg"):
        (st.error if msg[0] == "error" else st.success)(msg[1])
    if editing is None and len(items) >= custom.MAX_ITEMS:
        st.info(f"규정은 {custom.MAX_ITEMS}개까지 넣을 수 있어요. 새로 넣으려면 하나를 지워 주세요.")
        return
    with st.form("reg_form", enter_to_submit=False):
        ui.heading("규정 고치기" if editing is not None else "새 규정 넣기")
        st.text_input("제목 (비워 두면 내용 앞부분을 씁니다)", key="reg_title", max_chars=custom.MAX_TITLE,
                      placeholder="예: 이모지 사용 금지")
        st.text_area("규정 내용", key="reg_text", max_chars=custom.MAX_TEXT, height="content",
                     placeholder="예: 광고 문구에는 ‘대박’, ‘꿀’ 같은 속어를 쓰지 않는다.")
        row = st.container(horizontal=True, gap="small")
        row.form_submit_button("고친 내용 저장" if editing is not None else "규정 넣기", type="primary", on_click=_save)
        if editing is not None:
            row.form_submit_button("취소", on_click=_cancel)
