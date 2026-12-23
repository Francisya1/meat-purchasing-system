import re
from datetime import datetime
import pandas as pd
import streamlit as st


def _sanitize_client_note(note_str: str) -> str:
    """移除括號內的供應商原文／成本資訊，避免誤傳給餐廳客戶"""
    if not note_str:
        return ""
    cleaned = re.sub(r"\(原文:.*?\)", "", str(note_str)).strip()
    return cleaned


def render_tab5():
    st.subheader("🛒 智能報價與利潤計算車")
    st.caption("雙擊表格即可即時雙向修改「售價」或「利潤 %」，支援一鍵複製乾淨客戶版報價單（自動隱藏供應商與成本）。")

    col_r1, col_r2, col_r3 = st.columns([2.2, 1.2, 1.2])
    with col_r1:
        restaurant_name = st.text_input(
            "🏢 報價對象（餐廳／客戶名稱）",
            value=st.session_state.get("quote_restaurant", ""),
            placeholder="例如：大快活、某某餐廳...",
        )
        st.session_state["quote_restaurant"] = restaurant_name
    with col_r2:
        quote_unit = st.radio("⚖️ 報價輸出單位", ["$/LB", "$/KG"], horizontal=True, key="t5_unit")
    with col_r3:
        st.markdown("<div style='height:26px;'></div>", unsafe_allow_html=True)
        if st.button("➕ 手動加入空白行", use_container_width=True):
            st.session_state["quote_cart"].append({
                "supplier": "手動輸入",
                "name": "新產品",
                "cost": 0.0,
                "final_price": 0.0,
                "profit_pct": 12.0,
                "profit_dollar": 0.0,
                "note": "",
                "internal_raw": "",
            })
            st.rerun()

    if not st.session_state.get("quote_cart"):
        st.info("📦 報價車目前是空的。請先到「🔍 日常搜尋格價」或「📈 價格走勢與入貨分析」加入產品，或按右上角手動新增。")
        return

    # 預處理與預設毛利初始化
    display_list = []
    for item in st.session_state["quote_cart"]:
        if item.get("final_price", 0.0) == 0.0 and float(item.get("cost", 0.0)) > 0:
            cost = float(item.get("cost", 0.0))
            pct = float(item.get("profit_pct", 12.0) or 12.0)
            fp = cost / (1 - (pct / 100.0)) if pct < 100 else cost
            item["profit_pct"] = round(pct, 2)
            item["final_price"] = round(fp, 2)
            item["profit_dollar"] = round(fp - cost, 2)
        display_item = {
            "🗑️ 刪除": False,
            "supplier": item.get("supplier", ""),
            "name": item.get("name", ""),
            "cost": float(item.get("cost", 0.0)),
            "final_price": float(item.get("final_price", 0.0)),
            "profit_pct": float(item.get("profit_pct", 0.0)),
            "profit_dollar": float(item.get("profit_dollar", 0.0)),
            "note": item.get("note", ""),
        }
        display_list.append(display_item)

    df_cart = pd.DataFrame(display_list)

    # 摘要 KPI 列
    valid_items = [x for x in display_list if x["final_price"] > 0 and x["cost"] > 0]
    loss_items = [x for x in valid_items if x["profit_dollar"] < 0]
    avg_margin = (sum(x["profit_pct"] for x in valid_items) / len(valid_items)) if valid_items else 0.0
    avg_profit_lb = (sum(x["profit_dollar"] for x in valid_items) / len(valid_items)) if valid_items else 0.0

    k1, k2, k3 = st.columns(3)
    k1.metric("報價項目數", f"{len(display_list)} 項")
    k2.metric("平均毛利率", f"{avg_margin:.1f}%")
    k3.metric("平均每磅實賺", f"${avg_profit_lb:.2f} / LB")

    if loss_items:
        loss_names = "、".join(x["name"] for x in loss_items)
        st.error(f"🚨 蝕本警示：以下項目售價低於成本，請檢查！→ **{loss_names}**")

    # 互動雙向編輯表格
    edited_df = st.data_editor(
        df_cart,
        column_config={
            "🗑️ 刪除": st.column_config.CheckboxColumn("🗑️"),
            "supplier": st.column_config.TextColumn("供應商"),
            "name": st.column_config.TextColumn("產品名稱"),
            "cost": st.column_config.NumberColumn("成本 ($/LB)", format="%.2f", min_value=0.0),
            "final_price": st.column_config.NumberColumn("🎯 最終售價 ($/LB)", format="%.2f", min_value=0.0, help="雙擊改售價自動反推利潤"),
            "profit_pct": st.column_config.NumberColumn("📊 毛利 (%)", format="%.1f", help="雙擊改毛利自動重算售價"),
            "profit_dollar": st.column_config.NumberColumn("💰 實賺 ($/LB)", disabled=True, format="%.2f"),
            "note": st.column_config.TextColumn("客戶備註/產地"),
        },
        use_container_width=True,
        hide_index=True,
        key="quote_cart_editor",
        height=max(200, len(df_cart) * 44 + 52),
    )

    # 即時雙向運算引擎（修正負利潤顯示 Bug）
    has_changes = False
    new_cart = []
    for idx, row in edited_df.iterrows():
        if row["🗑️ 刪除"]:
            has_changes = True
            continue

        old_item = st.session_state["quote_cart"][idx]
        cost = float(row["cost"]) if pd.notna(row["cost"]) else 0.0
        fp = float(row["final_price"]) if pd.notna(row["final_price"]) else 0.0
        pct = float(row["profit_pct"]) if pd.notna(row["profit_pct"]) else 0.0

        old_cost = float(old_item.get("cost", 0.0))
        old_fp = float(old_item.get("final_price", 0.0))
        old_pct = float(old_item.get("profit_pct", 0.0))

        if abs(pct - old_pct) > 1e-6:
            if pct >= 100:
                pct = 99.0
            fp = cost / (1 - (pct / 100.0)) if cost > 0 else 0.0
            has_changes = True
        elif abs(fp - old_fp) > 1e-6:
            pct = ((fp - cost) / fp * 100.0) if fp > 0 else 0.0
            has_changes = True
        elif abs(cost - old_cost) > 1e-6:
            safe_pct = min(old_pct, 99.0)
            fp = cost / (1 - (safe_pct / 100.0)) if cost > 0 else 0.0
            pct = safe_pct
            has_changes = True
        elif (
            row["supplier"] != old_item.get("supplier")
            or row["name"] != old_item.get("name")
            or row["note"] != old_item.get("note")
        ):
            has_changes = True

        # 真實實賺（負數照實顯示，不再隱藏成 0.0）
        pdol = fp - cost if (fp > 0 or cost > 0) else 0.0

        new_cart.append({
            "supplier": row["supplier"],
            "name": row["name"],
            "cost": round(cost, 2),
            "final_price": round(fp, 2),
            "profit_pct": round(pct, 2),
            "profit_dollar": round(pdol, 2),
            "note": row["note"],
            "internal_raw": old_item.get("internal_raw", ""),
        })

    if has_changes:
        st.session_state["quote_cart"] = new_cart
        st.rerun()

    c_bulk1, c_bulk2, c_bulk3 = st.columns([1.6, 1.4, 1.4])
    with c_bulk1:
        batch_margin = st.number_input("⚡ 一鍵統一套用毛利 (%)", min_value=1.0, max_value=90.0, value=12.0, step=1.0, key="t5_batch_margin")
    with c_bulk2:
        st.markdown("<div style='height:26px;'></div>", unsafe_allow_html=True)
        if st.button("套用到全部項目", use_container_width=True):
            for item in st.session_state["quote_cart"]:
                c = float(item["cost"])
                fp = c / (1 - (batch_margin / 100.0)) if c > 0 else 0.0
                item["profit_pct"] = round(batch_margin, 2)
                item["final_price"] = round(fp, 2)
                item["profit_dollar"] = round(fp - c, 2)
            st.rerun()
    with c_bulk3:
        st.markdown("<div style='height:26px;'></div>", unsafe_allow_html=True)
        if st.button("🧹 一鍵清空報價車", use_container_width=True):
            st.session_state["quote_cart"] = []
            st.rerun()

    # ==========================================
    # 📤 報價輸出區塊（一鍵複製 + CSV 下載）
    # ==========================================
    if any(item.get("final_price", 0) > 0 for item in st.session_state["quote_cart"]):
        st.markdown("---")
        target_name = restaurant_name.strip() if restaurant_name.strip() else "貴司"
        st.markdown(f"#### 📤 輸出報價單：{target_name}")

        mult = 2.2046 if quote_unit == "$/KG" else 1.0
        unit_suffix = "/ KG" if quote_unit == "$/KG" else "/ LB"

        export_data = []
        client_lines = [f"你好，以下是為【{target_name}】準備的最新報價（{datetime.now().strftime('%Y-%m-%d')}）：", ""]
        internal_lines = [f"【{target_name}】內部報價紀錄（{datetime.now().strftime('%Y-%m-%d')}）：", ""]

        for item in st.session_state["quote_cart"]:
            fp_out = round(item["final_price"] * mult, 1)
            cost_out = round(item["cost"] * mult, 1)
            prof_out = round(item["profit_dollar"] * mult, 1)
            clean_note = _sanitize_client_note(item.get("note", ""))
            note_disp = f" ({clean_note})" if clean_note else ""
            raw_hint = f" | 原文:{item['internal_raw']}" if item.get("internal_raw") else ""

            client_lines.append(f"▪️ {item['name']}{note_disp}：${fp_out:.1f} {unit_suffix}")
            internal_lines.append(
                f"▪️ 【{item['supplier']}】{item['name']}{note_disp} ➡️ 售 ${fp_out:.1f} "
                f"(成本 ${cost_out:.1f} / 實賺 ${prof_out:.1f} / 毛利 {item['profit_pct']:.1f}%{raw_hint})"
            )

            export_data.append({
                "供應商": item["supplier"],
                "產品名稱": item["name"],
                "客戶備註": clean_note,
                "供應商原文": item.get("internal_raw", ""),
                "成本 ($/LB)": item["cost"],
                "最終報價 ($/LB)": item["final_price"],
                "最終報價 ($/KG)": round(item["final_price"] * 2.2046, 1),
                "實賺 ($/LB)": item["profit_dollar"],
                "毛利 (%)": f"{item['profit_pct']:.1f}%",
            })

        client_lines.append("")
        client_lines.append("如有需要歡迎隨時落單或查詢，謝謝！")

        client_text = "\n".join(client_lines)
        internal_text = "\n".join(internal_lines)

        col_ex1, col_ex2 = st.columns(2)
        with col_ex1:
            st.markdown("💬 **發給客人的版本**（右上角一鍵複製，已隱藏供應商與成本）")
            st.code(client_text, language=None)
        with col_ex2:
            st.markdown("🔒 **內部留底版本**（含供應商、成本及毛利）")
            st.code(internal_text, language=None)

        csv_bytes = pd.DataFrame(export_data).to_csv(index=False, encoding="utf-8-sig")
        filename = f"內部報價紀錄_{target_name}_{datetime.now().strftime('%Y%m%d')}.csv"
        st.download_button(
            label="📥 下載內部 CSV 試算表（完整數據）",
            data=csv_bytes,
            file_name=filename,
            mime="text/csv",
            type="primary",
            use_container_width=True,
        )
