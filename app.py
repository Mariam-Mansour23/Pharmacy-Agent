"""
app.py  --  Day 4: the Streamlit web page ("the face" of the agent)
------------------------------------------------------------------
Run from the project root (api.py and n8n must be running):
    streamlit run app.py

Three tabs:
  1. Assistant        chat with the n8n AI agent. Medicine cards, alternatives and a
                      Reserve button appear inside the chat. Customer memory on the right.
  2. Inventory Search search the database directly (no AI) with the same cards.
  3. Reservations     password-protected pharmacist panel: Approve / Reject pending requests.

How it talks to the other parts:
  chat            -> POST n8n webhook   (n8n returns {"reply": "...", "steps": [...]})
  everything else -> FastAPI (api.py)
"""

import html                              # escape text before putting it in HTML
import json                              # parse tool results
import os                                # read settings from environment variables
import uuid                              # random session ids
from datetime import datetime, timezone  # show reservation times in local time

import requests                          # HTTP calls to n8n and the API
import streamlit as st                   # the web framework

# ---------------------------------------------------------------------------
# 1. SETTINGS (change here, or set environment variables)
# ---------------------------------------------------------------------------

API_URL = os.getenv("API_URL", "http://localhost:8000")                         # api.py
N8N_URL = os.getenv("N8N_URL", "http://localhost:5678/webhook/pharmacy-chat")    # production webhook
N8N_HEALTH = os.getenv("N8N_HEALTH", "http://localhost:5678/healthz")           # n8n health check
PHARMACIST_PASSWORD = os.getenv("PHARMACIST_PASSWORD", "pharma123")              # demo password
AGENT_TIMEOUT = 120                                                              # seconds to wait for the agent

BRANCHES = {1: "Nasr City", 2: "Heliopolis", 3: "Maadi", 4: "Dokki"}            # same as seed_sim.py

WELCOME = ("Hi! I'm your pharmacy assistant. Ask me about any medicine, in English or Arabic. "
           "If it is out of stock I'll find safe alternatives, and I can reserve one for you "
           "once the pharmacist approves.")

QUICK_PROMPTS = ["Do you have Augmentin 1 gm?", "عايز أوجمنتين ١ جرام",
                 "I need Brufen 400", "Is Glucophage 500 available?"]

st.set_page_config(page_title="Pharmacy Agent", page_icon="💊", layout="wide",
                   initial_sidebar_state="collapsed")

# ---------------------------------------------------------------------------
# 2. LOOK AND FEEL (pastel theme, cards, chips)
# ---------------------------------------------------------------------------

st.markdown("""
<style>
.stApp {background: linear-gradient(135deg,#eceefe 0%,#f7f8ff 55%,#eaf3ff 100%);}
.block-container {padding-top: 1.1rem; max-width: 1280px;}
header[data-testid="stHeader"] {background: transparent;}
.hdr {display:flex; align-items:center; justify-content:space-between; background:#fff; border-radius:18px;
      padding:10px 20px; box-shadow:0 4px 18px rgba(91,95,222,.10); margin-bottom:12px;}
.hdr .brand {display:flex; align-items:center; gap:12px; font-size:1.45rem; font-weight:700; color:#1e1b4b;}
.hdr .brand svg {width:42px; height:42px;}
.pill {display:inline-block; border-radius:999px; padding:3px 12px; font-size:.8rem; font-weight:600; margin-left:8px;}
.pill.ok {background:#dcfce7; color:#166534;} .pill.bad {background:#fee2e2; color:#991b1b;}
.pill.warn {background:#fef3c7; color:#92400e;}
.card {background:#fff; border:1px solid #e6e8fb; border-radius:16px; padding:12px 14px; display:flex; gap:14px;
       align-items:center; box-shadow:0 2px 10px rgba(91,95,222,.07); margin:6px 0;}
.card .ico {width:64px; height:64px; flex:none; background:#eef0ff; border-radius:14px; padding:6px;}
.card .t {font-weight:700; color:#1e1b4b; font-size:1.02rem;}
.card .sub {color:#6b7280; font-size:.86rem;}
.chip {display:inline-block; background:#eef0ff; color:#4338ca; border-radius:999px; padding:2px 10px;
       font-size:.78rem; margin:3px 5px 0 0;}
.chip.ok {background:#dcfce7; color:#166534;} .chip.bad {background:#fee2e2; color:#991b1b;}
.chip.warn {background:#fef3c7; color:#92400e;}
.rtl {direction: rtl; text-align: left; unicode-bidi: plaintext;}
.box {background:#f3f4ff; border:1px solid #e0e3fb; border-radius:14px; padding:10px 14px; font-size:.9rem; margin:6px 0;}
.info {background:#e0ecff; color:#1e3a8a; border-radius:12px; padding:8px 12px; font-size:.88rem; margin:6px 0;}
.warnbox {background:#fff7e0; color:#92400e; border-radius:12px; padding:8px 12px; font-size:.88rem; margin:6px 0;}
.note {text-align:center; color:#4338ca; background:#eef0ff; border-radius:999px; padding:5px 14px;
       font-size:.85rem; margin:8px auto; width:fit-content;}
.kv {width:100%; font-size:.9rem;} .kv td {padding:3px 8px 3px 0; vertical-align:top;}
.kv td:first-child {color:#6b7280; width:38%;}
[data-testid="stChatMessage"] p {unicode-bidi: plaintext;}
.stTabs [data-baseweb="tab-list"] {gap:6px; background:#e3e5fc; padding:6px; border-radius:14px;}
.stTabs [data-baseweb="tab"] {border-radius:10px; padding:6px 18px; height:auto;}
.stTabs [aria-selected="true"] {background:#5B5FDE;}
.stTabs [aria-selected="true"] p {color:#fff;}
.stTabs [data-baseweb="tab-highlight"], .stTabs [data-baseweb="tab-border"] {display:none;}
.stButton > button {border-radius:12px;}
</style>
""", unsafe_allow_html=True)

