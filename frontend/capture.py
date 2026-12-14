"""휴대폰 기본 카메라 앱으로 찍어 올리는 버튼 (Streamlit 맞춤 부품).

웹페이지가 카메라를 직접 켜지 않고 <input type="file" capture="environment">로 기본 카메라 앱을 연다.
- 기본 카메라의 자동 초점·플래시·고해상도를 그대로 쓴다.
- 사진 파일을 받는 방식이라 HTTPS가 아니어도 동작한다.
- 찍은 사진은 휴대폰 안에서 긴 변 1600px JPEG로 줄여 보낸다 (5MB → 수백 KB).
카메라를 지원하지 않는 기기(PC 등)에서는 같은 버튼이 파일 선택 창을 연다.
"""

from __future__ import annotations

import base64

import streamlit as st

HTML = """
<label class="cam-btn">
  <input type="file" accept="image/*" capture="environment">
  <span>📷 사진 찍기</span>
</label>
<div class="status"></div>
"""

CSS = """
.cam-btn {
  display: flex; align-items: center; justify-content: center; width: 100%; box-sizing: border-box;
  padding: 16px; border-radius: 12px; cursor: pointer; font-size: 1.15rem; font-weight: 700;
  color: #fff; background: var(--st-primary-color); user-select: none;
}
.cam-btn:active { opacity: .8; }
.cam-btn input { display: none; }
.status { margin-top: 8px; font-size: .9rem; opacity: .75; min-height: 1.2em; }
"""

JS = """
export default function(component) {
  const { parentElement, setTriggerValue, data } = component;
  const input = parentElement.querySelector('input');
  const status = parentElement.querySelector('.status');
  const maxSide = (data && data.maxSide) || 1600;

  const send = (b64, name, mime) => setTriggerValue('photo', { data: b64, name: name, mime: mime });

  input.onchange = async () => {
    const file = input.files && input.files[0];
    input.value = '';  // 같은 사진을 다시 골라도 동작하게
    if (!file) return;
    status.textContent = '사진을 줄여서 올리는 중…';
    try {
      // 회전 정보(EXIF)를 반영해 그린 뒤 줄인다
      const bmp = await createImageBitmap(file, { imageOrientation: 'from-image' });
      const scale = Math.min(1, maxSide / Math.max(bmp.width, bmp.height));
      const canvas = document.createElement('canvas');
      canvas.width = Math.round(bmp.width * scale);
      canvas.height = Math.round(bmp.height * scale);
      canvas.getContext('2d').drawImage(bmp, 0, 0, canvas.width, canvas.height);
      const url = canvas.toDataURL('image/jpeg', 0.88);
      send(url.split(',')[1], 'photo.jpg', 'image/jpeg');
      status.textContent = '';
    } catch (e) {
      // 브라우저가 줄이기를 못 하면 원본을 그대로 보낸다 (서버에서 줄임)
      const reader = new FileReader();
      reader.onload = () => {
        send(String(reader.result).split(',')[1], file.name || 'photo', file.type || 'image/jpeg');
        status.textContent = '';
      };
      reader.onerror = () => { status.textContent = '사진을 읽지 못했어요. 다시 찍어 주세요.'; };
      reader.readAsDataURL(file);
    }
  };
}
"""

_component = st.components.v2.component("camera_app_capture", html=HTML, css=CSS, js=JS)


def camera_app_button(key: str, max_side: int = 1600) -> tuple[bytes, str, str] | None:
    """버튼을 그리고, 방금 찍은 사진이 있으면 (바이트, 파일 이름, MIME)를 돌려준다. 한 번만 돌려준다."""
    result = _component(key=key, data={"maxSide": max_side}, on_photo_change=lambda: None)
    photo = getattr(result, "photo", None)
    if not photo:
        return None
    return base64.b64decode(photo["data"]), photo.get("name", "photo.jpg"), photo.get("mime", "image/jpeg")
