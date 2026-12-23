import random
import streamlit as st


APP_CSS = """
<style>
    [data-testid="stHeader"] { background-color: transparent !important; }
    footer { visibility: hidden; display: none !important; }

    .block-container {
        padding-top: 1.2rem !important;
        padding-bottom: 2.5rem !important;
        max-width: 1260px !important;
    }

    [data-testid="stSidebar"] {
        background-color: #F8FAFC !important;
        border-right: 1px solid #E2E8F0 !important;
    }

    /* 側邊欄供應商狀態 */
    .sup-status-row {
        display: flex;
        justify-content: space-between;
        align-items: center;
        padding: 5px 9px;
        margin-bottom: 4px;
        border-radius: 6px;
        background: #FFFFFF;
        border: 1px solid #E2E8F0;
        font-size: 12.5px;
    }
    .sup-dot {
        display: inline-block;
        width: 7px;
        height: 7px;
        border-radius: 50%;
        margin-right: 6px;
    }
    .dot-fresh { background-color: #10B981; }
    .dot-stale { background-color: #F59E0B; }
    .dot-none  { background-color: #CBD5E1; }

    /* 簡潔產品對比卡 */
    .sku-card {
        background: #FFFFFF;
        border: 1px solid #E2E8F0;
        border-radius: 10px;
        padding: 13px 16px;
        margin-bottom: 10px;
    }
    .sku-card:hover {
        border-color: #93C5FD;
    }
    .sku-card-soldout {
        background: #F8FAFC;
        border: 1px dashed #CBD5E1;
        opacity: 0.7;
    }
    .sku-header-row {
        display: flex;
        justify-content: space-between;
        align-items: center;
        gap: 10px;
    }
    .sku-title {
        font-size: 15.5px;
        font-weight: 700;
        color: #0F172A;
    }
    .sku-meta {
        font-size: 12px;
        color: #64748B;
        margin-top: 6px;
    }
    .price-pill-row {
        display: flex;
        flex-wrap: wrap;
        gap: 7px;
        margin-top: 9px;
    }
    .price-pill {
        display: inline-flex;
        align-items: center;
        padding: 4px 10px;
        border-radius: 6px;
        font-size: 13px;
        font-weight: 600;
        background: #F8FAFC;
        border: 1px solid #CBD5E1;
        color: #334155;
    }
    .price-pill-best {
        background: #ECFDF5;
        border: 1.5px solid #10B981;
        color: #065F46;
        font-weight: 800;
    }
    .price-pill-soldout {
        background: #F1F5F9;
        border: 1px dashed #CBD5E1;
        color: #94A3B8;
        text-decoration: line-through;
        font-weight: 500;
    }

    /* 簡約標籤 */
    .tag {
        display: inline-block;
        padding: 2px 7px;
        border-radius: 999px;
        font-size: 11px;
        font-weight: 600;
        margin-left: 5px;
        vertical-align: middle;
    }
    .tag-blue  { background: #EFF6FF; color: #1D4ED8; }
    .tag-red   { background: #FEF2F2; color: #DC2626; }
    .tag-gray  { background: #F1F5F9; color: #475569; }

    /* 入貨分析結論條 */
    .verdict-buy {
        background: #ECFDF5;
        border-left: 4px solid #10B981;
        color: #065F46;
        padding: 8px 12px;
        border-radius: 6px;
        font-size: 13px;
        font-weight: 600;
        margin-top: 8px;
    }
    .verdict-fair {
        background: #EFF6FF;
        border-left: 4px solid #3B82F6;
        color: #1E40AF;
        padding: 8px 12px;
        border-radius: 6px;
        font-size: 13px;
        font-weight: 600;
        margin-top: 8px;
    }
    .verdict-wait {
        background: #FFF7ED;
        border-left: 4px solid #F97316;
        color: #9A3412;
        padding: 8px 12px;
        border-radius: 6px;
        font-size: 13px;
        font-weight: 600;
        margin-top: 8px;
    }
    .verdict-muted {
        background: #F1F5F9;
        border-left: 4px solid #94A3B8;
        color: #475569;
        padding: 8px 12px;
        border-radius: 6px;
        font-size: 13px;
        font-weight: 600;
        margin-top: 8px;
    }

    /* 載入文字 */
    @keyframes wave-animation {
        0%, 40%, 100% { transform: translateY(0); }
        20% { transform: translateY(-6px); color: #2563EB; }
    }
    .wave-text {
        font-size: 16px;
        font-weight: 700;
        text-align: center;
        padding: 20px;
        color: #475569;
    }
    .wave-text span {
        display: inline-block;
        animation: wave-animation 1.4s infinite;
    }

    .login-title {
        text-align: center;
        font-size: 22px;
        font-weight: 800;
        color: #0F172A;
        margin-bottom: 4px;
    }
    .login-sub {
        text-align: center;
        font-size: 13px;
        color: #64748B;
        margin-bottom: 16px;
    }
</style>
"""


def inject_styles():
    st.markdown(APP_CSS, unsafe_allow_html=True)


def get_wavy_loading_html(custom_msg=None):
    chars = list(custom_msg or random.choice(["正在載入最新報價...", "火速比價中..."]))
    spans = "".join([f"<span style='animation-delay:{i * 0.05:.2f}s'>{c}</span>" for i, c in enumerate(chars)])
    return f"<div class='wave-text'>{spans}</div>"