# ---------------------------------------------------------------------------
# 3. ICONS: one picture per type of medicine (tablet, drink, injection ...)
# ---------------------------------------------------------------------------

S = 'stroke="#8b9bf4" stroke-width="2"'                  # shared outline style
ICONS = {
    "pill": (f'<g transform="rotate(-40 32 32)"><rect x="8" y="21" width="48" height="22" rx="11" fill="#fff" {S}/>'
             '<path d="M19 21h13v22H19a11 11 0 0 1 0-22z" fill="#6f83f2"/></g>'
             '<circle cx="47" cy="48" r="8" fill="#f9a8d4" stroke="#f472b6" stroke-width="2"/>'
             '<line x1="42" y1="48" x2="52" y2="48" stroke="#f472b6" stroke-width="2"/>'),
    "drink": (f'<rect x="25" y="5" width="14" height="8" rx="2" fill="#8b9bf4"/><rect x="27" y="13" width="10" height="8" fill="#fff" {S}/>'
              f'<rect x="15" y="21" width="34" height="38" rx="9" fill="#fff" {S}/>'
              '<path d="M15 40h34v10a9 9 0 0 1-9 9H24a9 9 0 0 1-9-9z" fill="#a5b4fc"/>'
              '<rect x="21" y="28" width="22" height="10" rx="3" fill="#fff" stroke="#c7d2fe" stroke-width="2"/>'),
    "inject": (f'<g transform="rotate(-45 32 32)"><rect x="14" y="26" width="30" height="12" rx="3" fill="#fff" {S}/>'
               '<rect x="17" y="29" width="14" height="6" fill="#a5b4fc"/><rect x="44" y="30" width="6" height="4" fill="#8b9bf4"/>'
               '<line x1="50" y1="32" x2="61" y2="32" stroke="#8b9bf4" stroke-width="2"/>'
               '<rect x="8" y="22" width="4" height="20" rx="2" fill="#8b9bf4"/><line x1="12" y1="32" x2="14" y2="32" stroke="#8b9bf4" stroke-width="2"/></g>'),
    "tube": (f'<rect x="22" y="5" width="20" height="7" rx="2" fill="#8b9bf4"/><path d="M20 12h24l-3 34H23z" fill="#a5b4fc"/>'
             f'<rect x="25" y="46" width="14" height="11" rx="2" fill="#fff" {S}/>'),
    "drops": (f'<rect x="22" y="26" width="20" height="30" rx="7" fill="#fff" {S}/><path d="M22 42h20v7a7 7 0 0 1-7 7H29a7 7 0 0 1-7-7z" fill="#a5b4fc"/>'
              '<rect x="27" y="14" width="10" height="12" rx="2" fill="#8b9bf4"/><path d="M32 3c4 5 5 7 5 9a5 5 0 0 1-10 0c0-2 1-4 5-9z" fill="#6f83f2"/>'),
    "supp": (f'<g transform="rotate(-30 32 32)"><path d="M10 24h30a14 14 0 0 1 0 16H10z" fill="#fde68a" stroke="#f59e0b" stroke-width="2"/>'
             '<path d="M10 24l-3 4v4l3 4z" fill="#fde68a" stroke="#f59e0b" stroke-width="2"/></g>'),
    "spray": (f'<rect x="20" y="26" width="24" height="32" rx="6" fill="#fff" {S}/><rect x="26" y="14" width="12" height="12" fill="#8b9bf4"/>'
              '<rect x="22" y="8" width="16" height="6" rx="2" fill="#6f83f2"/><circle cx="48" cy="12" r="2" fill="#a5b4fc"/><circle cx="54" cy="8" r="2" fill="#a5b4fc"/>'),
    "other": (f'<rect x="12" y="20" width="40" height="32" rx="6" fill="#fff" {S}/><path d="M12 28h40" stroke="#8b9bf4" stroke-width="2"/>'
              '<path d="M28 36h8M32 32v8" stroke="#6f83f2" stroke-width="3" stroke-linecap="round"/>'),
}
FORM_GROUPS = {"TAB": "pill", "CAP": "pill", "SUSP": "drink", "SYRUP": "drink", "SOLUTION": "drink", "SACHET": "drink",
               "DROPS": "drops", "VIAL": "inject", "AMP": "inject", "PREFILLED": "inject", "INFUSION": "inject",
               "CREAM": "tube", "OINT": "tube", "GEL": "tube", "SUPP": "supp", "SPRAY": "spray"}
