import io
import re
import time
from datetime import datetime
import pytz
import gspread
import pandas as pd
import streamlit as st
from gspread_formatting import cellFormat, color, format_cell_ranges
from googleapiclient.http import MediaIoBaseUpload

from modules.config import (
    clean_string,
    find_price_columns,
    identify_supplier,
    extract_date_from_filename,
)
from modules.google_db import (
    get_google_connection,
    get_drive_connection,
    fetch_all_google_data,
    _get_drive_folder_id,
)
from modules.anchor_engine import scan_pdf_with_anchors
from modules.pdf_parser import extract_robust_pool, extract_date_from_pdf_bytes
from modules.pdf_xray import normalize_spaced_price
from tabs.tab2_search import clear_cloud_search_cache


def render_tab1(ACTIVE_SUPPLIERS, HEADER_MAP, target_dict, cat_data, parsed_history, get_wavy_loading_html):
    st.subheader("📤 一鍵更新供應商報價單")
    st.caption("拖入 PDF 後會自動偵測供應商同報價日期，預覽確認後同步寫入 Google Sheets 母表、歷史紀錄及雲端 Drive。")

    hk_tz = pytz.timezone("Asia/Hong_Kong")
    default_date = datetime.now(hk_tz).date()

    # 先上傳檔案（放在 form 外以便即時自動偵測供應商與日期）
    uploaded_file = st.file_uploader("1️⃣ 上傳供應商 PDF 報價單", type="pdf", key="t1_pdf_upload")

    detected_sup = None
    detected_date = None
    uploaded_bytes_raw = None

    if uploaded_file is not None:
        uploaded_bytes_raw = uploaded_file.getvalue()
        detected_sup = identify_supplier(uploaded_file.name)
        if detected_sup not in ACTIVE_SUPPLIERS:
            detected_sup = None

        f_dt = extract_date_from_filename(uploaded_file.name)
        if f_dt != datetime.min:
            detected_date = f_dt.date()
        else:
            detected_date = extract_date_from_pdf_bytes(io.BytesIO(uploaded_bytes_raw))

        hints = []
        if detected_sup:
            hints.append(f"供應商：**{detected_sup}**")
        if detected_date:
            hints.append(f"報價日期：**{detected_date.strftime('%Y-%m-%d')}**")
        if hints:
            st.success("✨ 已自動偵測：" + " ｜ ".join(hints) + "（如有需要可於下方手動調整）")

    with st.form("upload_form", border=True):
        c1, c2, c3 = st.columns([1.4, 1.2, 1.4])
        default_sup_idx = ACTIVE_SUPPLIERS.index(detected_sup) if detected_sup in ACTIVE_SUPPLIERS else 0
        with c1:
            selected_supplier = st.selectbox("2️⃣ 供應商：", ACTIVE_SUPPLIERS, index=default_sup_idx)
        with c2:
            quote_date = st.date_input("3️⃣ 報價單日期：", value=detected_date or default_date)
        with c3:
            st.markdown("<div style='height:26px;'></div>", unsafe_allow_html=True)
            pure_cloud_mode = st.checkbox(
                "☁️ 純雲端歸檔（不改母表）",
                help="只上傳到 Google Drive 供搜尋頁／走勢頁盲掃，不修改 Google Sheets 母表。",
            )

        submit_upload = st.form_submit_button("🚀 開始解析並備份至雲端", type="primary", use_container_width=True)

    if submit_upload:
        if uploaded_file is None or not uploaded_bytes_raw:
            st.error("⚠️ 請先上傳 PDF 檔案！")
        else:
            targets = target_dict.get(selected_supplier, [])
            if not pure_cloud_mode and not targets:
                st.error(f"❌ Mapping 字典中找不到【{selected_supplier}】的產品。若這是全新系列，請勾選「☁️ 純雲端歸檔」。")
            else:
                loading_ph2 = st.empty()
                loading_ph2.markdown(get_wavy_loading_html("正在解析 PDF 並同步至 Google Drive..."), unsafe_allow_html=True)

                pdf_bytes = io.BytesIO(uploaded_bytes_raw)
                new_filename = f"{selected_supplier}_{quote_date.strftime('%Y-%m-%d')}.pdf"
                if pure_cloud_mode:
                    new_filename = f"{selected_supplier}(純雲端)_{quote_date.strftime('%Y-%m-%d')}.pdf"

                # 1. 上傳備份至 Google Drive
                try:
                    drive_service = get_drive_connection()
                    folder_id = _get_drive_folder_id()
                    pdf_bytes.seek(0)
                    safe_fname = new_filename.replace("'", "\\'")
                    query = f"name='{safe_fname}' and '{folder_id}' in parents and trashed=false"
                    existing_files = drive_service.files().list(
                        q=query,
                        fields="files(id)",
                        supportsAllDrives=True,
                        includeItemsFromAllDrives=True,
                    ).execute().get("files", [])
                    media = MediaIoBaseUpload(pdf_bytes, mimetype="application/pdf", resumable=False)

                    if existing_files:
                        drive_service.files().update(
                            fileId=existing_files[0]["id"],
                            media_body=media,
                            supportsAllDrives=True,
                        ).execute()
                        st.toast(f"🔄 同日檔案已覆蓋更新至雲端：{new_filename}")
                    else:
                        file_metadata = {"name": new_filename, "parents": [folder_id]}
                        drive_service.files().create(
                            body=file_metadata,
                            media_body=media,
                            fields="id",
                            supportsAllDrives=True,
                        ).execute()
                        st.toast(f"✅ 已備份至雲端：{new_filename}")
                    clear_cloud_search_cache()
                except Exception as e:
                    st.warning(f"💡 價錢解析會照常進行，但自動上傳 Google Drive 失敗（{e}），請稍後手動補傳。")

                if pure_cloud_mode:
                    loading_ph2.empty()
                    st.balloons()
                    st.success(f"🎉 **【{selected_supplier}】** 已以純雲端模式歸檔為 `{new_filename}`！現在可直接到搜尋頁或走勢頁查看。")
                    return

                # 2. 雙引擎解析（錨點引擎 + 統一深層救援池）
                pdf_bytes.seek(0)
                extracted_items = scan_pdf_with_anchors(pdf_bytes, targets, selected_supplier)

                pdf_bytes.seek(0)
                robust_pool = extract_robust_pool(pdf_bytes, selected_supplier)
                sku_to_raw = {t["sku"]: t["name"] for t in targets}
                for sku, raw_name in sku_to_raw.items():
                    if sku not in extracted_items or extracted_items[sku]["guessed_unit"] == "SOLD_OUT":
                        clean_target = clean_string(raw_name)
                        for c_raw, r_data in robust_pool.items():
                            if clean_target in c_raw or c_raw in clean_target:
                                price_val = normalize_spaced_price(r_data["price"])
                                if not price_val:
                                    continue
                                if price_val == "清" or "sold" in str(price_val).lower():
                                    extracted_items[sku] = {
                                        "raw_price": 0.0,
                                        "guessed_unit": "SOLD_OUT",
                                        "raw_name": r_data["raw_name"],
                                        "matched_line": "深層救援成功",
                                    }
                                else:
                                    nums = re.findall(r"\d+\.?\d*", str(price_val))
                                    if nums:
                                        p_f = float(nums[0])
                                        g_u = "KG" if "kg" in clean_string(str(r_data.get("unit", ""))) else "LB"
                                        extracted_items[sku] = {
                                            "raw_price": p_f,
                                            "guessed_unit": g_u,
                                            "raw_name": r_data["raw_name"],
                                            "matched_line": "深層救援成功",
                                        }
                                break

                history_lows = {}
                for x in parsed_history:
                    if x["sku"] not in history_lows or x["price"] < history_lows[x["sku"]]:
                        history_lows[x["sku"]] = x["price"]

                all_preview = []
                for sheet_name, all_vals in cat_data.items():
                    if not all_vals:
                        continue
                    lb_col, kg_col = find_price_columns(all_vals, selected_supplier, HEADER_MAP)

                    for row_idx, r in enumerate(all_vals):
                        if row_idx < 2 or not r:
                            continue
                        sku_db = str(r[0]).strip()
                        if not sku_db:
                            continue

                        is_correct = (
                            (sku_db.startswith("1") and sheet_name == "Beef")
                            or (sku_db.startswith("2") and sheet_name == "Pork")
                            or (sku_db.startswith("3") and sheet_name == "Chicken")
                            or (sku_db.startswith("4") and sheet_name == "Lamp")
                        )
                        if not is_correct:
                            continue

                        old_price_lb = None
                        if lb_col != -1 and lb_col - 1 < len(r):
                            old_val = str(r[lb_col - 1]).strip()
                            nums = re.findall(r"\d+\.?\d*", old_val)
                            if nums and float(nums[0]) > 0 and "sold out" not in old_val.lower():
                                old_price_lb = float(nums[0])

                        if sku_db in extracted_items:
                            data = extracted_items[sku_db]
                            raw_price = data["raw_price"]
                            unit = data["guessed_unit"]

                            if selected_supplier in ["形澧", "美亞"]:
                                m_line = str(data.get("matched_line", "")).strip()
                                if m_line and m_line != "-" and m_line != "深層救援成功":
                                    m_line = re.sub(r"(?<=\d)\s+(kg|g|lb|lbs|oz|包|件|箱|盒|碟|隻|條|塊)\b", r"\1", m_line, flags=re.IGNORECASE)
                                    m_line = re.sub(r"\s*([*xX])\s*", r"\1", m_line)
                                    tokens = re.split(r"\s+|\|", m_line)
                                    for token in reversed(tokens):
                                        tc = re.sub(r"[^0-9\.a-zA-Z\u4e00-\u9fa5]", "", token)
                                        if not tc:
                                            continue
                                        if re.search(r"(kg|g|lb|lbs|oz|pc|box|箱|件|包|條|盒|碟|隻|塊)$", tc.lower()):
                                            continue
                                        if re.match(r"^P\d+$", tc, re.IGNORECASE):
                                            continue
                                        if re.match(r"^\d+(?:\.\d+)?$", tc):
                                            val = float(tc)
                                            if val > 0:
                                                raw_price = val
                                                data["raw_price"] = raw_price
                                                break

                            status = "🆕 新增"
                            delta_str = "-"
                            is_anomaly = False
                            is_sold_out_detected = unit == "SOLD_OUT"

                            if is_sold_out_detected:
                                status = "🛑 斷貨 (清)"
                                data["price_lb"] = "Sold out"
                                sort_key = 2
                            else:
                                if old_price_lb is not None and old_price_lb > 0:
                                    old_price_kg = old_price_lb * 2.2046
                                    if abs(raw_price - old_price_lb) / old_price_lb < 0.30 and abs(raw_price - old_price_kg) / old_price_kg > 0.30:
                                        unit = "LB"
                                    elif abs(raw_price - old_price_kg) / old_price_kg < 0.30 and abs(raw_price - old_price_lb) / old_price_lb > 0.30:
                                        unit = "KG"
                                price_lb = raw_price if unit != "KG" else raw_price / 2.2046
                                data["price_lb"] = round(price_lb, 1)

                                if old_price_lb is not None:
                                    delta = data["price_lb"] - old_price_lb
                                    delta_pct = abs(delta) / old_price_lb if old_price_lb > 0 else 0
                                    if delta_pct > 0.05:
                                        status = "🚨 異常 (>5%)"
                                        is_anomaly = True
                                        delta_str = f"{'+' if delta > 0 else ''}{round(delta, 1)} ({delta_pct * 100:.1f}%)"
                                    elif delta > 0:
                                        status = "📈 升價"
                                        delta_str = f"+{round(delta, 1)}"
                                    elif delta < 0:
                                        status = "📉 降價"
                                        delta_str = f"{round(delta, 1)}"
                                    else:
                                        status = "➖ 無變動"
                                        delta_str = "0"

                                if data["price_lb"] > 0 and sku_db in history_lows and not is_anomaly:
                                    if data["price_lb"] <= history_lows[sku_db]:
                                        status += " 🔥低位"

                                if "🚨" in status:
                                    sort_key = 1
                                elif "➖" in status:
                                    sort_key = 4
                                else:
                                    sort_key = 3

                                if lb_col == -1:
                                    status = "⚠️ 母表無價錢欄位"

                            all_preview.append({
                                "✔️ 寫入": not is_anomaly and not is_sold_out_detected and lb_col != -1,
                                "🛑 斷貨": is_sold_out_detected,
                                "SKU": sku_db,
                                "產品原文": data["raw_name"],
                                "舊價(LB)": f"${old_price_lb}" if old_price_lb else "空",
                                "✏️ 手動新價(LB)": data["price_lb"] if not is_sold_out_detected else 0.0,
                                "變動狀態": status,
                                "差額": delta_str,
                                "追蹤行蹤": data["matched_line"],
                                "target_row": row_idx + 1,
                                "lb_col": lb_col,
                                "kg_col": kg_col,
                                "sheet_name": sheet_name,
                                "sort_key": sort_key,
                            })

                        elif old_price_lb is not None:
                            all_preview.append({
                                "✔️ 寫入": False,
                                "🛑 斷貨": True,
                                "SKU": sku_db,
                                "產品原文": "⚠️ 報價單中找不到此產品",
                                "舊價(LB)": f"${old_price_lb}",
                                "✏️ 手動新價(LB)": 0.0,
                                "變動狀態": "🛑 疑似下架/斷貨",
                                "差額": "-",
                                "追蹤行蹤": "-",
                                "target_row": row_idx + 1,
                                "lb_col": lb_col,
                                "kg_col": kg_col,
                                "sheet_name": sheet_name,
                                "sort_key": 5,
                            })

                st.session_state["preview_data"] = sorted(all_preview, key=lambda x: x["sort_key"])
                st.session_state["current_supplier"] = selected_supplier
                st.session_state["current_quote_date"] = quote_date.strftime("%Y-%m-%d")
                loading_ph2.empty()

    # ==========================================
    # 📋 預覽審核與批次寫入
    # ==========================================
    if st.session_state.get("preview_data") is not None:
        preview_list = st.session_state["preview_data"]
        df_preview = pd.DataFrame(preview_list)
        if len(df_preview) > 0:
            st.markdown("---")
            st.markdown(f"#### 📋 預覽審核：【{st.session_state['current_supplier']}】 ({st.session_state['current_quote_date']})")

            cnt_anom = sum(1 for x in preview_list if "🚨" in x["變動狀態"])
            cnt_down = sum(1 for x in preview_list if "📉" in x["變動狀態"])
            cnt_up = sum(1 for x in preview_list if "📈" in x["變動狀態"])
            cnt_so = sum(1 for x in preview_list if "🛑" in x["變動狀態"])

            k1, k2, k3, k4, k5 = st.columns(5)
            k1.metric("總計項目", len(preview_list))
            k2.metric("📉 降價", cnt_down)
            k3.metric("📈 升價", cnt_up)
            k4.metric("🚨 異常 (>5%)", cnt_anom)
            k5.metric("🛑 斷貨／下架", cnt_so)

            if any(r["lb_col"] == -1 for r in preview_list):
                st.error("⚠️ 警告：部分母表分頁找不到此供應商的『價錢欄位』，請檢查 Google Sheets 第一行表頭名稱。")

            col_btn1, col_btn2, col_btn3, _ = st.columns([1.2, 1.2, 1.2, 2.4])
            with col_btn1:
                if st.button("☑️ 全部勾選", key="t1_check", use_container_width=True):
                    for item in st.session_state["preview_data"]:
                        item["✔️ 寫入"] = True
                    st.rerun()
            with col_btn2:
                if st.button("☐ 全部取消", key="t1_uncheck", use_container_width=True):
                    for item in st.session_state["preview_data"]:
                        item["✔️ 寫入"] = False
                    st.rerun()
            with col_btn3:
                if st.button("🗑️ 清除預覽", key="t1_clear", use_container_width=True):
                    st.session_state["preview_data"] = None
                    st.rerun()

            edited_df = st.data_editor(
                df_preview,
                column_config={
                    "✔️ 寫入": st.column_config.CheckboxColumn("✔️ 寫入"),
                    "🛑 斷貨": st.column_config.CheckboxColumn("🛑 斷貨"),
                    "✏️ 手動新價(LB)": st.column_config.NumberColumn("✏️ 新價($/LB)", format="%.1f"),
                    "target_row": None,
                    "lb_col": None,
                    "kg_col": None,
                    "sheet_name": None,
                    "sort_key": None,
                },
                disabled=["SKU", "產品原文", "舊價(LB)", "變動狀態", "差額", "追蹤行蹤"],
                use_container_width=True,
                hide_index=True,
                height=500,
            )

            if st.button("💾 確認無誤，將『已勾選』資料寫入雲端母表", type="primary", key="t1_save", use_container_width=True):
                loading_ph3 = st.empty()
                loading_ph3.markdown(get_wavy_loading_html("正在同步寫入 Google Sheets 與歷史紀錄..."), unsafe_allow_html=True)

                gc, sh, _ = get_google_connection()
                history_records = []
                sys_today = datetime.now(hk_tz).strftime("%Y-%m-%d %H:%M:%S")
                quote_date_str = st.session_state["current_quote_date"]
                current_user = st.session_state.get("username", "未知用戶")
                history_records.append([sys_today, quote_date_str, st.session_state["current_supplier"], "系統紀錄", f"由 {current_user} 更新", "-", "-"])

                updates_by_sheet = {}
                formats_by_sheet = {}
                update_count = 0

                for _, row in edited_df.iterrows():
                    if not row["✔️ 寫入"] or row["lb_col"] == -1:
                        continue
                    update_count += 1
                    sn = row["sheet_name"]
                    updates_by_sheet.setdefault(sn, [])
                    formats_by_sheet.setdefault(sn, [])

                    bg_color = (
                        color(1.0, 0.6, 0.6) if "🚨" in row["變動狀態"]
                        else color(0.8, 1.0, 0.8) if "📉" in row["變動狀態"]
                        else color(1.0, 0.8, 0.8) if "📈" in row["變動狀態"]
                        else color(0.9, 0.9, 0.9) if "🛑" in row["變動狀態"]
                        else color(1.0, 0.95, 0.6)
                    )
                    fmt = cellFormat(backgroundColor=bg_color)

                    if row["🛑 斷貨"]:
                        val_lb, val_kg = "Sold out", "Sold out"
                    else:
                        manual_price = row["✏️ 手動新價(LB)"]
                        if pd.isna(manual_price) or float(manual_price) <= 0.0:
                            val_lb, val_kg = "Sold out", "Sold out"
                        else:
                            val_lb = float(manual_price)
                            val_kg = round(val_lb * 2.2046, 1)

                    if row["lb_col"] != -1:
                        cell_a1 = gspread.utils.rowcol_to_a1(row["target_row"], row["lb_col"])
                        updates_by_sheet[sn].append({"range": cell_a1, "values": [[val_lb]]})
                        formats_by_sheet[sn].append((cell_a1, fmt))
                    if row["kg_col"] != -1:
                        cell_a1 = gspread.utils.rowcol_to_a1(row["target_row"], row["kg_col"])
                        updates_by_sheet[sn].append({"range": cell_a1, "values": [[val_kg]]})
                        formats_by_sheet[sn].append((cell_a1, fmt))
                    history_records.append([sys_today, quote_date_str, st.session_state["current_supplier"], row["SKU"], row["產品原文"], val_lb, val_kg])

                if update_count > 0:
                    for sn in updates_by_sheet:
                        target_ws = sh.worksheet(sn)
                        if updates_by_sheet[sn]:
                            target_ws.batch_update(updates_by_sheet[sn])
                        if formats_by_sheet[sn]:
                            format_cell_ranges(target_ws, formats_by_sheet[sn])
                    sh.worksheet("History_Log").append_rows(history_records)
                    fetch_all_google_data.clear()
                    loading_ph3.empty()
                    st.balloons()
                    st.success(f"🎉 成功寫入 {update_count} 筆報價資料！")
                    st.session_state["preview_data"] = None
                    time.sleep(1.2)
                    st.rerun()
                else:
                    loading_ph3.empty()
                    st.warning("⚠️ 沒有勾選任何資料寫入。")
