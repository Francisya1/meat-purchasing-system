import base64
import hashlib
import hmac
import html
import time
from datetime import datetime
import pytz
import streamlit as st

st.set_page_config(
    page_title="Indoguna Lordly · 凍肉採購格價系統",
    layout="wide",
    page_icon="🥩",
    initial_sidebar_state="expanded",
)

# ==========================================
# 🗄️ Session State 初始化
# ==========================================
DEFAULTS = {
    "login_success": False,
    "username": "User",
    "preview_data": None,
    "current_supplier": None,
    "current_quote_date": None,
    "bulk_matches": None,
    "inbox_data": None,
    "radar_sup": None,
    "radar_date_str": None,
    "anomaly_data": None,
    "abs_anom_data": None,
    "semantic_data": None,
    "health_errors": None,
    "ghost_data": None,
    "quote_cart": [],
    "search_query_input": "",
    "trend_query_input": "",
}
for k, v in DEFAULTS.items():
    if k not in st.session_state:
        st.session_state[k] = v

from modules.config import ACTIVE_SUPPLIERS, HEADER_MAP, STATIC_DICT
from modules.google_db import get_prepared_master_bundle, clear_all_db_caches
from modules.ui_styles import inject_styles, get_wavy_loading_html
from tabs.tab1_update import render_tab1
from tabs.tab2_search import render_tab2, clear_cloud_search_cache
from tabs.tab3_analysis import render_tab3
from tabs.tab4_admin import render_tab4
from tabs.tab5_quote import render_tab5

inject_styles()

# 預設密碼雜湊（建議於 Streamlit Cloud Secrets 設定 app_password 覆蓋）
_FALLBACK_PW_HASH = "d7f305151bec39d76127aa578e4950f23c5fadff39c4cc1b244fcf30345a4489"
_REMEMBER_DAYS = 14


def _get_signing_key() -> bytes:
    parts = [_FALLBACK_PW_HASH]
    try:
        if "app_password" in st.secrets:
            parts.append(str(st.secrets["app_password"]))
        if "gcp_service_account" in st.secrets and "private_key_id" in st.secrets["gcp_service_account"]:
            parts.append(str(st.secrets["gcp_service_account"]["private_key_id"]))
    except Exception:
        pass
    return hashlib.sha256("::".join(parts).encode("utf-8")).digest()


def _create_remember_token(username: str, days: int = _REMEMBER_DAYS) -> str:
    exp = int(time.time()) + days * 86400
    payload_raw = f"{username}|{exp}".encode("utf-8")
    payload_b64 = base64.urlsafe_b64encode(payload_raw).decode("ascii").rstrip("=")
    sig = hmac.new(_get_signing_key(), payload_b64.encode("ascii"), hashlib.sha256).hexdigest()[:24]
    return f"{payload_b64}.{sig}"


def _verify_remember_token(token: str):
    if not token or "." not in token:
        return None
    try:
        payload_b64, sig = token.rsplit(".", 1)
        expected = hmac.new(_get_signing_key(), payload_b64.encode("ascii"), hashlib.sha256).hexdigest()[:24]
        if not hmac.compare_digest(sig, expected):
            return None
        padded = payload_b64 + "=" * (-len(payload_b64) % 4)
        decoded = base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8")
        username, exp_str = decoded.rsplit("|", 1)
        if int(time.time()) > int(exp_str):
            return None
        return username.strip() or "User"
    except Exception:
        return None


def _verify_password(input_pw: str) -> bool:
    try:
        secret_pw = st.secrets.get("app_password", None)
        if secret_pw:
            return input_pw == str(secret_pw)
    except Exception:
        pass
    digest = hashlib.sha256(f"indoguna_salt::{input_pw}".encode("utf-8")).hexdigest()
    return digest == _FALLBACK_PW_HASH