GROUP_LABELS = {"pill": "Tablet / capsule · أقراص", "drink": "Drink · شراب", "inject": "Injection · حقن",
                "tube": "Cream / gel · كريم", "drops": "Drops · نقط", "supp": "Suppository · لبوس",
                "spray": "Spray · بخاخ", "other": "Medicine · دواء"}


def form_group(form):
    """'TAB_MR' -> 'pill', 'VIAL' -> 'inject' ... (the picture group of a dosage form)."""
    return FORM_GROUPS.get((form or "").split("_")[0], "other")


def icon_html(form):
    """The picture box shown at the left of every card."""
    return f'<div class="ico"><svg viewBox="0 0 64 64" xmlns="http://www.w3.org/2000/svg">{ICONS[form_group(form)]}</svg></div>'


def esc(value):
    """Escape any text that comes from the database or the agent before putting it in HTML."""
    return html.escape("" if value is None else str(value))


def price_text(value):
    return f"EGP {value:g}" if isinstance(value, (int, float)) else "EGP -"


# ---------------------------------------------------------------------------
# 4. TALKING TO THE API AND TO n8n
# ---------------------------------------------------------------------------

def call_api(method, path, json_body=None, **params):
    """Call api.py. Always returns a dict (errors become {'error': ..., 'message': ...})."""
    try:
        r = requests.request(method, f"{API_URL}{path}", params=params, json=json_body, timeout=15)
    except requests.RequestException as e:
        return {"error": "API_DOWN", "message": f"Cannot reach the API ({e.__class__.__name__}). Is uvicorn running?"}
    try:
        data = r.json()
    except ValueError:
        return {"error": f"HTTP_{r.status_code}", "message": r.text[:200]}
    if r.status_code >= 400:                                   # FastAPI errors look like {"detail": "..."}
        return {"error": f"HTTP_{r.status_code}", "message": data.get("detail", str(data)) if isinstance(data, dict) else str(data)}
    return data


@st.cache_data(ttl=5)
def is_up(url):
    """True if the URL answers (used for the green/red badges)."""
    try:
        return requests.get(url, timeout=1.5).status_code < 500
    except requests.RequestException:
        return False


@st.cache_data(ttl=300)
def load_customers():
    """Customer names for the selector (read from the API, ids 1..10)."""
    out = {}
    for cid in range(1, 11):
        r = call_api("GET", "/get_customer_prefs", customer_id=cid)
        if "name" in r:
            out[cid] = r["name"]
    return out or {1: "Customer 1"}


def as_json(obs):
    """A tool result from n8n may be a JSON string, a list or wrapped in a key. Return a dict or None."""
    for _ in range(4):
        if isinstance(obs, str):
            try:
                obs = json.loads(obs)
            except ValueError:
                return None
        elif isinstance(obs, list) and obs:
            obs = obs[0]
        elif isinstance(obs, dict) and len(obs) == 1 and next(iter(obs)) in ("response", "output", "data", "result", "text"):
            obs = obs[next(iter(obs))]
        else:
            break
    return obs if isinstance(obs, dict) else None


