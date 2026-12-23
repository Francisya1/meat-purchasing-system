import hashlib
import time
from datetime import datetime
import pytz
import streamlit as st

st.set_page_config(
    page_title="凍肉報價與採購分析系統 - Francis",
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

from modules.config import ACTIVE_SUPPLIERS, HEADER_MAP, FILENAME_MAPPING, STATIC_DICT
from modules.google_db import (
    fetch_all_google_data,
    parse_history_records,
    get_supplier_latest_dates,
)
from modules.search_engine import build_master_products
from modules.ui_styles import inject_styles, get_wavy_loading_html
from tabs.tab1_update import render_tab1
from tabs.tab2_search import render_tab2, clear_cloud_search_cache
from tabs.tab3_analysis import render_tab3
from tabs.tab4_admin import render_tab4
from tabs.tab5_quote import render_tab5

inject_styles()

# 預設密碼雜湊（建議於 Streamlit Cloud Secrets 設定 app_password 覆蓋）
_FALLBACK_PW_HASH = "d7f305151bec39d76127aa578e4950f23c5fadff39c4cc1b244fcf30345a4489"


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
    """安全登入檢查（已移除舊版 ?auth=valid URL 繞過漏洞）"""
    if st.session_state.get("login_success"):
        return True

    st.markdown("<br><br>", unsafe_allow_html=True)
    _, col2, _ = st.columns([1.2, 1.8, 1.2])
    with col2:
        with st.container(border=True):
            st.markdown("<div class='login-title'>🥩 凍肉報價與採購系統</div>", unsafe_allow_html=True)
            st.markdown("<div class='login-sub'>Indoguna Lordly 內部格價、走勢分析及報價平台</div>", unsafe_allow_html=True)
            with st.form("login_form", border=False):
                username = st.text_input("👤 使用者名稱", placeholder="輸入你的名字（例如：Francis）")
                password = st.text_input("🔑 登入密碼", type="password", placeholder="請輸入系統密碼")
                submitted = st.form_submit_button("🚀 登入系統", type="primary", use_container_width=True)
                if submitted:
                    if not username.strip():
                        st.warning("⚠️ 請填寫使用者名稱！")
                    elif _verify_password(password):
                        st.session_state["login_success"] = True
                        st.session_state["username"] = username.strip()
                        st.rerun()
                    else:
                        st.error("❌ 密碼錯誤，請重新輸入！")
    return False


if not check_password():
    st.stop()

# ==========================================
# 📥 載入雲端資料庫
# ==========================================
loading_ph = st.empty()
loading_ph.markdown(get_wavy_loading_html("正在同步雲端母表與歷史報價..."), unsafe_allow_html=True)
try:
    target_dict, cat_data, hist_vals, global_origins, ignore_dict = fetch_all_google_data()
except Exception as e:
    loading_ph.empty()
    st.error(f"❌ 無法連接 Google Sheets 資料庫：{e}")
    st.stop()
loading_ph.empty()

parsed_history = parse_history_records(hist_vals)
latest_dates = get_supplier_latest_dates(hist_vals)
master_products = build_master_products(cat_data, target_dict, parsed_history, latest_dates, HEADER_MAP)
total_skus = sum(max(0, len(v) - 2) for v in cat_data.values() if v)
hk_today = datetime.now(pytz.timezone("Asia/Hong_Kong")).date()

# ==========================================
# 📌 精簡側邊欄 (Sidebar)
# ==========================================
with st.sidebar:
    st.markdown(f"### 👋 {st.session_state.get('username', 'User')}")
    cart_cnt = len(st.session_state.get("quote_cart", []))

    c_m1, c_m2 = st.columns(2)
    c_m1.metric("追蹤 SKU", total_skus)
    c_m2.metric("報價車", f"{cart_cnt} 項")

    if st.button("🔄 刷新雲端資料", type="primary", use_container_width=True, help="清除快取，即時同步 Google Sheets 及雲端 PDF"):
        fetch_all_google_data.clear()
        clear_cloud_search_cache()
        st.toast("✅ 快取已清除，正在重新載入最新資料...")
        time.sleep(0.5)
        st.rerun()

    st.markdown("---")
    st.markdown("#### 📅 供應商最後更新")

    rows_html = []
    for sup in ACTIVE_SUPPLIERS:
        d_str = latest_dates.get(sup)
        if not d_str:
            dot_cls = "dot-none"
            right_txt = "<span style='color:#94A3B8;'>尚未更新</span>"
        else:
            try:
                days_ago = (hk_today - datetime.strptime(d_str, "%Y-%m-%d").date()).days
            except Exception:
                days_ago = 0
            if days_ago <= 14:
                dot_cls = "dot-fresh"
                right_txt = f"<span style='color:#047857;font-weight:600;'>{d_str}</span>"
            else:
                dot_cls = "dot-stale"
                right_txt = f"<span style='color:#B45309;font-weight:600;'>{d_str} ({days_ago}日前)</span>"
        rows_html.append(
            f"<div class='sup-status-row'>"
            f"<span><span class='sup-dot {dot_cls}'></span><b>{sup}</b></span>"
            f"{right_txt}</div>"
        )
    st.markdown("".join(rows_html), unsafe_allow_html=True)
    st.caption("🟢 14日內更新 ｜ 🟠 超過14日 ｜ ⚪ 尚未更新")

    st.markdown("---")
    if st.button("🚪 登出系統", use_container_width=True):
        st.session_state.clear()
        st.rerun()
    st.caption("版本號: v2.0 Pro (Search & Trends)")

# ==========================================
# 🎯 頂部品牌標題列 + 主分頁導覽
# ==========================================
active_sup_cnt = sum(1 for s in ACTIVE_SUPPLIERS if s in latest_dates)
st.markdown(
    f"""
    <div class='app-hero'>
        <div>
            <h2>🥩 凍肉報價與採購分析系統</h2>
            <p>跨供應商即時格價 · 歷史價格走勢圖 · 報價單自動解析與利潤計算</p>
        </div>
        <div style='text-align:right;font-size:13px;color:#E2E8F0;'>
            <div>已追蹤供應商：<b>{active_sup_cnt} / {len(ACTIVE_SUPPLIERS)}</b></div>
            <div>歷史報價紀錄：<b>{len(parsed_history):,}</b> 筆</div>
        </div>
    </div>
    """,
    unsafe_allow_html=True,
)

cart_label = f"🛒 報價計算車 ({cart_cnt})" if cart_cnt > 0 else "🛒 報價計算車"
tab_search, tab_trend, tab_quote, tab_update, tab_admin = st.tabs([
    "🔍 日常搜尋格價",
    "📈 價格走勢與入貨分析",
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
