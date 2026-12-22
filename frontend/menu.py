"""햄버거 버튼으로 여는 사이드바 메뉴. PC(768px 이상)는 왼쪽, 모바일은 오른쪽에서 열린다.

Streamlit 기본 사이드바를 그대로 쓰고 모양과 위치만 바꾼다. 화면(문구 심의·이미지 심의 등)은 매번 모두 그리고
고르지 않은 화면만 숨긴다: 그리지 않으면 Streamlit이 입력값(문구, 고친 글자, 올린 사진)을 지워서
다른 메뉴에 다녀오면 작업이 사라진다.
"""

from __future__ import annotations

import streamlit as st

ICON = ("url(\"data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24'%3E"
        "%3Cpath d='M4 6h16M4 12h16M4 18h16' stroke='black' stroke-width='2.2' stroke-linecap='round'/%3E%3C/svg%3E\")")
CLOSE = ICON.replace("M4 6h16M4 12h16M4 18h16", "M6 6l12 12M18 6L6 18")

CSS = """
<style>
  /* 버튼: 기본 화살표 대신 햄버거(열기)와 X(닫기) */
  [data-testid="stExpandSidebarButton"], [data-testid="stSidebarCollapseButton"] button {
    width: 44px; height: 44px; min-height: 44px; border-radius: 10px; color: inherit;
  }
  [data-testid="stExpandSidebarButton"] > *, [data-testid="stSidebarCollapseButton"] button > * {display: none;}
  [data-testid="stExpandSidebarButton"]::before, [data-testid="stSidebarCollapseButton"] button::before {
    content: ""; width: 26px; height: 26px; background: currentColor;
    -webkit-mask: ICON center / contain no-repeat; mask: ICON center / contain no-repeat;
  }
  [data-testid="stSidebarCollapseButton"] button::before {-webkit-mask-image: CLOSE; mask-image: CLOSE;}
  [data-testid="stSidebarCollapseButton"] {display: block !important; visibility: visible !important; opacity: 1 !important;}

  /* 메뉴 항목 */
  .st-key-tab [data-testid="stRadioGroup"] > div {width: 100%; gap: 4px;}
  .st-key-tab [data-testid="stRadioOption"] {
    width: 100%; min-height: 48px; margin: 0; padding: 10px 14px; border-radius: 10px;
    display: flex; align-items: center; cursor: pointer;
  }
  .st-key-tab [data-testid="stRadioOption"] > div > div:not([data-testid="stMarkdownContainer"]) {display: none;} /* 동그라미 */
  .st-key-tab [data-testid="stRadioOption"]:hover {background: rgba(128,128,128,.14);}
  .st-key-tab [data-testid="stRadioOption"]:has(input:checked) {background: rgba(255,75,75,.16);}
  .st-key-tab [data-testid="stRadioOption"]:has(input:checked) p {font-weight: 700;}
  .st-key-tab [data-testid="stRadioOption"]:has(input:focus-visible) {outline: 1px solid rgba(255,75,75,.6);}
  .st-key-tab [data-testid="stRadioOption"] p {font-size: 1.05rem;}
  /* 보이지 않는 칸(스타일·스크립트)이 간격을 차지하지 않게 */
  .st-key-menu_closer, [data-testid="stSidebar"] [data-testid="stElementContainer"]:has(style) {position: absolute;}
  [data-testid="stSidebar"] hr {margin: .5rem 0;}

  @keyframes menu-in {from {transform: translateX(100%);}}
  @media (max-width: 767.98px) {
    /* 햄버거를 오른쪽 끝으로 */
    [data-testid="stToolbar"] > div > div:has([data-testid="stExpandSidebarButton"]) {order: 9; margin-left: auto;}
    /* 사이드바를 오른쪽에서 열리게 */
    [data-testid="stSidebar"] {
      position: fixed !important; top: 0; right: 0; left: auto; height: 100dvh !important;
      width: min(300px, 86vw) !important; min-width: 0 !important; max-width: none !important;
      transform: none !important; transition: none !important; animation: menu-in .2s ease-out;
    }
    [data-testid="stSidebar"][data-collapsed="true"] {display: none;}  /* 밀어서 숨기면 처음 열 때 화면을 가로질러 지나간다 */
    [data-testid="stSidebarResizeHandle"] {display: none;}
  }
  @media (prefers-reduced-motion: reduce) {[data-testid="stSidebar"] {animation: none !important;}}
</style>
""".replace("ICON", ICON).replace("CLOSE", CLOSE)

# 모바일에서는 메뉴를 고르면 사이드바를 닫는다 (화면을 가리므로). PC에서는 열어 둔다.
JS = r"""
export default function() {
  const label = () => {
    document.querySelector('[data-testid="stExpandSidebarButton"]')?.setAttribute('aria-label', '메뉴 열기');
    document.querySelector('[data-testid="stSidebarCollapseButton"] button')?.setAttribute('aria-label', '메뉴 닫기');
  };
  label();
  const observer = new MutationObserver(label);
  observer.observe(document.body, { subtree: true, childList: true });
  // 라디오가 이벤트를 위로 보내지 않을 수 있어 캡처 단계(true)에서 받는다
  const onClick = (ev) => {
    if (!ev.target.closest?.('.st-key-tab [data-testid="stRadioOption"]') || !matchMedia('(max-width: 767.98px)').matches) return;
    clearTimeout(window.__menuClose);
    window.__menuClose = setTimeout(() => document.querySelector('[data-testid="stSidebarCollapseButton"] button')?.click(), 150);
  };
  document.addEventListener('click', onClick, true);
  return () => { observer.disconnect(); document.removeEventListener('click', onClick, true); };
}
"""
_closer = st.components.v2.component("sidebar_menu_closer", js=JS, isolate_styles=False)


def page_menu(pages: dict[str, str]) -> str:
    """사이드바 안에서 부른다. pages = {이름표: 화면 키}. 고른 이름표를 돌려주고 나머지 화면은 숨긴다.

    고른 메뉴는 주소(?tab=)에도 기억한다: 카메라 앱에서 돌아와 다시 연결되거나 페이지가 새로 열려도 같은 화면.
    """
    picked = st.radio("메뉴", list(pages), key="tab", bind="query-params", label_visibility="collapsed", width="stretch")
    _closer(key="menu_closer")
    hidden = ", ".join(f".st-key-page_{key}" for name, key in pages.items() if name != picked)
    st.markdown(CSS + f"<style>{hidden} {{display: none !important;}}</style>", unsafe_allow_html=True)
    return picked


def page(key: str):
    """화면 하나를 담는 칸."""
    return st.container(key=f"page_{key}")