def tool_name(step):
    """Which tool did this intermediate step call?"""
    if not isinstance(step, dict):
        return None
    action = step.get("action")
    if isinstance(action, dict):
        return action.get("tool") or action.get("toolName")
    return step.get("tool")


def extract_cards(steps, branch_id):
    """Turn the agent's tool calls (n8n 'steps') into data for the cards shown in the chat."""
    cards = {"medicine": None, "alternatives": None, "reservation": None, "branch_id": branch_id}
    candidates, first = {}, None
    for step in steps or []:
        data = as_json(step.get("observation")) if isinstance(step, dict) else None
        name = tool_name(step)
        if not data:
            continue
        if name == "check_stock" and "candidates" in data:
            for c in data["candidates"]:
                candidates[c["drug_id"]] = c
            first = data["candidates"][0]["drug_id"] if data["candidates"] else first
        elif name == "find_alternatives":
            cards["alternatives"] = data
        elif name == "reserve_item":
            cards["reservation"] = data
    alt = cards["alternatives"]
    chosen = alt["original"]["drug_id"] if alt and isinstance(alt.get("original"), dict) else first
    cards["medicine"] = candidates.get(chosen)
    if cards["medicine"] is None and alt and isinstance(alt.get("original"), dict):
        cards["medicine"] = dict(alt["original"])                 # fall back to what find_alternatives knows
    return cards if any(cards[k] for k in ("medicine", "alternatives", "reservation")) else None


def ask_agent(text, session_id=None):
    """Send a message to the n8n webhook. Returns (reply_text, cards, raw_response)."""
    body = {"message": text, "session_id": session_id or st.session_state.session_id,
            "customer_id": st.session_state.customer_id, "branch_id": st.session_state.branch_id}
    try:
        r = requests.post(N8N_URL, json=body, timeout=AGENT_TIMEOUT)
        r.raise_for_status()
        data = r.json()
    except (requests.RequestException, ValueError) as e:
        return (f"⚠️ The agent did not answer ({e.__class__.__name__}). Check that n8n is running and the workflow is published.", None, None)
    if isinstance(data, list):
        data = data[0] if data else {}
    reply = data.get("reply") or data.get("output") or "(empty reply)"
    steps = data.get("steps") or data.get("intermediateSteps") or []
    return reply, extract_cards(steps, st.session_state.branch_id), data


# ---------------------------------------------------------------------------
# 5. SESSION STATE
# ---------------------------------------------------------------------------

def new_conversation():
    """Start a fresh chat (new session id = the agent's short-term memory starts empty)."""
    st.session_state.session_id = uuid.uuid4().hex[:8]
    st.session_state.messages = [{"role": "assistant", "content": WELCOME, "cards": None}]
    st.session_state.queued = None


for key, default in {"customer_id": 1, "branch_id": 1, "unlocked": False, "search": None,
                     "search_alt": None, "flash": None}.items():
    st.session_state.setdefault(key, default)
if "session_id" not in st.session_state:
    new_conversation()


def queue_message(display, send=None):
    """Show a user bubble now; the next run sends `send` (or `display`) to the agent."""
    st.session_state.messages.append({"role": "user", "content": display})
    st.session_state.queued = send or display
    st.rerun()


# ---------------------------------------------------------------------------
# 6. CARD BUILDERS (HTML) AND CARD RENDERERS (with buttons)
# ---------------------------------------------------------------------------

def medicine_card_html(c, branch_id):
    qty = c.get("qty_at_branch")
    if qty is None:
        stock = ""
    elif qty > 0:
        stock = f'<span class="chip ok">In stock: {qty} boxes</span>'
    else:
        stock = '<span class="chip bad">Out of stock here</span>'
    pct = c.get("match_pct")
    match = (f'<span class="chip" title="How sure the search is that this is the medicine you typed (name and strength). '
             f'It is not a medical similarity score.">{pct}% match</span>') if pct is not None else ""
    strength = f'<span class="chip">{esc(c["strength"])}</span>' if c.get("strength") else ""
    return ("".join([
        '<div class="card">', icon_html(c.get("form")), '<div style="flex:1">',
        f'<div class="t">{esc(c.get("name_en"))}</div>',
        f'<div class="sub rtl">{esc(c.get("name_ar"))}</div>' if c.get("name_ar") else "",
        stock, f'<span class="chip">{price_text(c.get("price_egp"))}</span>', strength,
        f'<span class="chip">{esc(BRANCHES.get(branch_id, ""))}</span>', match, '</div></div>']))


