"""학교축제 외부방문자 사전등록 앱 (Streamlit + 구글시트)"""
import html
import io
import re

import qrcode
import requests
import streamlit as st
from PIL import Image, ImageDraw, ImageFont

PURPOSES = ["축제 관람", "학생·교직원 가족", "학교 관계자", "초청 및 업무", "공연", "기타"]
TOKEN_RE = re.compile(r"[0-9a-f]{32}")

st.set_page_config(page_title="학교축제 방문자 사전등록", page_icon="🎫", layout="centered")

# 방문자의 휴대폰(브라우저 저장소)에 큐알 키를 보관해 앱을 다시 열어도 바로 보이게 합니다.
device_store = st.components.v2.component(
    "festival_device_store",
    js="""
    export default function ({ data, setStateValue }) {
      const KEY = "festival_pass";
      let value = "";
      try {
        if (data.op === "save") localStorage.setItem(KEY, data.token);
        if (data.op === "clear") localStorage.removeItem(KEY);
        value = localStorage.getItem(KEY) || "";
      } catch (e) {}
      if (value !== data.known) setStateValue("token", value);
    }
    """,
)


# ---------- 구글시트 통신 ----------
def secret(name: str) -> str:
    try:
        return str(st.secrets.get(name, "")).strip()
    except FileNotFoundError:
        return ""


def call_sheet(action: str, **data) -> dict:
    """Apps Script 웹 앱을 호출합니다. 실패하면 status 가 'error' 입니다."""
    try:
        res = requests.post(
            secret("APPS_SCRIPT_URL"),
            json={"key": secret("API_KEY"), "action": action, **data},
            timeout=40,
        )
        res.raise_for_status()
        return res.json()
    except (requests.RequestException, ValueError):
        return {"status": "error"}


def show_problem(status: str) -> None:
    if status == "unauthorized":
        st.error("앱 설정 오류입니다. Secrets의 API_KEY가 Apps Script의 키와 같은지 확인해 주세요. (담당자용)")
    else:
        st.error("지금 연결이 원활하지 않습니다. 잠시 후 다시 시도해 주세요.")


# ---------- 큐알코드 ----------
def pass_url(token: str) -> str:
    base = secret("APP_URL") or (st.context.url or "").split("?")[0].split("/~/")[0]
    return f"{base.rstrip('/')}/?pass={token}"


@st.cache_data(max_entries=500, show_spinner=False)
def make_qr_png(url: str, caption: str) -> bytes:
    qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=12, border=4)
    qr.add_data(url)
    qr.make(fit=True)
    code = qr.make_image(fill_color="black", back_color="white").convert("RGB")
    w, h = code.size
    image = Image.new("RGB", (w, h + 50), "white")
    image.paste(code, (0, 0))
    ImageDraw.Draw(image).text(
        (w / 2, h + 8), caption, fill="black", font=ImageFont.load_default(size=36), anchor="mm"
    )
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    return buf.getvalue()


# ---------- 화면 ----------
def keep_pass(data: dict) -> None:
    """본인이 등록하거나 찾은 큐알코드를 이 기기에 보관합니다."""
    st.session_state.my_token = data["token"]
    st.session_state.cleared = False
    st.session_state[f"pass_{data['token']}"] = data
    st.query_params["pass"] = data["token"]


def forget_pass() -> None:
    st.session_state.my_token = None
    st.session_state.cleared = True
    st.query_params.clear()


def leave_pass() -> None:
    st.query_params.clear()


def load_pass(token: str) -> dict:
    cache_key = f"pass_{token}"
    if cache_key in st.session_state:
        return {"status": "found", "pass": st.session_state[cache_key]}
    with st.spinner("등록 정보를 불러오는 중입니다"):
        result = call_sheet("get", token=token)
    if result["status"] == "found":
        st.session_state[cache_key] = result["pass"]
    return result


def pass_page(token: str, mine: bool) -> None:
    result = load_pass(token) if TOKEN_RE.fullmatch(token) else {"status": "not_found"}
    if result["status"] == "not_found":
        st.error("등록 정보를 찾을 수 없는 큐알코드입니다.")
        st.button("처음 화면으로", on_click=forget_pass if mine else leave_pass)
        return
    if result["status"] != "found":
        show_problem(result["status"])
        st.button("다시 불러오기")
        return

    data = result["pass"]
    notice = st.session_state.pop("notice", None)
    if notice:
        st.info(notice)
    st.success(f"등록이 {data['done']}된 방문자입니다." if data["done"] else "등록 정보가 있습니다.")

    png = make_qr_png(pass_url(token), data["id"])
    with st.container(horizontal_alignment="center"):
        st.image(png, width=300, alt="방문자 큐알코드")
        st.download_button(
            "큐알코드 이미지로 저장", png, file_name=f"festival_qr_{data['id']}.png",
            mime="image/png", type="primary", on_click="ignore",
        )

    rows = [
        ("등록번호", data["id"]), ("이름", data["name"]), ("학교", data["school"]),
        ("학번", data["student_id"] or "-"), ("연락처", data["phone"]),
        ("방문 목적", data["purpose"]), ("등록일시", data["registered_at"]),
    ]
    cells = "".join(
        f"<tr><th style='text-align:left;padding:.45rem 1rem .45rem 0;white-space:nowrap;"
        f"font-weight:600;color:#4A5768'>{k}</th>"
        f"<td style='padding:.45rem 0;word-break:break-word'>{html.escape(str(v))}</td></tr>"
        for k, v in rows
    )
    st.html(f"<table style='width:100%;border-collapse:collapse'>{cells}</table>")

    if mine:
        st.caption(
            "이 휴대폰에 보관되어 앱을 다시 열면 바로 표시됩니다. 저장 버튼이 동작하지 않으면 "
            "큐알코드를 길게 눌러 저장하거나 화면을 캡처해 주세요."
        )
        st.button("이 기기에서 지우고 처음 화면으로", on_click=forget_pass)
    else:
        st.button("처음 화면으로", on_click=leave_pass)


