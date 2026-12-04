from datetime import datetime, timedelta, timezone
from typing import Optional
import uuid
import requests
import streamlit as st

API_URL = "http://localhost:8000"
N8N_WEBHOOK_URL = "http://localhost:5678/webhook/pharmacy-chat"

BRANCHES = {
    1: "1 - Nasr City",
    2: "2 - Heliopolis",
    3: "3 - Maadi",
    4: "4 - Dokki",
}

EGYPT_TZ = timezone(timedelta(hours=2))

def format_egypt_time(utc_str: Optional[str]) -> str:
    if not utc_str:
        return "N/A"
    try:
        dt_utc = datetime.strptime(utc_str, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
        return dt_utc.astimezone(EGYPT_TZ).strftime("%Y-%m-%d %I:%M %p")
    except ValueError:
        return utc_str


st.set_page_config(page_title="Pharmacy Shortage Assistant", layout="wide")
st.title("Pharmacy Shortage Assistant & Pharmacist Approval")

if "session_id" not in st.session_state:
    st.session_state.session_id = f"sess_{uuid.uuid4().hex[:8]}"
if "messages" not in st.session_state:
    st.session_state.messages = []

with st.sidebar:
    st.header("Session Settings")
    customer_id = st.number_input("Customer ID", min_value=1, value=1, step=1)
    branch_id = st.selectbox(
        "Current Branch",
        options=list(BRANCHES.keys()),
        format_func=lambda x: BRANCHES[x],
    )
    st.caption(f"Session ID: `{st.session_state.session_id}`")
    if st.button("Start New Chat Session"):
        st.session_state.session_id = f"sess_{uuid.uuid4().hex[:8]}"
        st.session_state.messages = []
        st.rerun()


def send_to_agent(text: str) -> str:
    payload = {
        "message": text,
        "session_id": st.session_state.session_id,
        "customer_id": int(customer_id),
        "branch_id": int(branch_id),
    }
    try:
        resp = requests.post(N8N_WEBHOOK_URL, json=payload, timeout=60)
        resp.raise_for_status()
        return resp.json().get("reply", "No reply field returned by n8n.")
    except Exception as exc:
        return f"Error contacting agent: {exc}"


def fetch_pending_reservations():
    try:
        resp = requests.get(f"{API_URL}/reservations/pending", timeout=10)
        resp.raise_for_status()
        data = resp.json()
        if isinstance(data, list):
            return data
        return data.get("reservations") or data.get("items") or []
    except Exception as exc:
        st.error(f"Could not load pending reservations: {exc}")
        return []


chat_col, approval_col = st.columns([2, 1], gap="large")

# Left column: Customer Chat Interface
with chat_col:
    st.subheader("Customer Chat")
    for msg in st.session_state.messages:
        with st.chat_message(msg["role"]):
            st.markdown(msg["content"])

    user_input = st.chat_input("Ask about a medicine in English or Arabic...")
    if user_input:
        st.session_state.messages.append({"role": "user", "content": user_input})
        with st.chat_message("user"):
            st.markdown(user_input)

        with st.chat_message("assistant"):
            with st.spinner("Checking stock and alternatives..."):
                reply = send_to_agent(user_input)
                st.markdown(reply)

        st.session_state.messages.append({"role": "assistant", "content": reply})
        st.rerun()

# Right column: Pharmacist Human-in-the-Loop Panel
with approval_col:
    header_col, btn_col = st.columns([3, 1])
    header_col.subheader("Pharmacist Approvals")
    if btn_col.button("Refresh"):
        st.rerun()

    pending_list = fetch_pending_reservations()
    if not pending_list:
        st.info("No pending reservations awaiting approval.")
    else:
        for item in pending_list:
            res_id = item.get("id")
            drug_name = item.get("drug", "Unknown Drug")
            price = item.get("price_egp", "?")
            qty = item.get("qty", 1)
            branch_name = item.get("branch", "Unknown Branch")
            customer_name = item.get("customer", "Unknown Customer")
            local_time = format_egypt_time(item.get("created_at"))

            with st.container(border=True):
                st.markdown(f"**Reservation #{res_id}** — `pending`")
                st.write(f"**Medicine:** {drug_name} (Qty: {qty} — {price} EGP)")
                st.write(f"**Branch:** {branch_name} | **Customer:** {customer_name}")
                st.caption(f"Requested at: {local_time}")

                approve_btn, reject_btn = st.columns(2)
                if approve_btn.button("Approve", key=f"app_{res_id}", type="primary"):
                    r = requests.post(f"{API_URL}/reservations/{res_id}/approve", timeout=10)
                    if r.ok:
                        st.success(f"Reservation #{res_id} confirmed!")
                        st.rerun()
                    else:
                        st.error(f"Approve failed: {r.text}")

                if reject_btn.button("Reject", key=f"rej_{res_id}"):
                    r = requests.post(f"{API_URL}/reservations/{res_id}/reject", timeout=10)
                    if r.ok:
                        reject_notice = (
                            f"Pharmacist rejected reservation #{res_id}. "
                            "Please propose the next best alternative."
                        )
                        followup_reply = send_to_agent(reject_notice)
                        st.session_state.messages.append(
                            {
                                "role": "assistant",
                                "content": f"**[Pharmacist rejected Reservation #{res_id}]**\n\n{followup_reply}",
                            }
                        )
                        st.rerun()
                    else:
                        st.error(f"Reject failed: {r.text}")