def medicine_details(c, branch_id):
    """Show / hide panel with every field of the medicine."""
    rows = [("Name (EN)", c.get("name_en")), ("Name (AR)", c.get("name_ar")), ("Active ingredient", c.get("ingredient")),
            ("Type", GROUP_LABELS[form_group(c.get("form"))]), ("Form code", c.get("form")), ("Strength", c.get("strength")),
            ("Price", price_text(c.get("price_egp"))),
            (f"Stock ({BRANCHES.get(branch_id, '')})", f'{c["qty_at_branch"]} boxes' if c.get("qty_at_branch") is not None else None),
            ("Match", f'{c["match_pct"]}%' if c.get("match_pct") is not None else None)]
    body = "".join(f"<tr><td>{esc(k)}</td><td>{esc(v)}</td></tr>" for k, v in rows if v not in (None, ""))
    with st.expander("Medicine details"):
        st.markdown(f'<table class="kv">{body}</table>', unsafe_allow_html=True)


def alt_card_html(a, original, branch_label):
    """One alternative: picture (same type as the original), name, price difference, stock."""
    diff = ""
    if original and original.get("price_egp") and a.get("price_egp") is not None:
        pct = round((a["price_egp"] - original["price_egp"]) / original["price_egp"] * 100)
        diff = f'<span class="chip {"ok" if pct <= 0 else "warn"}">{pct:+d}% vs original</span>'
    pack = f'<span class="chip">{esc(a["pack"])}</span>' if a.get("pack") else ""
    km = f'<span class="chip">{a["km"]:g} km</span>' if a.get("km") else ""
    return "".join([
        '<div class="card">', icon_html(original.get("form") if original else None), '<div style="flex:1">',
        f'<div class="t">{esc(a.get("name_en"))}</div>',
        f'<span class="chip">{price_text(a.get("price_egp"))}</span>', diff, pack,
        f'<span class="chip ok">{a.get("qty", 0)} boxes</span>', f'<span class="chip">{esc(branch_label)}</span>', km,
        '</div></div>'])


def card_with_button(card, label, key):
    """A card on the left and a Reserve button on the right. Returns True when the button is clicked."""
    try:
        left, right = st.columns([5, 1.3], vertical_alignment="center")
    except TypeError:                                                  # older Streamlit without vertical_alignment
        left, right = st.columns([5, 1.3])
    left.markdown(card, unsafe_allow_html=True)
    return right.button(label, key=key, type="primary")


def render_alternatives(alt, branch_id, prefix, reserve):
    """Alternatives tab-section. `reserve(drug_id, name, branch_id)` is called when Reserve is clicked."""
    if "error" in alt:
        text = ("This medicine's strength or form is unclear, so safe alternatives cannot be checked automatically. "
                "A pharmacist must check it manually." if alt["error"] == "PARSE_UNCERTAIN" else alt.get("message", alt["error"]))
        st.markdown(f'<div class="warnbox">⚠️ {esc(text)}</div>', unsafe_allow_html=True)
        return
    original = alt.get("original") or {}
    here, other = alt.get("alternatives_in_stock_here") or [], alt.get("alternatives_at_other_branches") or []
    elsewhere = alt.get("original_available_elsewhere") or []
    here_name = BRANCHES.get(branch_id, "this")

    st.markdown('<div class="info">ℹ️ Alternatives always match the same active ingredient, route, strength and form.</div>',
                unsafe_allow_html=True)
    if here:
        st.markdown(f"**Alternatives in stock at {esc(here_name)}**")
        for a in here:
            if card_with_button(alt_card_html(a, original, f"{here_name} (your branch)"), "Reserve",
                                f"{prefix}_alt_{a['drug_id']}_{branch_id}"):
                reserve(a["drug_id"], a["name_en"], branch_id)
    elif other:
        st.markdown('<div class="warnbox">No alternative is in stock at your branch. Closest options at other branches:</div>',
                    unsafe_allow_html=True)
        for a in other:
            if card_with_button(alt_card_html(a, original, a.get("branch", "")), f"Reserve at {a.get('branch', '').replace(' Branch', '')}",
                                f"{prefix}_oth_{a['drug_id']}_{a['branch_id']}"):
                reserve(a["drug_id"], a["name_en"], a["branch_id"])
    else:
        st.markdown('<div class="warnbox">⚠️ No safe alternative is in stock at any branch. '
                    'The pharmacist can suggest another option.</div>', unsafe_allow_html=True)

    if elsewhere:                                                      # the ORIGINAL medicine at other branches
        lines = "".join(f'<div>📍 <b>{esc(e["branch"])}</b> – {e["qty"]} boxes · {e["km"]:g} km</div>' for e in elsewhere)
        st.markdown(f'<div class="box"><b>The original ({esc(original.get("name_en"))}) is also available at:</b>{lines}</div>',
                    unsafe_allow_html=True)
        for e in elsewhere:
            if st.button(f"Reserve the original at {e['branch'].replace(' Branch', '')}", key=f"{prefix}_orig_{original.get('drug_id')}_{e['branch_id']}"):
                reserve(original["drug_id"], original["name_en"], e["branch_id"])


