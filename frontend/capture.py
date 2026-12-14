"""휴대폰 기본 카메라 앱으로 찍어 올리는 버튼.

Streamlit 기본 파일 올리기(st.file_uploader)를 그대로 쓰고, 그 입력 칸에만
capture="environment" · accept="image/*"를 붙여 누르면 뒤 카메라 앱이 바로 열리게 한다.

- 사진은 Streamlit의 일반 업로드(HTTP)로 올라간다. 카메라 앱을 쓰는 동안 페이지가 백그라운드로 가서
  서버와의 실시간 연결이 끊겼다가 다시 붙어도 업로드가 사라지지 않는다.
  (처음 버전은 사진을 실시간 연결로 바로 보내서, 연결이 다시 붙기 전에 보내면 사진이 사라질 수 있었다.)
- 사진 파일을 받는 방식이라 HTTPS가 아니어도 된다.
- 큰 사진은 서버(review.vision.prepare_image)에서 회전 보정 후 1600px로 줄인다.
"""

from __future__ import annotations

import streamlit as st

# 앱 문서에 직접 붙는 스크립트(스타일 격리 끔): 지정한 업로더의 입력 칸 속성을 바꾸고,
# Streamlit이 화면을 다시 그려 속성이 지워지면 다시 붙인다.
JS = """
export default function(component) {
  const { data } = component;
  const sel = `.st-key-${data.key} input[type=file]`;
  const apply = () => {
    document.querySelectorAll(sel).forEach((input) => {
      if (input.getAttribute('capture') !== 'environment') input.setAttribute('capture', 'environment');
      if (input.getAttribute('accept') !== 'image/*') input.setAttribute('accept', 'image/*');
    });
  };
  apply();
  const observer = new MutationObserver(apply);
  observer.observe(document.body, { subtree: true, childList: true, attributes: true, attributeFilter: ['accept', 'capture'] });
  return () => observer.disconnect();
}
"""

_enhancer = st.components.v2.component("camera_capture_enhancer", js=JS, isolate_styles=False)

CSS = """
<style>
  .st-key-{key} [data-testid="stFileUploaderDropzone"] {{
    padding: 18px; justify-content: center; border-width: 2px;
  }}
  .st-key-{key} [data-testid="stFileUploaderDropzoneInstructions"] {{ display: none; }}
  .st-key-{key} [data-testid="stFileUploaderDropzone"] button {{
    width: 100%; min-height: 52px; font-size: 0;  /* 기본 'Upload' 글자 대신 아래 글자를 보인다 */
  }}
  .st-key-{key} [data-testid="stFileUploaderDropzone"] button > * {{ display: none; }}
  .st-key-{key} [data-testid="stFileUploaderDropzone"] button::after {{
    content: "📷 사진 찍기"; font-size: 1.15rem; font-weight: 700;
  }}
</style>
"""


def camera_uploader(key: str, types: list[str]):
    """카메라 앱이 바로 열리는 업로더. 찍은(고른) 사진의 UploadedFile 또는 None."""
    st.markdown(CSS.format(key=key), unsafe_allow_html=True)
    photo = st.file_uploader("📷 아래 버튼을 누르면 카메라가 열려요", type=types, key=key)
    _enhancer(key=f"{key}_enhancer", data={"key": key})
    return photo
