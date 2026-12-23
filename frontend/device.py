"""접속한 기기가 휴대폰인지 PC인지 구분한다."""

from __future__ import annotations

import re

import streamlit as st


def is_phone(user_agent: str | None = None) -> bool:
    """휴대폰·태블릿으로 접속했는지. 창 너비가 아니라 브라우저가 알려 주는 기기 이름으로 본다.

    기기 이름을 알 수 없으면 휴대폰으로 본다 (촬영 버튼이 휴대폰에서 사라지는 것보다 PC에 남는 편이 낫다).
    휴대폰에서 '데스크톱 사이트 보기'를 켜면 PC로 보이고, 이때는 파일 올리기를 쓰면 된다.
    """
    ua = st.context.headers.get("User-Agent") if user_agent is None else user_agent
    return not ua or bool(re.search(r"Android|iPhone|iPad|iPod|Mobile", ua))
