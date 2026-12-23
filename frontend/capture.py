"""휴대폰 기본 카메라 앱으로 찍어 올리는 버튼.

Streamlit 기본 파일 올리기(st.file_uploader)를 그대로 쓰고, 그 입력 칸에만
capture="environment" · accept="image/*"를 붙여 누르면 뒤 카메라 앱이 바로 열리게 한다.

- 카메라 앱을 쓰는 동안 페이지가 백그라운드로 가서 서버와의 실시간 연결이 끊긴다. 돌아온 직후에는
  다시 연결하는 중이라 업로더가 잠깐 비활성화되고, 그 순간 넘어온 사진은 버려진다
  (삼성 인터넷에서 실제로 확인됨: 버튼이 0.5초쯤 흐려졌다 돌아오고 사진은 안 올라감).
  그래서 사진을 브라우저에 잡아 두었다가 연결이 안정되면 업로더에 넘기고, 업로드가 시작되지 않으면 다시 넘긴다.
- 사진 파일을 받는 방식이라 HTTPS가 아니어도 된다.
- 큰 사진은 서버(review.vision.prepare_image)에서 회전 보정 후 1600px로 줄인다.
"""

from __future__ import annotations

import re

import streamlit as st

# 앱 문서에 직접 붙는 스크립트(스타일 격리 끔).
# 1) 지정한 업로더의 입력 칸에 capture·accept를 붙인다 (Streamlit이 다시 그려도 다시 붙인다).
# 2) 카메라 앱에서 돌아오는 순간에는 서버 연결이 끊겨 다시 붙는 중이라 업로더가 잠깐 비활성화되고,
#    그때 받은 사진은 버려진다. 그래서 사진을 브라우저에 잡아 두었다가, 페이지가 보이고 업로더가
#    1.2초 이상 계속 활성 상태일 때 다시 넘긴다. 업로드가 시작되지 않으면 3번까지 다시 넘긴다.
JS = r"""
export default function(component) {
  const { data, parentElement } = component;
  const key = data.key;
  const root = () => document.querySelector(`.st-key-${key}`);
  const input = () => document.querySelector(`.st-key-${key} input[type=file]`);
  const zone = () => document.querySelector(`.st-key-${key} [data-testid="stFileUploaderDropzone"]`);

  const apply = () => {
    const el = input();
    if (!el) return;
    if (el.getAttribute('capture') !== 'environment') el.setAttribute('capture', 'environment');
    if (el.getAttribute('accept') !== 'image/*') el.setAttribute('accept', 'image/*');
  };
  apply();
  const observer = new MutationObserver(apply);
  observer.observe(document.body, { subtree: true, childList: true, attributes: true, attributeFilter: ['accept', 'capture'] });

  const state = (window.__camCapture = window.__camCapture || {});
  const showStatus = (text) => {
    const r = root();
    if (!r) return;
    let el = r.querySelector('.cam-status');
    if (!el) {
      el = document.createElement('div');
      el.className = 'cam-status';
      el.style.cssText = 'margin-top:6px;font-size:.9rem;opacity:.8;';
      r.appendChild(el);
    }
    el.textContent = text || '';
  };
  const ready = () => {
    const z = zone(), el = input();
    return document.visibilityState === 'visible' && z && el && z.getAttribute('aria-disabled') !== 'true' && !el.disabled;
  };
  const busy = () => !!document.querySelector('[data-testid="stStatusWidgetRunningIcon"], [data-testid="stStatusWidgetRunningManIcon"], [data-testid="stSpinner"]');
  const started = () => {
    const r = root();
    // 파일이 붙었거나(stFileChip), 다음 단계로 넘어갔거나(업로더 사라짐), 서버가 일하는 중이거나,
    // 오류를 보여 주면 더 넘기지 않는다. 다시 넘기면 진행 중인 글자 읽기가 끊긴다.
    return !r || r.querySelector('[data-testid="stFileChip"]') || busy()
      || document.querySelector('.st-key-img_err, [data-testid="stException"]');
  };

  const deliver = (file, attempt) => {
    let okSince = null;
    const timer = setInterval(() => {
      if (!ready()) { okSince = null; showStatus('사진을 받았어요. 서버 연결을 기다리는 중…'); return; }
      okSince = okSince || Date.now();
      if (Date.now() - okSince < 1200) return;
      clearInterval(timer);
      const el = input();
      const dt = new DataTransfer();
      dt.items.add(file);
      el.files = dt.files;
      const ev = new Event('change', { bubbles: true });
      ev.__camDelivered = true;
      showStatus('사진을 올리는 중…');
      el.dispatchEvent(ev);
      setTimeout(() => {
        if (started()) { showStatus(''); return; }
        if (attempt < 3) deliver(file, attempt + 1);
        else showStatus('사진을 올리지 못했어요. 다시 찍거나 🖼️ 파일로 올려 주세요.');
      }, 6000);
    }, 200);
  };

  if (!state[key]) {
    state[key] = true;
    // 캡처 단계에서 먼저 받아, 원래 업로더에는 연결이 안정된 뒤에 넘긴다
    document.addEventListener('change', (ev) => {
      const el = ev.target;
      if (ev.__camDelivered || !el || !el.matches || !el.matches(`.st-key-${key} input[type=file]`)) return;
      const file = el.files && el.files[0];
      if (!file) return;
      ev.stopImmediatePropagation();
      ev.stopPropagation();
      showStatus('사진을 받았어요. 올릴 준비 중…');
      deliver(file, 1);
    }, true);
  }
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
  /* 파일 칩의 지우기 버튼은 빼고, 사진 고르기 버튼에만 적용 */
  .st-key-{key} [data-testid="stFileUploaderDropzone"] button:not([data-testid="stFileChips"] button) {{
    width: 100%; min-height: 52px; font-size: 0;  /* 기본 'Upload' 글자 대신 아래 글자를 보인다 */
  }}
  .st-key-{key} [data-testid="stFileUploaderDropzone"] button:not([data-testid="stFileChips"] button) > * {{ display: none; }}
  .st-key-{key} [data-testid="stFileUploaderDropzone"] button:not([data-testid="stFileChips"] button)::after {{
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


def is_phone(user_agent: str | None = None) -> bool:
    """휴대폰·태블릿으로 접속했는지. 창 너비가 아니라 브라우저가 알려 주는 기기 이름으로 본다.

    기기 이름을 알 수 없으면 휴대폰으로 본다 (촬영 버튼이 휴대폰에서 사라지는 것보다 PC에 남는 편이 낫다).
    휴대폰에서 '데스크톱 사이트 보기'를 켜면 PC로 보이고, 이때는 파일 올리기를 쓰면 된다.
    """
    ua = st.context.headers.get("User-Agent") if user_agent is None else user_agent
    return not ua or bool(re.search(r"Android|iPhone|iPad|iPod|Mobile", ua))