def check_password() -> bool:
    if st.session_state.get("login_success"):
        return True

    token = st.query_params.get("s", "")
    if token:
        verified_user = _verify_remember_token(token)
        if verified_user:
            st.session_state["login_success"] = True
            st.session_state["username"] = verified_user
            return True
        else:
            try:
                del st.query_params["s"]
            except Exception:
                pass

    st.markdown("<br><br>", unsafe_allow_html=True)
    _, col2, _ = st.columns([1.3, 1.6, 1.3])
    with col2:
        with st.container(border=True):
            st.markdown("<div class='login-eyebrow'>INDOGUNA LORDLY</div>", unsafe_allow_html=True)
            st.markdown("<div class='login-title'>凍肉採購格價系統</div>", unsafe_allow_html=True)
            st.markdown("<div class='login-sub'>Fine Meats Pricing · Trends · Quotation</div>", unsafe_allow_html=True)
            with st.form("login_form", border=False):
                username = st.text_input("使用者名稱", placeholder="輸入你的名字（例如：Francis）")
                password = st.text_input("登入密碼", type="password", placeholder="請輸入系統密碼")
                remember_me = st.checkbox(f"記住我（{_REMEMBER_DAYS} 天內免重複登入，可加入書籤）", value=True)
                submitted = st.form_submit_button("進入系統", type="primary", use_container_width=True)
                if submitted:
                    if not username.strip():
                        st.warning("請填寫使用者名稱。")
                    elif _verify_password(password):
                        clean_user = username.strip()
                        st.session_state["login_success"] = True
                        st.session_state["username"] = clean_user
                        if remember_me:
                            st.query_params["s"] = _create_remember_token(clean_user)
                        else:
                            try:
                                if "s" in st.query_params:
                                    del st.query_params["s"]
                            except Exception:
                                pass
                        st.rerun()
                    else:
                        st.error("密碼錯誤，請重新輸入。")
    return False


if not check_password():
    st.stop()

# ==========================================
# ⚡ 載入已預處理快取母表（重跑 <10ms）
# ==========================================
try:
    (
        target_dict,
        cat_data,
        hist_vals,
        global_origins,
        ignore_dict,
        parsed_history,
        latest_dates,
        master_products,
    ) = get_prepared_master_bundle()
except Exception as e:
    st.error(f"無法連接 Google Sheets 資料庫：{e}")
    st.stop()

total_skus = sum(max(0, len(v) - 2) for v in cat_data.values() if v)
active_sup_cnt = sum(1 for s in ACTIVE_SUPPLIERS if s in latest_dates)
hk_today = datetime.now(pytz.timezone("Asia/Hong_Kong")).date()
username_disp = st.session_state.get("username", "User")
avatar_char = html.escape(username_disp[0].upper()) if username_disp else "U"
cart_cnt = len(st.session_state.get("quote_cart", []))

