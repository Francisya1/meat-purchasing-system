import random
import streamlit as st


APP_CSS = """
<style>
    /* 乾淨現代商業版面 */
    [data-testid="stHeader"] { background-color: transparent !important; }
    footer { visibility: hidden; display: none !important; }

    .block-container {
        padding-top: 1.4rem !important;
        padding-bottom: 2.5rem !important;
        max-width: 1380px !important;
    }

    /* 側邊欄微調 */
    [data-testid="stSidebar"] {
        background-color: #F8FAFC !important;
        border-right: 1px solid #E2E8F0 !important;
    }

    /* 頂部標題列 */
    .app-hero {
        background: linear-gradient(135deg, #0F172A 0%, #1E3A5F 100%);
        color: #FFFFFF;
        padding: 18px 24px;
        border-radius: 14px;
        margin-bottom: 18px;
        display: flex;
        justify-content: space-between;
        align-items: center;
        box-shadow: 0 4px 14px rgba(15, 23, 42, 0.12);
    }
    .app-hero h2 {
        margin: 0 !important;
        font-size: 22px !important;
        font-weight: 800 !important;
        color: #FFFFFF !important;
        letter-spacing: 0.3px;
    }
    .app-hero p {
        margin: 4px 0 0 0 !important;
        font-size: 13px !important;
        color: #CBD5E1 !important;
    }

    /* 精簡供應商狀態列 (Sidebar) */
    .sup-status-row {
        display: flex;
        justify-content: space-between;
        align-items: center;
        padding: 6px 10px;
        margin-bottom: 5px;
        border-radius: 8px;
        background: #FFFFFF;
        border: 1px solid #E2E8F0;
        font-size: 13px;
    }
    .sup-dot {
        display: inline-block;
        width: 8px;
        height: 8px;
        border-radius: 50%;
        margin-right: 7px;
    }
    .dot-fresh { background-color: #10B981; }
    .dot-stale { background-color: #F59E0B; }
    .dot-none  { background-color: #94A3B8; }

    /* 產品對比卡片 */
    .sku-card {
        background: #FFFFFF;
        border: 1px solid #E2E8F0;
        border-radius: 12px;
        padding: 14px 18px;
        margin-bottom: 12px;
        box-shadow: 0 1px 4px rgba(15, 23, 42, 0.04);
        transition: border-color 0.15s ease, box-shadow 0.15s ease;
    }
    .sku-card:hover {
        border-color: #93C5FD;
        box-shadow: 0 4px 12px rgba(37, 99, 235, 0.08);
    }
    .sku-card-soldout {
        background: #F8FAFC;
        border: 1px dashed #CBD5E1;
        opacity: 0.72;
    }
    .sku-card-top {
        display: flex;
        justify-content: space-between;
        align-items: flex-start;
        gap: 10px;
        margin-bottom: 8px;
    }
    .sku-title {
        font-size: 16px;
        font-weight: 800;
        color: #0F172A;
        line-height: 1.35;
    }
    .sku-meta {
        font-size: 12px;
        color: #64748B;
        margin-top: 2px;
    }
    .price-pill-row {
        display: flex;
        flex-wrap: wrap;
        gap: 8px;
        margin-top: 10px;
    }
    .price-pill {
        display: inline-flex;
        align-items: center;
        gap: 5px;
        padding: 6px 11px;
        border-radius: 8px;
        font-size: 13px;
        font-weight: 600;
        background: #F8FAFC;
        border: 1px solid #CBD5E1;
        color: #1E293B;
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

    /* 標籤 */
    .tag {
        display: inline-block;
        padding: 2px 8px;
        border-radius: 999px;
        font-size: 11px;
        font-weight: 700;
        margin-left: 4px;
    }
    .tag-blue   { background: #EFF6FF; color: #1D4ED8; }
    .tag-green  { background: #ECFDF5; color: #047857; }
    .tag-red    { background: #FEF2F2; color: #DC2626; }
    .tag-amber  { background: #FFFBEB; color: #B45309; }
    .tag-gray   { background: #F1F5F9; color: #475569; }

    /* 最平首選摘要卡 */
    .best-mini-card {
        background: #F0FDF4;
        border: 1px solid #BBF7D0;
        border-left: 4px solid #16A34A;
        border-radius: 10px;
        padding: 11px 14px;
        margin-bottom: 10px;
    }
    .best-mini-cloud {
        background: #EFF6FF;
        border: 1px solid #BFDBFE;
        border-left: 4px solid #2563EB;
        border-radius: 10px;
        padding: 11px 14px;
        margin-bottom: 10px;
    }

    /* 入貨分析結論條 */
    .verdict-buy {
        background: #ECFDF5;
        border-left: 4px solid #10B981;
        color: #065F46;
        padding: 10px 14px;
        border-radius: 8px;
        font-size: 13.5px;
        font-weight: 600;
        margin-top: 10px;
    }
    .verdict-fair {
        background: #EFF6FF;
        border-left: 4px solid #3B82F6;
        color: #1E40AF;
        padding: 10px 14px;
        border-radius: 8px;
        font-size: 13.5px;
        font-weight: 600;
        margin-top: 10px;
    }
    .verdict-wait {
        background: #FFF7ED;
        border-left: 4px solid #F97316;
        color: #9A3412;
        padding: 10px 14px;
        border-radius: 8px;
        font-size: 13.5px;
        font-weight: 600;
        margin-top: 10px;
    }
    .verdict-muted {
        background: #F1F5F9;
        border-left: 4px solid #94A3B8;
        color: #475569;
        padding: 10px 14px;
        border-radius: 8px;
        font-size: 13.5px;
        font-weight: 600;
        margin-top: 10px;
    }

    /* 載入動畫 */
    @keyframes wave-animation {
        0%, 40%, 100% { transform: translateY(0); }
        20% { transform: translateY(-8px); color: #2563EB; }
    }
    .wave-text {
        font-size: 18px;
        font-weight: 700;
        text-align: center;
        padding: 28px;
        color: #475569;
    }
    .wave-text span {
        display: inline-block;
        animation: wave-animation 1.4s infinite;
    }

    /* 登入卡片置中 */
    .login-title {
        text-align: center;
        font-size: 24px;
        font-weight: 800;
        color: #0F172A;
        margin-bottom: 4px;
    }
    .login-sub {
        text-align: center;
        font-size: 13px;
        color: #64748B;
        margin-bottom: 18px;
    }
</style>
"""


def inject_styles():
    st.markdown(APP_CSS, unsafe_allow_html=True)


def get_wavy_loading_html(custom_msg=None):
    if custom_msg:
        chars = list(custom_msg)
    else:
        msgs = [
            list("正在整理最新報價資料..."),
            list("大廚火速比價分析中..."),
        ]
        chars = random.choice(msgs)
    spans = "".join([f"<span style='animation-delay:{i * 0.06:.2f}s'>{c}</span>" for i, c in enumerate(chars)])
    return f"<div class='wave-text'>{spans}</div>"