def register_form() -> None:
    with st.form("register"):
        school = st.text_input("학교 *", max_chars=50, placeholder="예: 한빛고등학교")
        student_id = st.text_input("학번", max_chars=20,
                                   placeholder="학생이 아니면 비워 두세요")
        name = st.text_input("이름 *", max_chars=30)
        phone = st.text_input("연락처 *", max_chars=20, placeholder="010-1234-5678")
        purpose = st.selectbox("방문 목적 *", PURPOSES, index=None, placeholder="선택해 주세요")
        st.caption(
            "수집 항목: 학교, 학번, 이름, 연락처, 방문 목적 / 이용 목적: 축제 방문자 확인 / "
            "보유 기간: 축제 종료 후 파기. 동의하지 않을 수 있으며, 이 경우 사전등록을 할 수 없습니다."
        )
        agreed = st.checkbox("개인정보 수집·이용에 동의합니다. (만 14세 미만은 보호자 동의 필요)")
        submitted = st.form_submit_button("등록완료", type="primary", width="stretch")
    if not submitted:
        return

    digits = re.sub(r"\D", "", phone)
    errors = []
    if not school.strip():
        errors.append("학교를 입력해 주세요.")
    if not name.strip():
        errors.append("이름을 입력해 주세요.")
    if not re.fullmatch(r"0\d{8,10}", digits):
        errors.append("연락처를 정확히 입력해 주세요. 예: 010-1234-5678")
    if purpose is None:
        errors.append("방문 목적을 선택해 주세요.")
    if not agreed:
        errors.append("개인정보 수집·이용에 동의해 주세요.")
    if errors:
        st.error("  \n".join(errors))
        return

    with st.spinner("등록하는 중입니다"):
        result = call_sheet("register", school=school, student_id=student_id, name=name,
                            phone=digits, purpose=purpose)
    if result["status"] in ("created", "exists"):
        if result["status"] == "exists":
            st.session_state.notice = "이미 등록되어 있어 기존 큐알코드를 보여 드립니다. 큐알코드는 1인당 1개입니다."
        keep_pass(result["pass"])
        st.rerun()
    elif result["status"] == "taken":
        st.warning("이미 등록된 연락처 또는 학번입니다. 본인이라면 '내 큐알코드 찾기'에서 "
                   "등록할 때 쓴 이름과 연락처로 찾아 주세요.")
    elif result["status"] == "invalid":
        st.error("입력한 내용을 다시 확인해 주세요.")
    else:
        show_problem(result["status"])


def find_form() -> None:
    with st.form("find"):
        name = st.text_input("이름", max_chars=30)
        phone = st.text_input("연락처", max_chars=20, placeholder="010-1234-5678")
        submitted = st.form_submit_button("내 큐알코드 찾기", type="primary", width="stretch")
    if not submitted:
        return
    if not name.strip() or not re.sub(r"\D", "", phone):
        st.error("이름과 연락처를 모두 입력해 주세요.")
        return
    with st.spinner("찾는 중입니다"):
        result = call_sheet("find", name=name, phone=phone)
    if result["status"] == "found":
        keep_pass(result["pass"])
        st.rerun()
    elif result["status"] in ("not_found", "invalid"):
        st.warning("일치하는 등록 정보가 없습니다. 이름과 연락처를 확인해 주세요.")
    else:
        show_problem(result["status"])


def main() -> None:
    st.subheader("학교축제 방문자 사전등록")
    if not secret("APPS_SCRIPT_URL") or not secret("API_KEY"):
        st.error("아직 구글시트가 연결되지 않았습니다. README의 설정 순서에 따라 Secrets를 입력해 주세요. (담당자용)")
        st.stop()

    state = st.session_state
    my_token = state.get("my_token")
    if my_token:
        op = {"op": "save", "token": my_token}
    else:
        op = {"op": "clear" if state.get("cleared") else "read", "token": ""}
    known = (state.get("device") or {}).get("token")
    device = device_store(key="device", data={**op, "known": known}, on_token_change=lambda: None)
    if not my_token and not state.get("cleared"):
        my_token = device.token or None

    url_token = st.query_params.get("pass")
    token = url_token or my_token
    if token:
        pass_page(token, mine=token == my_token)
        return

    tab_new, tab_find = st.tabs(["사전등록", "내 큐알코드 찾기"])
    with tab_new:
        register_form()
    with tab_find:
        find_form()


main()