def render_cards(cards, idx):
    """Everything the agent found for one answer: medicine, alternatives, reservation."""
    branch_id = cards.get("branch_id", st.session_state.branch_id)
    if cards.get("medicine"):
        st.markdown(medicine_card_html(cards["medicine"], branch_id), unsafe_allow_html=True)
        medicine_details(cards["medicine"], branch_id)
    if cards.get("alternatives"):
        def reserve_via_agent(drug_id, name, bid):                    # the Reserve button talks to the AGENT
            queue_message(f"Reserve {name} at {BRANCHES.get(bid, bid)}",
                          f"Yes, please reserve {name} (drug_id {drug_id}) at the {BRANCHES.get(bid, '')} branch "
                          f"(branch_id {bid}) for me.")
        render_alternatives(cards["alternatives"], branch_id, f"chat{idx}", reserve_via_agent)
    res = cards.get("reservation")
    if res:
        if "reservation_id" in res:
            st.markdown(f'<div class="box">🕒 <b>Reservation #{res["reservation_id"]}</b> – '
                        f'<span class="chip warn">Pending pharmacist approval</span></div>', unsafe_allow_html=True)
        else:
            st.markdown(f'<div class="warnbox">⚠️ {esc(res.get("message", res.get("error")))}</div>', unsafe_allow_html=True)


def local_time(ts):
    """The database stores UTC. Show local time like 'Dec 04, 21:30'."""
    try:
        return datetime.fromisoformat(ts).replace(tzinfo=timezone.utc).astimezone().strftime("%b %d, %H:%M")
    except (TypeError, ValueError):
        return ts or ""


# ---------------------------------------------------------------------------
# 7. HEADER + CONTROLS
# ---------------------------------------------------------------------------

customers = load_customers()
pending = call_api("GET", "/reservations/pending")
pending = pending if isinstance(pending, list) else []
api_ok, agent_ok = is_up(f"{API_URL}/docs"), is_up(N8N_HEALTH)

LOGO = (f'<svg viewBox="0 0 64 64" xmlns="http://www.w3.org/2000/svg">{ICONS["pill"]}</svg>')
st.markdown(
    f'<div class="hdr"><div class="brand">{LOGO}Pharmacy Agent</div><div>'
    f'<span class="pill {"ok" if api_ok else "bad"}">● API {"online" if api_ok else "offline"}</span>'
    f'<span class="pill {"ok" if agent_ok else "bad"}">● Agent {"online" if agent_ok else "offline"}</span>'
    f'<span class="pill warn">🔔 {len(pending)} pending</span></div></div>', unsafe_allow_html=True)

if st.session_state.flash:
    st.toast(st.session_state.flash)
    st.session_state.flash = None

with st.sidebar:
    st.header("Settings")
    debug = st.toggle("Show raw agent response", value=False,
                      help="Shows what n8n returned. Useful if the medicine cards do not appear.")
    st.caption(f"API: {API_URL}\n\nAgent: {N8N_URL}")

c1, c2, c3 = st.columns([2, 2, 1])
c1.selectbox("Customer", list(customers), key="customer_id", format_func=lambda i: f"#{i} · {customers[i]}",
             on_change=new_conversation)                              # a new customer = a new conversation