# ==========================================
# 🧭 精品側邊欄 (Executive Rail)
# ==========================================
with st.sidebar:
    st.markdown(
        f"""
        <div class='sidebar-profile'>
            <div class='avatar-circle'>{avatar_char}</div>
            <div>
                <div class='profile-name'>{html.escape(username_disp)}</div>
                <div class='profile-role'>Indoguna Lordly Procurement</div>
            </div>
        </div>
        <div class='sidebar-kpi-grid'>
            <div class='sidebar-kpi-tile'>
                <div class='sidebar-kpi-label'>追蹤 SKU</div>
                <div class='sidebar-kpi-val'>{total_skus}</div>
            </div>
            <div class='sidebar-kpi-tile'>
                <div class='sidebar-kpi-label'>報價車</div>
                <div class='sidebar-kpi-val'>{cart_cnt}</div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    if st.button("🔄 刷新雲端資料", type="primary", use_container_width=True):
        clear_all_db_caches()
        clear_cloud_search_cache()
        st.toast("✅ 已清除快取並重新同步雲端資料")
        time.sleep(0.3)
        st.rerun()

    st.markdown("<div style='height:12px;'></div>", unsafe_allow_html=True)
    st.markdown("<div style='font-size:11.5px;font-weight:700;color:#64748B;letter-spacing:0.8px;margin-bottom:6px;'>供應商最後更新</div>", unsafe_allow_html=True)

    rows_html = []
    for sup in ACTIVE_SUPPLIERS:
        d_str = latest_dates.get(sup)
        if not d_str:
            dot_cls = "dot-none"
            right_txt = "<span style='color:#94A3B8;'>未更新</span>"
        else:
            try:
                days_ago = (hk_today - datetime.strptime(d_str, "%Y-%m-%d").date()).days
            except Exception:
                days_ago = 0
            if days_ago <= 14:
                dot_cls = "dot-fresh"
                right_txt = f"<span style='color:#065F46;font-weight:600;'>{d_str}</span>"
            else:
                dot_cls = "dot-stale"
                right_txt = f"<span style='color:#B45309;font-weight:600;'>{d_str}</span>"
        rows_html.append(
            f"<div class='sup-status-row'>"
            f"<span><span class='sup-dot {dot_cls}'></span><b>{html.escape(sup)}</b></span>"
            f"{right_txt}</div>"
        )
    st.markdown("".join(rows_html), unsafe_allow_html=True)

    st.markdown("<div style='height:14px;'></div>", unsafe_allow_html=True)
    if st.button("登出系統", use_container_width=True):
        st.query_params.clear()
        st.session_state.clear()
        st.rerun()
    st.caption("Indoguna Lordly · v3.0 Executive")

# ==========================================
# 🏛️ 極簡品牌頂欄
# ==========================================
st.markdown(
    f"""
    <div class='brand-topbar'>
        <div>
            <div class='brand-eyebrow'>INDOGUNA LORDLY</div>
            <div class='brand-title'>凍肉採購格價系統</div>
        </div>
        <div class='brand-status-group'>
            <span class='status-chip'><span class='status-dot-live'></span>{active_sup_cnt}/{len(ACTIVE_SUPPLIERS)} 供應商已同步</span>
            <span class='status-chip'>歷史紀錄 {len(parsed_history):,} 筆</span>
        </div>
    </div>
    """,
    unsafe_allow_html=True,
)

cart_label = f"🛒 報價計算車 ({cart_cnt})" if cart_cnt > 0 else "🛒 報價計算車"
tab_search, tab_trend, tab_quote, tab_update, tab_admin = st.tabs([
    "🔍 日常搜尋格價",
    "📈 價格走勢與入貨",
    cart_label,
    "📤 更新報價單",
    "⚙️ 系統管理",
])

with tab_search:
    render_tab2(
        global_origins=global_origins,
        master_products=master_products,
        active_suppliers=ACTIVE_SUPPLIERS,
        get_wavy_loading_html=get_wavy_loading_html,
    )

with tab_trend:
    render_tab3(
        master_products=master_products,
        parsed_history=parsed_history,
        active_suppliers=ACTIVE_SUPPLIERS,
        get_wavy_loading_html=get_wavy_loading_html,
    )

with tab_quote:
    render_tab5()

with tab_update:
    render_tab1(
        ACTIVE_SUPPLIERS=ACTIVE_SUPPLIERS,
        HEADER_MAP=HEADER_MAP,
        target_dict=target_dict,
        cat_data=cat_data,
        parsed_history=parsed_history,
        get_wavy_loading_html=get_wavy_loading_html,
    )

with tab_admin:
    render_tab4(
        ACTIVE_SUPPLIERS=ACTIVE_SUPPLIERS,
        HEADER_MAP=HEADER_MAP,
        target_dict=target_dict,
        cat_data=cat_data,
        ignore_dict=ignore_dict,
        STATIC_DICT=STATIC_DICT,
        get_wavy_loading_html=get_wavy_loading_html,
    )
