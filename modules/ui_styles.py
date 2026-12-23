import random
import streamlit as st


APP_CSS = """
<style>
    @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&family=Noto+Sans+TC:wght@400;500;700;800&display=swap');

    /* ==========================================
       🎨 全域字體與暖白高級底色 (Warm Alabaster × Obsidian × Champagne Gold)
       ========================================== */
    html, body, [class*="css"], .stApp {
        font-family: 'Inter', 'Noto Sans TC', -apple-system, BlinkMacSystemFont, sans-serif !important;
        background-color: #F6F7F9 !important;
        color: #0F172A !important;
        -webkit-font-smoothing: antialiased;
    }

    [data-testid="stHeader"] { background-color: transparent !important; }
    footer { visibility: hidden; display: none !important; }

    .block-container {
        padding-top: 1.4rem !important;
        padding-bottom: 3rem !important;
        max-width: 1240px !important;
    }

    /* ==========================================
       🏛️ 極簡品牌頂欄 (Minimal Luxury Top Bar)
       ========================================== */
    .brand-topbar {
        display: flex;
        justify-content: space-between;
        align-items: flex-end;
        padding: 2px 0 14px 0;
        margin-bottom: 14px;
        border-bottom: 1px solid #E5E7EB;
    }
    .brand-eyebrow {
        font-size: 10.5px;
        font-weight: 700;
        letter-spacing: 2.2px;
        text-transform: uppercase;
        color: #A67C46;
        margin-bottom: 2px;
    }
    .brand-title {
        font-size: 22px;
        font-weight: 800;
        color: #0F172A;
        letter-spacing: -0.3px;
        line-height: 1.2;
    }
    .brand-status-group {
        display: flex;
        align-items: center;
        gap: 10px;
    }
    .status-chip {
        display: inline-flex;
        align-items: center;
        gap: 6px;
        background: #FFFFFF;
        border: 1px solid #E5E7EB;
        border-radius: 999px;
        padding: 5px 12px;
        font-size: 12px;
        font-weight: 600;
        color: #475569;
        box-shadow: 0 1px 2px rgba(15, 23, 42, 0.03);
        font-variant-numeric: tabular-nums;
    }
    .status-dot-live {
        width: 7px;
        height: 7px;
        border-radius: 50%;
        background: #10B981;
        box-shadow: 0 0 0 3px rgba(16, 185, 129, 0.18);
    }

    /* ==========================================
       📑 精修頂部分頁列 (Sleek Underline Tabs)
       ========================================== */
    .stTabs [data-baseweb="tab-list"] {
        gap: 6px;
        background-color: transparent;
        border-bottom: 1px solid #E5E7EB;
        padding-bottom: 0;
        margin-bottom: 16px;
    }
    .stTabs [data-baseweb="tab"] {
        height: 42px;
        padding: 0 16px;
        border-radius: 8px 8px 0 0;
        background-color: transparent;
        color: #64748B;
        font-size: 14px;
        font-weight: 600;
        transition: color 0.15s ease, background-color 0.15s ease;
    }
    .stTabs [data-baseweb="tab"]:hover {
        color: #0F172A;
        background-color: rgba(15, 23, 42, 0.03);
    }
    .stTabs [aria-selected="true"] {
        color: #0F172A !important;
        font-weight: 700 !important;
    }
    .stTabs [data-baseweb="tab-highlight"] {
        background-color: #A67C46 !important;
        height: 2.5px !important;
    }

    /* ==========================================
       🎛️ 輸入框與按鈕微調 (Executive Controls)
       ========================================== */
    div[data-baseweb="input"] > div,
    div[data-baseweb="select"] > div {
        background-color: #FFFFFF !important;
        border-color: #DCE1E8 !important;
        border-radius: 10px !important;
        box-shadow: 0 1px 2px rgba(15, 23, 42, 0.02) !important;
    }
    div[data-baseweb="input"] > div:focus-within,
    div[data-baseweb="select"] > div:focus-within {
        border-color: #0F172A !important;
        box-shadow: 0 0 0 2px rgba(15, 23, 42, 0.08) !important;
    }

    /* 次要按鈕（快捷掣、加入報價車） */
    .stButton > button {
        border-radius: 9px !important;
        font-weight: 600 !important;
        font-size: 13px !important;
        border: 1px solid #E2E8F0 !important;
        background-color: #FFFFFF !important;
        color: #1E293B !important;
        box-shadow: 0 1px 2px rgba(15, 23, 42, 0.03) !important;
        transition: all 0.15s ease !important;
    }
    .stButton > button:hover {
        border-color: #0F172A !important;
        color: #0F172A !important;
        background-color: #F8FAFC !important;
        transform: translateY(-1px);
    }
    /* 主要按鈕（Obsidian 深邃炭黑） */
    .stButton > button[kind="primary"],
    div[data-testid="stFormSubmitButton"] > button {
        background-color: #0F172A !important;
        color: #FFFFFF !important;
        border: 1px solid #0F172A !important;
        box-shadow: 0 2px 6px rgba(15, 23, 42, 0.14) !important;
    }
    .stButton > button[kind="primary"]:hover,
    div[data-testid="stFormSubmitButton"] > button:hover {
        background-color: #1E293B !important;
        border-color: #1E293B !important;
        color: #FFFFFF !important;
    }

    /* ==========================================
       🧭 側邊欄 (Executive Rail)
       ========================================== */
    [data-testid="stSidebar"] {
        background-color: #FFFFFF !important;
        border-right: 1px solid #E5E7EB !important;
    }
    .sidebar-profile {
        display: flex;
        align-items: center;
        gap: 11px;
        padding: 4px 2px 12px 2px;
    }
    .avatar-circle {
        width: 38px;
        height: 38px;
        border-radius: 50%;
        background: linear-gradient(135deg, #0F172A 0%, #334155 100%);
        color: #F8FAFC;
        display: flex;
        align-items: center;
        justify-content: center;
        font-weight: 800;
        font-size: 15px;
        letter-spacing: 0.5px;
        border: 1.5px solid #D4B584;
        flex-shrink: 0;
    }
    .profile-name {
        font-size: 15px;
        font-weight: 700;
        color: #0F172A;
        line-height: 1.2;
    }
    .profile-role {
        font-size: 11px;
        color: #94A3B8;
        font-weight: 500;
    }

    .sidebar-kpi-grid {
        display: grid;
        grid-template-columns: 1fr 1fr;
        gap: 8px;
        margin: 6px 0 12px 0;
    }
    .sidebar-kpi-tile {
        background: #F8FAFC;
        border: 1px solid #EAECEF;
        border-radius: 10px;
        padding: 9px 11px;
    }
    .sidebar-kpi-label {
        font-size: 11px;
        color: #64748B;
        font-weight: 600;
    }
    .sidebar-kpi-val {
        font-size: 18px;
        font-weight: 800;
        color: #0F172A;
        font-variant-numeric: tabular-nums;
        margin-top: 2px;
    }

    .sup-status-row {
        display: flex;
        justify-content: space-between;
        align-items: center;
        padding: 6px 10px;
        margin-bottom: 4px;
        border-radius: 8px;
        background: #FAFBFD;
        border: 1px solid #EEF1F5;
        font-size: 12.5px;
        font-variant-numeric: tabular-nums;
    }
    .sup-dot {
        display: inline-block;
        width: 7px;
        height: 7px;
        border-radius: 50%;
        margin-right: 7px;
    }
    .dot-fresh { background-color: #10B981; }
    .dot-stale { background-color: #D97706; }
    .dot-none  { background-color: #CBD5E1; }

    /* ==========================================
       🃏 精品級產品對比卡片 (Executive Product Card)
       ========================================== */
    .sku-card {
        background: #FFFFFF;
        border: 1px solid #E5E7EB;
        border-radius: 14px;
        padding: 16px 20px;
        margin-bottom: 12px;
        box-shadow: 0 1px 2px rgba(15, 23, 42, 0.03), 0 4px 12px rgba(15, 23, 42, 0.02);
        transition: border-color 0.18s ease, box-shadow 0.18s ease, transform 0.18s ease;
    }
    .sku-card:hover {
        border-color: #CBD5E1;
        box-shadow: 0 4px 16px rgba(15, 23, 42, 0.06);
        transform: translateY(-1px);
    }
    .sku-card-soldout {
        background: #FAFBFD;
        border: 1px dashed #CBD5E1;
        box-shadow: none;
        opacity: 0.72;
    }
    .sku-top {
        display: flex;
        justify-content: space-between;
        align-items: flex-start;
        gap: 16px;
    }
    .sku-title {
        font-size: 15.5px;
        font-weight: 700;
        color: #0F172A;
        line-height: 1.4;
        letter-spacing: -0.1px;
    }
    .hero-price-box {
        text-align: right;
        white-space: nowrap;
        flex-shrink: 0;
        font-variant-numeric: tabular-nums;
    }
    .hero-price-main {
        font-size: 21px;
        font-weight: 800;
        color: #065F46;
        letter-spacing: -0.4px;
        line-height: 1.1;
    }
    .hero-price-unit {
        font-size: 11.5px;
        font-weight: 600;
        color: #64748B;
        margin-left: 2px;
    }
    .hero-price-sub {
        font-size: 11px;
        color: #94A3B8;
        margin-top: 2px;
    }

    /* 供應商報價膠囊 */
    .price-pill-row {
        display: flex;
        flex-wrap: wrap;
        gap: 7px;
        margin-top: 11px;
    }
    .price-pill {
        display: inline-flex;
        align-items: center;
        gap: 4px;
        padding: 5px 11px;
        border-radius: 8px;
        font-size: 12.5px;
        font-weight: 600;
        background: #F8FAFC;
        border: 1px solid #E2E8F0;
        color: #334155;
        font-variant-numeric: tabular-nums;
    }
    .price-pill-best {
        background: #ECFDF5;
        border: 1px solid #6EE7B7;
        color: #065F46;
        font-weight: 700;
    }
    .price-pill-soldout {
        background: #F8FAFC;
        border: 1px dashed #CBD5E1;
        color: #94A3B8;
        text-decoration: line-through;
        font-weight: 500;
    }
    .pill-diff {
        font-size: 11px;
        color: #94A3B8;
        font-weight: 500;
    }

    .sku-footer {
        margin-top: 11px;
        padding-top: 9px;
        border-top: 1px solid #F1F5F9;
        font-size: 11.5px;
        color: #64748B;
        display: flex;
        flex-wrap: wrap;
        gap: 12px;
        font-variant-numeric: tabular-nums;
    }

    /* 精緻微標籤 */
    .tag {
        display: inline-block;
        padding: 2px 8px;
        border-radius: 6px;
        font-size: 11px;
        font-weight: 600;
        margin-left: 6px;
        vertical-align: middle;
    }
    .tag-origin { background: #F1F5F9; color: #334155; border: 1px solid #E2E8F0; }
    .tag-gold   { background: #FEF7EC; color: #9A6B2F; border: 1px solid #F3DFC1; }
    .tag-low    { background: #FFF1F2; color: #BE123C; border: 1px solid #FECDD3; }
    .tag-gray   { background: #F8FAFC; color: #64748B; border: 1px solid #E2E8F0; }

    /* 搜尋結果摘要條 */
    .result-bar {
        display: flex;
        justify-content: space-between;
        align-items: center;
        padding: 6px 2px 10px 2px;
        font-size: 13px;
        color: #475569;
        font-variant-numeric: tabular-nums;
    }

    /* 走勢頁指標卡 */
    .kpi-strip {
        display: grid;
        grid-template-columns: repeat(3, 1fr);
        gap: 12px;
        margin-bottom: 14px;
    }
    .kpi-card {
        background: #FFFFFF;
        border: 1px solid #E5E7EB;
        border-radius: 12px;
        padding: 14px 18px;
        box-shadow: 0 1px 2px rgba(15, 23, 42, 0.02);
        font-variant-numeric: tabular-nums;
    }
    .kpi-label {
        font-size: 12px;
        font-weight: 600;
        color: #64748B;
    }
    .kpi-value {
        font-size: 24px;
        font-weight: 800;
        color: #0F172A;
        margin-top: 3px;
        letter-spacing: -0.4px;
    }
    .kpi-sub {
        font-size: 11.5px;
        color: #64748B;
        margin-top: 2px;
    }

    /* 入貨分析結論條 */
    .verdict-buy {
        background: #ECFDF5;
        border-left: 3.5px solid #059669;
        color: #065F46;
        padding: 9px 13px;
        border-radius: 8px;
        font-size: 13px;
        font-weight: 600;
        margin-top: 10px;
    }
    .verdict-fair {
        background: #F8FAFC;
        border-left: 3.5px solid #0F172A;
        color: #1E293B;
        padding: 9px 13px;
        border-radius: 8px;
        font-size: 13px;
        font-weight: 600;
        margin-top: 10px;
    }
    .verdict-wait {
        background: #FFFBEB;
        border-left: 3.5px solid #D97706;
        color: #92400E;
        padding: 9px 13px;
        border-radius: 8px;
        font-size: 13px;
        font-weight: 600;
        margin-top: 10px;
    }
    .verdict-muted {
        background: #F1F5F9;
        border-left: 3.5px solid #94A3B8;
        color: #64748B;
        padding: 9px 13px;
        border-radius: 8px;
        font-size: 13px;
        font-weight: 600;
        margin-top: 10px;
    }

    /* 載入動畫 */
    @keyframes pulse-fade {
        0%, 100% { opacity: 0.45; }
        50% { opacity: 1; }
    }
    .wave-text {
        font-size: 14px;
        font-weight: 600;
        text-align: center;
        padding: 24px;
        color: #64748B;
        animation: pulse-fade 1.4s ease-in-out infinite;
    }

    /* 精品登入卡片 */
    .login-eyebrow {
        text-align: center;
        font-size: 10.5px;
        font-weight: 700;
        letter-spacing: 2.5px;
        text-transform: uppercase;
        color: #A67C46;
        margin-bottom: 4px;
    }
    .login-title {
        text-align: center;
        font-size: 22px;
        font-weight: 800;
        color: #0F172A;
        letter-spacing: -0.3px;
        margin-bottom: 4px;
    }
    .login-sub {
        text-align: center;
        font-size: 13px;
        color: #64748B;
        margin-bottom: 20px;
    }

    /* 隱藏不必要的展開框多餘線條 */
    details[data-testid="stExpander"] {
        background-color: #FFFFFF !important;
        border: 1px solid #E5E7EB !important;
        border-radius: 10px !important;
    }
</style>
"""


def inject_styles():
    st.markdown(APP_CSS, unsafe_allow_html=True)


def get_wavy_loading_html(custom_msg=None):
    msg = custom_msg or random.choice(["正在同步最新報價...", "正在並行加速解析雲端 PDF..."])
    return f"<div class='wave-text'>⏳ {msg}</div>"