c2.selectbox("Branch", list(BRANCHES), key="branch_id", format_func=lambda i: f"{BRANCHES[i]} Branch")
c3.markdown("<div style='height:1.7rem'></div>", unsafe_allow_html=True)
if c3.button("➕ New conversation"):
    new_conversation()
    st.rerun()

tab_chat, tab_search, tab_res = st.tabs(["💬 Assistant", "🔎 Inventory Search", "🛡️ Reservations"])

# ---------------------------------------------------------------------------
# 8. TAB 1: ASSISTANT (chat with the n8n agent)
# ---------------------------------------------------------------------------

with tab_chat:
    left, right = st.columns([2.3, 1])

    with right:                                                       # customer memory + request status
        prefs = call_api("GET", "/get_customer_prefs", customer_id=st.session_state.customer_id)
        if "name" in prefs:
            chips = "".join(f'<span class="chip">{esc(k.replace("_", " "))}: {esc(v)}</span>' for k, v in prefs["preferences"].items())
            past = "".join(f'<div>🕘 {esc(r["name_en"])} – <i>{esc(r["status"])}</i></div>' for r in prefs["last_reservations"])
            st.markdown(
                f'<div class="box"><b>👤 {esc(prefs["name"])}</b> <span class="chip">{esc(prefs["language"]).upper()}</span><br>'
                f'<span class="sub">What the agent remembers about this customer</span><br>'
                f'{chips or "<i>No saved preferences</i>"}<br><b>Last reservations</b>{past or "<div><i>None yet</i></div>"}</div>',
                unsafe_allow_html=True)
            mine = [p for p in pending if p["customer"] == prefs["name"]]
            if mine:
                items = "".join(f'<div>🕒 #{p["id"]} {esc(p["drug"])} – <span class="chip warn">waiting for pharmacist</span></div>' for p in mine)
                st.markdown(f'<div class="box"><b>Your requests</b>{items}</div>', unsafe_allow_html=True)
        else:
            st.markdown(f'<div class="warnbox">⚠️ {esc(prefs.get("message"))}</div>', unsafe_allow_html=True)

    with left:
        for i, m in enumerate(st.session_state.messages):
            if m["role"] == "note":
                st.markdown(f'<div class="note">{esc(m["content"])}</div>', unsafe_allow_html=True)
                continue
            with st.chat_message(m["role"], avatar="🧑" if m["role"] == "user" else "💊"):
                st.markdown(m["content"])
                if m.get("cards"):
                    render_cards(m["cards"], i)
                if debug and m.get("raw") is not None:
                    with st.expander("Raw agent response"):
                        st.json(m["raw"])

        if st.session_state.queued:                                   # a message is waiting for the agent
            with st.chat_message("assistant", avatar="💊"):
                with st.spinner("The agent is checking the pharmacy system…"):
                    reply, cards, raw = ask_agent(st.session_state.queued)
            st.session_state.messages.append({"role": "assistant", "content": reply, "cards": cards, "raw": raw})
            st.session_state.queued = None
            st.rerun()

        if len(st.session_state.messages) == 1:                       # quick prompts on a fresh chat
            st.caption("Try one of these:")
            cols = st.columns(len(QUICK_PROMPTS))
            for col, text in zip(cols, QUICK_PROMPTS):
                if col.button(text, key=f"qp_{text}"):
                    queue_message(text)

        prompt = st.chat_input("Type a message… (English or Arabic)")
        if prompt:
            queue_message(prompt)

# ---------------------------------------------------------------------------
# 9. TAB 2: INVENTORY SEARCH (no AI: calls the API directly)
# ---------------------------------------------------------------------------

def reserve_directly(drug_id, name, branch_id):
    """Create a PENDING reservation straight through the API (the pharmacist still has to approve)."""
    res = call_api("POST", "/reserve_item", json_body={"drug_id": drug_id, "branch_id": branch_id,
                   "customer_id": st.session_state.customer_id, "session_id": st.session_state.session_id})
    st.session_state.flash = (f"🕒 Reservation #{res['reservation_id']} for {name} is waiting for pharmacist approval."
                              if "reservation_id" in res else f"⚠️ {res.get('message', res.get('error'))}")
    st.rerun()


with tab_search:
    s1, s2 = st.columns([5, 1])
    query = s1.text_input("Medicine name", placeholder="e.g. Augmentin 1 gm, Brufen 400 or أوجمنتين",
                          label_visibility="collapsed", key="search_query")
    if s2.button("Search", type="primary") and query.strip():
        st.session_state.search = call_api("GET", "/check_stock", drug_name=query.strip(), branch_id=st.session_state.branch_id)
        st.session_state.search_alt = None

    result = st.session_state.search
    if result:
        if "error" in result:
            st.markdown(f'<div class="warnbox">⚠️ {esc(result.get("message", result["error"]))}</div>', unsafe_allow_html=True)
        else:
            for c in result["candidates"]:
                if card_with_button(medicine_card_html(c, result["branch_id"]), "Alternatives",
                                    f"find_{c['drug_id']}"):
                    st.session_state.search_alt = call_api("GET", "/find_alternatives", drug_id=c["drug_id"],
                                                           branch_id=st.session_state.branch_id)
                    st.session_state.search_alt_branch = st.session_state.branch_id
                medicine_details(c, result["branch_id"])
    if st.session_state.search_alt:
        st.markdown("---")
        render_alternatives(st.session_state.search_alt, st.session_state.get("search_alt_branch", 1), "search", reserve_directly)

# ---------------------------------------------------------------------------
# 10. TAB 3: PHARMACIST RESERVATIONS (password protected)
# ---------------------------------------------------------------------------

def after_decision(row, approved):
    """Update the chat and, on rejection, ask the agent for the next best alternative."""
    word = "confirmed" if approved else "rejected"
    note = {"role": "note", "content": f"{'✅' if approved else '❌'} Reservation #{row['id']} ({row['drug']}) was {word} by the pharmacist."}
    sid = row.get("session_id") or st.session_state.session_id
    if sid != st.session_state.session_id:                           # belongs to another chat: do not touch this one
        if not approved:
            ask_agent(f"Pharmacist rejected reservation #{row['id']} ({row['drug']}). Please suggest the next available alternative.", sid)
        return
    st.session_state.messages.append(note)
    if not approved:
        st.session_state.queued = (f"Pharmacist rejected reservation #{row['id']} ({row['drug']}). "
                                   "Please suggest the next available alternative.")


with tab_res:
    if not st.session_state.unlocked:
        st.markdown("#### 🔒 Pharmacist access")
        with st.form("login"):
            password = st.text_input("Password", type="password")
            if st.form_submit_button("Unlock", type="primary"):
                if password == PHARMACIST_PASSWORD:
                    st.session_state.unlocked = True
                    st.rerun()
                else:
                    st.error("Wrong password.")
    else:
        h1, h2, h3 = st.columns([3, 1, 1])
        h1.markdown("#### 🛡️ Pending approvals")
        approver = h2.text_input("Approved by", value="Pharmacist", label_visibility="collapsed")
        if h3.button("🔒 Lock"):
            st.session_state.unlocked = False
            st.rerun()
        if not pending:
            st.markdown('<div class="box">🎉 No pending requests.</div>', unsafe_allow_html=True)
        else:
            widths = [0.6, 3, 0.7, 1.6, 1.6, 1.6, 1.2, 1.2]
            for col, title in zip(st.columns(widths), ["#", "Drug", "Qty", "Branch", "Customer", "Date", "Action", ""]):
                col.markdown(f"**{title}**" if title else "&nbsp;")
            for row in pending:
                cells = st.columns(widths)
                cells[0].markdown(str(row["id"]))
                cells[1].markdown(f"{row['drug']} ({price_text(row['price_egp'])})")
                cells[2].markdown(str(row["qty"]))
                cells[3].markdown(row["branch"].replace(" Branch", ""))
                cells[4].markdown(row["customer"])
                cells[5].markdown(local_time(row["created_at"]))
                if cells[6].button("Approve", key=f"ap_{row['id']}", type="primary"):
                    r = call_api("POST", f"/reservations/{row['id']}/approve", approved_by=approver or "pharmacist")
                    if "error" in r:
                        st.session_state.flash = f"⚠️ {r['message']}"
                    else:
                        after_decision(row, True)
                        st.session_state.flash = f"✅ Reservation #{row['id']} confirmed. Stock updated."
                    st.rerun()
                if cells[7].button("Reject", key=f"rj_{row['id']}"):
                    r = call_api("POST", f"/reservations/{row['id']}/reject", approved_by=approver or "pharmacist")
                    if "error" in r:
                        st.session_state.flash = f"⚠️ {r['message']}"
                    else:
                        after_decision(row, False)
                        st.session_state.flash = f"❌ Reservation #{row['id']} rejected. The agent will suggest another option in the Assistant tab."
                    st.rerun()
