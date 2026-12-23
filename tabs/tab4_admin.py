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

from modules.config import clean_string, find_price_columns, identify_supplier
from modules.google_db import (
    get_google_connection,
    fetch_all_google_data,
    get_drive_connection,
    _get_drive_folder_id,
)
from modules.pdf_parser import extract_robust_pool
from tabs.tab2_search import clear_cloud_search_cache


def render_tab4(ACTIVE_SUPPLIERS, HEADER_MAP, target_dict, cat_data, ignore_dict, STATIC_DICT, get_wavy_loading_html):
    st.subheader("⚙️ 系統管理與防呆中心")
    st.caption("⚠️ 管理員專用工具：新品入庫 Mapping、異常價錢巡邏、幽靈錯價清理與黑名單維護。")

    all_db_options = ["請選擇對應產品..."]
    sku_std_map = {}
    for sn, vals in cat_data.items():
        if vals and len(vals) > 2:
            for r in vals[2:]:
                if not r:
                    continue
                sku = str(r[0]).strip()
                if not sku:
                    continue
                std_name = " ".join([str(r[i]).strip() for i in range(1, min(6, len(r))) if str(r[i]).strip()])
                all_db_options.append(f"[{sku}] {std_name}")
                sku_std_map[sku] = std_name

    adm1, adm2, adm3, adm4 = st.tabs([
        "📡 新品雷達 (Inbox)",
        "🚨 異常價與幽靈錯價",
        "🗂️ Mapping 總管",
        "🩺 體檢與黑名單",
    ])

    # ==========================================
    # 📡 子分頁 1: 智能新品雷達 (Inbox)
    # ==========================================
    with adm1:
        st.write("上傳報價單後自動找出「未入 Mapping 又唔喺黑名單」嘅新品，AI 建議對應 SKU，勾選即可一次過寫入。")
        with st.form("radar_form", border=True):
            col_r1, col_r2, col_r3 = st.columns([1.2, 1, 2])
            with col_r1:
                radar_sup = st.selectbox("選擇要掃描的供應商", ACTIVE_SUPPLIERS)
            with col_r2:
                hk_tz = pytz.timezone("Asia/Hong_Kong")
                radar_date = st.date_input("🗓️ 報價單日期", datetime.now(hk_tz))
            with col_r3:
                radar_file = st.file_uploader("上傳報價單進行深層掃描", type="pdf")
            submit_radar = st.form_submit_button("🚀 啟動新品雷達掃描", type="primary", use_container_width=True)

        if submit_radar and radar_file:
            st.session_state["radar_date_str"] = radar_date.strftime("%Y-%m-%d")
            radar_ph = st.empty()
            radar_ph.markdown(get_wavy_loading_html("正在深層掃描新品..."), unsafe_allow_html=True)

            pdf_bytes = io.BytesIO(radar_file.read())
            new_filename = f"{radar_sup}_{radar_date.strftime('%Y-%m-%d')}.pdf"
            try:
                drive_service = get_drive_connection()
                folder_id = _get_drive_folder_id()
                pdf_bytes.seek(0)
                safe_fname = new_filename.replace("'", "\\'")
                query = f"name='{safe_fname}' and '{folder_id}' in parents and trashed=false"
                existing_files = drive_service.files().list(
                    q=query, fields="files(id)", supportsAllDrives=True, includeItemsFromAllDrives=True
                ).execute().get("files", [])
                media = MediaIoBaseUpload(pdf_bytes, mimetype="application/pdf", resumable=False)
                if existing_files:
                    drive_service.files().update(fileId=existing_files[0]["id"], media_body=media, supportsAllDrives=True).execute()
                else:
                    drive_service.files().create(
                        body={"name": new_filename, "parents": [folder_id]}, media_body=media, fields="id", supportsAllDrives=True
                    ).execute()
                clear_cloud_search_cache()
            except Exception:
                pass

            pdf_bytes.seek(0)
            robust_pool = extract_robust_pool(pdf_bytes, radar_sup)
            existing_mappings = [clean_string(m["name"]) for m in target_dict.get(radar_sup, []) if len(clean_string(m["name"])) > 1]
            ignored_items = [clean_string(ig) for ig in ignore_dict.get(radar_sup, []) if len(clean_string(ig)) > 1]

            unmapped_items = []
            for c_raw, r_data in robust_pool.items():
                is_mapped = any(
                    em == c_raw or (len(em) >= 4 and len(c_raw) >= 4 and (em in c_raw or c_raw in em))
                    for em in existing_mappings
                )
                is_ignored = any(
                    ig == c_raw or (len(ig) >= 3 and len(c_raw) >= 3 and (ig in c_raw or c_raw in ig))
                    for ig in ignored_items
                )

                if not is_mapped and not is_ignored:
                    price_val = r_data["price"]
                    if price_val == "清" or "sold" in str(price_val).lower():
                        price_num = 0.0
                        preview_price = "Sold out (清)"
                    else:
                        nums = re.findall(r"\d+\.?\d*", str(price_val))
                        if nums:
                            price_num = float(nums[0])
                            if "kg" in clean_string(str(r_data.get("unit", ""))):
                                price_num = price_num / 2.2046
                            price_num = round(price_num, 1)
                            preview_price = f"${price_num} / LB"
                        else:
                            price_num = 0.0
                            preview_price = "無價錢"

                    best_match = "請選擇對應產品..."
                    max_score = 0
                    for opt in all_db_options[1:]:
                        opt_clean = clean_string(opt.split("]")[-1])
                        score = 0
                        opt_words = [clean_string(w) for w in opt.split("]")[-1].split() if clean_string(w)] or [opt_clean]
                        for w in opt_words:
                            if w in c_raw:
                                score += len(w) * 2
                        for key, aliases in STATIC_DICT.items():
                            all_terms = [key] + aliases
                            if any(clean_string(t) in c_raw for t in all_terms) and any(clean_string(t) in opt_clean for t in all_terms):
                                score += 10
                        if score > max_score:
                            max_score = score
                            best_match = opt

                    unmapped_items.append({
                        "✔️ 寫入 Mapping": False,
                        "報價單原文": r_data["raw_name"],
                        "對應母表產品 (AI建議)": best_match,
                        "✏️ 手動新價(LB)": price_num,
                        "👀 系統試抓價錢": preview_price,
                    })

            radar_ph.empty()
            if not unmapped_items:
                st.success("🎉 太棒了！這份報價單裡的所有產品都已經被 Mapping 或加入黑名單！")
                st.session_state["inbox_data"] = None
            else:
                unique_unmapped = {item["報價單原文"]: item for item in unmapped_items}.values()
                st.session_state["inbox_data"] = list(unique_unmapped)
                st.session_state["radar_sup"] = radar_sup

        if st.session_state.get("inbox_data"):
            st.warning(f"📥 發現 **{len(st.session_state['inbox_data'])}** 個未追蹤產品（供應商：{st.session_state.get('radar_sup')}）")
            c1, c2, _ = st.columns([1.2, 1.2, 3])
            with c1:
                if st.button("☑️ 全部勾選", key="t4_check", use_container_width=True):
                    for item in st.session_state["inbox_data"]:
                        item["✔️ 寫入 Mapping"] = True
                    st.rerun()
            with c2:
                if st.button("☐ 全部取消", key="t4_uncheck", use_container_width=True):
                    for item in st.session_state["inbox_data"]:
                        item["✔️ 寫入 Mapping"] = False
                    st.rerun()

            inbox_df = pd.DataFrame(st.session_state["inbox_data"])
            edited_inbox = st.data_editor(
                inbox_df[["✔️ 寫入 Mapping", "報價單原文", "對應母表產品 (AI建議)", "✏️ 手動新價(LB)", "👀 系統試抓價錢"]],
                column_config={
                    "✔️ 寫入 Mapping": st.column_config.CheckboxColumn("✔️ 寫入"),
                    "報價單原文": st.column_config.TextColumn("報價單原文", disabled=True),
                    "對應母表產品 (AI建議)": st.column_config.SelectboxColumn("對應母表產品", options=all_db_options),
                    "✏️ 手動新價(LB)": st.column_config.NumberColumn("✏️ 新價(LB)", format="%.1f", min_value=0.0),
                    "👀 系統試抓價錢": st.column_config.TextColumn("系統試抓", disabled=True),
                },
                use_container_width=True,
                hide_index=True,
                height=460,
            )

            if st.button("💾 將打勾項目寫入 Mapping 並更新價錢", type="primary", key="t4_save", use_container_width=True):
                loading_ph5 = st.empty()
                loading_ph5.markdown(get_wavy_loading_html("正在寫入 Mapping 與母表價錢..."), unsafe_allow_html=True)
                gc, sh, _ = get_google_connection()
                map_ws = sh.worksheet("Mapping")
                map_adds, updates_by_sheet, formats_by_sheet, history_records = [], {}, {}, []
                sys_today = datetime.now(pytz.timezone("Asia/Hong_Kong")).strftime("%Y-%m-%d %H:%M:%S")
                quote_date_str = st.session_state.get("radar_date_str", sys_today.split()[0])

                for _, row in edited_inbox.iterrows():
                    if not row["✔️ 寫入 Mapping"]:
                        continue
                    raw_name = row["報價單原文"]
                    selected_sku_str = row["對應母表產品 (AI建議)"]
                    manual_price = row["✏️ 手動新價(LB)"]
                    if "請選擇" in selected_sku_str:
                        loading_ph5.empty()
                        st.error(f"❌ 產品 `{raw_name}` 未指定對應母表產品！")
                        st.stop()
                    match = re.search(r"\[(.*?)\]", selected_sku_str)
                    if match:
                        pure_sku = match.group(1)
                        map_adds.append([st.session_state["radar_sup"], raw_name, pure_sku])
                        if pd.notna(manual_price) and float(manual_price) > 0:
                            val_lb = float(manual_price)
                            val_kg = round(val_lb * 2.2046, 1)
                            target_sn, target_row_idx = None, -1
                            for sn, vals in cat_data.items():
                                for r_idx, r in enumerate(vals):
                                    if r_idx >= 2 and r and str(r[0]).strip() == pure_sku:
                                        target_sn, target_row_idx = sn, r_idx + 1
                                        break
                                if target_sn:
                                    break
                            if target_sn:
                                lb_col, kg_col = find_price_columns(cat_data[target_sn], st.session_state["radar_sup"], HEADER_MAP)
                                fmt = cellFormat(backgroundColor=color(1.0, 0.95, 0.6))
                                if lb_col != -1:
                                    c_a1 = gspread.utils.rowcol_to_a1(target_row_idx, lb_col)
                                    updates_by_sheet.setdefault(target_sn, []).append({"range": c_a1, "values": [[val_lb]]})
                                    formats_by_sheet.setdefault(target_sn, []).append((c_a1, fmt))
                                if kg_col != -1:
                                    c_a1 = gspread.utils.rowcol_to_a1(target_row_idx, kg_col)
                                    updates_by_sheet.setdefault(target_sn, []).append({"range": c_a1, "values": [[val_kg]]})
                                    formats_by_sheet.setdefault(target_sn, []).append((c_a1, fmt))
                                history_records.append([sys_today, quote_date_str, st.session_state["radar_sup"], pure_sku, raw_name, val_lb, val_kg])

                if map_adds:
                    map_ws.append_rows(map_adds)
                for sn, upds in updates_by_sheet.items():
                    ws = sh.worksheet(sn)
                    ws.batch_update(upds)
                    if formats_by_sheet.get(sn):
                        format_cell_ranges(ws, formats_by_sheet[sn])
                if history_records:
                    sh.worksheet("History_Log").append_rows(history_records)
                if map_adds or updates_by_sheet:
                    fetch_all_google_data.clear()
                    loading_ph5.empty()
                    st.balloons()
                    st.success(f"🎉 成功新增 {len(map_adds)} 筆 Mapping！")
                    st.session_state["inbox_data"] = None
                    time.sleep(1.5)
                    st.rerun()

    # ==========================================
    # 🚨 子分頁 2: 異常價錢與幽靈錯價
    # ==========================================
    with adm2:
        check_mode = st.radio(
            "選擇巡邏模式：",
            ["🎯 同行平均值異常 (>15%)", "📈 歷史暴漲暴跌 / 極端價 (>40%)", "🧹 幽靈陳年錯價 (>5期未更新)"],
            horizontal=True,
            key="t4_anom_mode",
        )
        st.markdown("---")

        # --- 模式 A: 同行平均值異常 ---
        if check_mode == "🎯 同行平均值異常 (>15%)":
            if st.button("🔍 掃描全庫同行價格異常", type="primary", use_container_width=True):
                ph = st.empty()
                ph.markdown(get_wavy_loading_html("正在比對同行平均價..."), unsafe_allow_html=True)
                gc, sh, _ = get_google_connection()
                try:
                    mapping_data_raw = sh.worksheet("Mapping").get_all_records()
                except Exception:
                    mapping_data_raw = []
                map_lookup = {}
                for idx, r in enumerate(mapping_data_raw):
                    sup = str(r.get("供應商", "")).strip()
                    sku = str(r.get("對應SKU", "")).strip()
                    raw = str(r.get("供應商原文", "")).strip()
                    if sup and sku and raw:
                        map_lookup.setdefault((sup, sku), []).append({"raw": raw, "row": idx + 2})

                anomalies = []
                for sn, vals in cat_data.items():
                    if not vals:
                        continue
                    sup_cols = {s: find_price_columns(vals, s, HEADER_MAP)[0] - 1 for s in HEADER_MAP}
                    for r in vals[2:]:
                        if not r:
                            continue
                        sku = str(r[0]).strip()
                        std_name = " ".join([str(r[i]).strip() for i in range(1, min(6, len(r))) if str(r[i]).strip()])
                        prices = {}
                        for sup, col_idx in sup_cols.items():
                            if col_idx >= 0 and col_idx < len(r):
                                p_str = str(r[col_idx]).strip()
                                nums = re.findall(r"\d+\.?\d*", p_str)
                                if nums and float(nums[0]) > 0 and "sold out" not in p_str.lower():
                                    prices[sup] = float(nums[0])
                        if len(prices) >= 2:
                            avg_p = sum(prices.values()) / len(prices)
                            for sup, p in prices.items():
                                diff_pct = (p - avg_p) / avg_p
                                if abs(diff_pct) >= 0.15:
                                    status = f"🔴 貴 {diff_pct * 100:.1f}%" if diff_pct > 0 else f"🔵 平 {abs(diff_pct) * 100:.1f}%"
                                    for info in map_lookup.get((sup, sku), []):
                                        anomalies.append({
                                            "🗑️ 刪除": False, "✔️ 修正": False,
                                            "供應商": sup, "報價單原文": info["raw"],
                                            "原綁定 SKU": f"[{sku}] {std_name}",
                                            "該行平均價": avg_p, "異常價錢": p, "系統判定": status,
                                            "🔄 重新綁定至 (新SKU)": "請選擇對應產品...", "✏️ 手動修正價(LB)": None,
                                            "excel_row": info["row"], "pure_sku": sku,
                                        })
                ph.empty()
                if anomalies:
                    st.session_state["anomaly_data"] = sorted(anomalies, key=lambda x: abs(float(x["異常價錢"]) - float(x["該行平均價"])), reverse=True)
                else:
                    st.success("✅ 全庫沒有發現偏離超過 15% 的異常價錢！")
                    st.session_state["anomaly_data"] = None

            if st.session_state.get("anomaly_data"):
                df_anom = pd.DataFrame(st.session_state["anomaly_data"])
                df_anom["該行平均價"] = df_anom["該行平均價"].apply(lambda x: f"${x:.1f}")
                df_anom["異常價錢"] = df_anom["異常價錢"].apply(lambda x: f"${x:.1f}")
                edited_anom = st.data_editor(
                    df_anom,
                    column_config={
                        "🗑️ 刪除": st.column_config.CheckboxColumn("🗑️ 刪除"),
                        "✔️ 修正": st.column_config.CheckboxColumn("✔️ 修正"),
                        "供應商": st.column_config.TextColumn(disabled=True),
                        "報價單原文": st.column_config.TextColumn(disabled=True),
                        "原綁定 SKU": st.column_config.TextColumn(disabled=True),
                        "該行平均價": st.column_config.TextColumn(disabled=True),
                        "異常價錢": st.column_config.TextColumn(disabled=True),
                        "系統判定": st.column_config.TextColumn(disabled=True),
                        "🔄 重新綁定至 (新SKU)": st.column_config.SelectboxColumn("重新綁定", options=all_db_options),
                        "✏️ 手動修正價(LB)": st.column_config.NumberColumn("手動修正價", format="%.1f"),
                        "excel_row": None, "pure_sku": None,
                    },
                    use_container_width=True, hide_index=True, height=400,
                )
                if st.button("💾 執行同行異常修正", type="primary", key="fix_anom"):
                    ph = st.empty()
                    ph.markdown(get_wavy_loading_html("正在更新異常項目..."), unsafe_allow_html=True)
                    gc, sh, _ = get_google_connection()
                    mapping_ws = sh.worksheet("Mapping")
                    cells_to_update, rows_to_delete, price_upd_dict = [], [], {}
                    for _, row in edited_anom.iterrows():
                        tr = row.get("excel_row", -1)
                        if tr == -1:
                            continue
                        if row.get("🗑️ 刪除", False):
                            rows_to_delete.append(int(tr))
                        elif row.get("✔️ 修正", False):
                            pure_sku = row.get("pure_sku", "")
                            new_sku_full = row.get("🔄 重新綁定至 (新SKU)", "")
                            if "請選擇" not in new_sku_full and new_sku_full.strip():
                                m = re.search(r"\[(.*?)\]", new_sku_full)
                                if m:
                                    pure_sku = m.group(1)
                                    cells_to_update.append({"range": gspread.utils.rowcol_to_a1(int(tr), 3), "values": [[pure_sku]]})
                            new_price = row.get("✏️ 手動修正價(LB)")
                            if pd.notna(new_price) and float(new_price) > 0:
                                v_lb = float(new_price)
                                v_kg = round(v_lb * 2.2046, 1)
                                for sn, vals in cat_data.items():
                                    for r_idx, cv in enumerate(vals):
                                        if r_idx >= 2 and cv and str(cv[0]).strip() == pure_sku:
                                            lb_col, kg_col = find_price_columns(vals, row["供應商"], HEADER_MAP)
                                            if lb_col != -1:
                                                price_upd_dict.setdefault(sn, []).append({"range": gspread.utils.rowcol_to_a1(r_idx + 1, lb_col), "values": [[v_lb]]})
                                            if kg_col != -1:
                                                price_upd_dict.setdefault(sn, []).append({"range": gspread.utils.rowcol_to_a1(r_idx + 1, kg_col), "values": [[v_kg]]})
                                            break
                    for r in sorted(set(rows_to_delete), reverse=True):
                        mapping_ws.delete_rows(r)
                    if cells_to_update:
                        mapping_ws.batch_update(cells_to_update)
                    for sn, upds in price_upd_dict.items():
                        sh.worksheet(sn).batch_update(upds)
                    if rows_to_delete or cells_to_update or price_upd_dict:
                        fetch_all_google_data.clear()
                        ph.empty()
                        st.balloons()
                        st.session_state["anomaly_data"] = None
                        time.sleep(1.2)
                        st.rerun()

        # --- 模式 B: 歷史暴漲暴跌 ---
        elif check_mode == "📈 歷史暴漲暴跌 / 極端價 (>40%)":
            if st.button("🚀 執行絕對歷史價格大掃描", type="primary", use_container_width=True):
                ph = st.empty()
                ph.markdown(get_wavy_loading_html("正在核對歷史均價基準..."), unsafe_allow_html=True)
                gc, sh, _ = get_google_connection()
                try:
                    hist_raw = sh.worksheet("History_Log").get_all_values()
                except Exception:
                    hist_raw = []
                sku_hist = {}
                for hr in hist_raw[1:]:
                    if len(hr) >= 6:
                        try:
                            sku = str(hr[3] if len(hr) >= 7 else hr[2]).strip()
                            p = float(hr[5] if len(hr) >= 7 else hr[4])
                            if p > 0:
                                sku_hist.setdefault(sku, []).append(p)
                        except Exception:
                            pass
                hist_baseline = {k: sum(v) / len(v) for k, v in sku_hist.items() if v}

                abs_anomalies = []
                for sn, vals in cat_data.items():
                    if not vals:
                        continue
                    sup_cols = {s: find_price_columns(vals, s, HEADER_MAP)[0] - 1 for s in HEADER_MAP}
                    for r in vals[2:]:
                        if not r:
                            continue
                        sku = str(r[0]).strip()
                        std_name = " ".join([str(r[i]).strip() for i in range(1, min(6, len(r))) if str(r[i]).strip()])
                        for sup, col_idx in sup_cols.items():
                            if col_idx >= 0 and col_idx < len(r):
                                p_str = str(r[col_idx]).strip()
                                nums = re.findall(r"\d+\.?\d*", p_str)
                                if nums and float(nums[0]) > 0 and "sold out" not in p_str.lower():
                                    cur_p = float(nums[0])
                                    is_a, msg, ref = False, "", ""
                                    if cur_p < 3.0 or cur_p > 300.0:
                                        is_a, msg, ref = True, "⚠️ 極端異常價", "$3~$300 常理範圍"
                                    elif sku in hist_baseline:
                                        bl = hist_baseline[sku]
                                        diff = (cur_p - bl) / bl
                                        if abs(diff) >= 0.40:
                                            is_a = True
                                            msg = f"📈 暴漲 {diff * 100:.0f}%" if diff > 0 else f"📉 暴跌 {abs(diff) * 100:.0f}%"
                                            ref = f"歷史均價 ${bl:.1f}"
                                    if is_a:
                                        abs_anomalies.append({
                                            "✔️ 修正價錢": False, "供應商": sup,
                                            "SKU 與 品名": f"[{sku}] {std_name}",
                                            "當前錯誤價": cur_p, "參考基準": ref, "警報原因": msg,
                                            "✏️ 手動修正價(LB)": cur_p, "pure_sku": sku,
                                        })
                ph.empty()
                if abs_anomalies:
                    st.session_state["abs_anom_data"] = abs_anomalies
                else:
                    st.success("✅ 全庫價錢都在合理歷史區間內！")
                    st.session_state["abs_anom_data"] = None

            if st.session_state.get("abs_anom_data"):
                df_abs = pd.DataFrame(st.session_state["abs_anom_data"])
                df_abs["當前錯誤價"] = df_abs["當前錯誤價"].apply(lambda x: f"${x:.1f}")
                edited_abs = st.data_editor(
                    df_abs,
                    column_config={
                        "✔️ 修正價錢": st.column_config.CheckboxColumn("✔️ 修正"),
                        "供應商": st.column_config.TextColumn(disabled=True),
                        "SKU 與 品名": st.column_config.TextColumn(disabled=True),
                        "當前錯誤價": st.column_config.TextColumn(disabled=True),
                        "參考基準": st.column_config.TextColumn(disabled=True),
                        "警報原因": st.column_config.TextColumn(disabled=True),
                        "✏️ 手動修正價(LB)": st.column_config.NumberColumn("手動修正價", format="%.1f"),
                        "pure_sku": None,
                    },
                    use_container_width=True, hide_index=True, height=400,
                )
                if st.button("💾 執行歷史異常價錢修正", type="primary", key="fix_abs"):
                    ph = st.empty()
                    ph.markdown(get_wavy_loading_html("正在修正價錢..."), unsafe_allow_html=True)
                    gc, sh, _ = get_google_connection()
                    price_upd_dict = {}
                    for _, row in edited_abs.iterrows():
                        if row.get("✔️ 修正價錢", False):
                            new_p = row.get("✏️ 手動修正價(LB)")
                            pure_sku = row.get("pure_sku", "")
                            sup = row.get("供應商", "")
                            if pd.notna(new_p) and float(new_p) > 0 and pure_sku:
                                v_lb = float(new_p)
                                v_kg = round(v_lb * 2.2046, 1)
                                for sn, vals in cat_data.items():
                                    for r_idx, cv in enumerate(vals):
                                        if r_idx >= 2 and cv and str(cv[0]).strip() == pure_sku:
                                            lb_col, kg_col = find_price_columns(vals, sup, HEADER_MAP)
                                            if lb_col != -1:
                                                price_upd_dict.setdefault(sn, []).append({"range": gspread.utils.rowcol_to_a1(r_idx + 1, lb_col), "values": [[v_lb]]})
                                            if kg_col != -1:
                                                price_upd_dict.setdefault(sn, []).append({"range": gspread.utils.rowcol_to_a1(r_idx + 1, kg_col), "values": [[v_kg]]})
                                            break
                    if price_upd_dict:
                        for sn, upds in price_upd_dict.items():
                            sh.worksheet(sn).batch_update(upds)
                        fetch_all_google_data.clear()
                        ph.empty()
                        st.balloons()
                        st.session_state["abs_anom_data"] = None
                        time.sleep(1.2)
                        st.rerun()
                    else:
                        ph.empty()
                        st.warning("⚠️ 沒有勾選任何修正項目。")

        # --- 模式 C: 幽靈陳年錯價 ---
        else:
            if st.button("🚀 執行幽靈錯價大掃除", type="primary", use_container_width=True):
                ph = st.empty()
                ph.markdown(get_wavy_loading_html("正在搜尋陳年幽靈錯價..."), unsafe_allow_html=True)
                gc, sh, _ = get_google_connection()
                try:
                    hist_raw = sh.worksheet("History_Log").get_all_values()
                except Exception:
                    hist_raw = []
                sup_updates = {}
                for hr in hist_raw[1:]:
                    if len(hr) >= 6:
                        sup = hr[2] if len(hr) >= 7 else hr[1]
                        d_val = hr[1] if len(hr) >= 7 and re.match(r"\d{4}-\d{2}-\d{2}", hr[1]) else hr[0].split()[0]
                        sku = str(hr[3] if len(hr) >= 7 else hr[2]).strip()
                        sup_updates.setdefault(sup, {}).setdefault(d_val, set()).add(sku)
                top5_dates = {sup: sorted(dates.keys(), reverse=True)[:5] for sup, dates in sup_updates.items()}

                ghost_anomalies = []
                for sn, vals in cat_data.items():
                    if not vals:
                        continue
                    sup_cols = {s: find_price_columns(vals, s, HEADER_MAP)[0] - 1 for s in HEADER_MAP}
                    for r_idx, r in enumerate(vals):
                        if r_idx < 2 or not r or not str(r[0]).strip():
                            continue
                        sku = str(r[0]).strip()
                        std_name = " ".join([str(r[i]).strip() for i in range(1, min(6, len(r))) if str(r[i]).strip()])
                        prices = {}
                        for sup, col_idx in sup_cols.items():
                            if col_idx >= 0 and col_idx < len(r):
                                p_str = str(r[col_idx]).strip()
                                nums = re.findall(r"\d+\.?\d*", p_str)
                                if nums and float(nums[0]) > 0 and "sold out" not in p_str.lower():
                                    prices[sup] = float(nums[0])
                        for sup, p in prices.items():
                            recent = any(sku in sup_updates[sup][d] for d in top5_dates.get(sup, [])) if sup in top5_dates else True
                            if not recent:
                                others = [v for s, v in prices.items() if s != sup]
                                if others:
                                    avg_o = sum(others) / len(others)
                                    diff = (p - avg_o) / avg_o
                                    if abs(diff) >= 0.20:
                                        ghost_anomalies.append({
                                            "✔️ 確認清除": False, "供應商": sup,
                                            "SKU 與 品名": f"[{sku}] {std_name}",
                                            "幽靈錯價": p, "同行平均價": avg_o,
                                            "系統判定": f"沉寂 >5 期且偏離 {abs(diff) * 100:.0f}%",
                                            "target_row": r_idx + 1, "sheet_name": sn,
                                        })
                ph.empty()
                if ghost_anomalies:
                    st.session_state["ghost_data"] = sorted(ghost_anomalies, key=lambda x: abs(x["幽靈錯價"] - x["同行平均價"]), reverse=True)
                else:
                    st.success("✅ 沒有發現符合條件的幽靈錯價！")
                    st.session_state["ghost_data"] = None

            if st.session_state.get("ghost_data"):
                df_g = pd.DataFrame(st.session_state["ghost_data"])
                df_g["幽靈錯價"] = df_g["幽靈錯價"].apply(lambda x: f"${x:.1f}")
                df_g["同行平均價"] = df_g["同行平均價"].apply(lambda x: f"${x:.1f}")
                edited_g = st.data_editor(
                    df_g,
                    column_config={
                        "✔️ 確認清除": st.column_config.CheckboxColumn("✔️ 清除"),
                        "供應商": st.column_config.TextColumn(disabled=True),
                        "SKU 與 品名": st.column_config.TextColumn(disabled=True),
                        "幽靈錯價": st.column_config.TextColumn(disabled=True),
                        "同行平均價": st.column_config.TextColumn(disabled=True),
                        "系統判定": st.column_config.TextColumn(disabled=True),
                        "target_row": None, "sheet_name": None,
                    },
                    use_container_width=True, hide_index=True, height=400,
                )
                if st.button("💾 將勾選項目標記為 Sold out", type="primary", key="fix_ghost"):
                    ph = st.empty()
                    ph.markdown(get_wavy_loading_html("正在清除幽靈錯價..."), unsafe_allow_html=True)
                    gc, sh, _ = get_google_connection()
                    upds_by_sn = {}
                    cnt = 0
                    for _, row in edited_g.iterrows():
                        if row.get("✔️ 確認清除", False):
                            sn = row.get("sheet_name", "")
                            r_idx = row.get("target_row", -1)
                            if sn in cat_data and r_idx != -1:
                                lb_col, kg_col = find_price_columns(cat_data[sn], row["供應商"], HEADER_MAP)
                                if lb_col != -1:
                                    upds_by_sn.setdefault(sn, []).append({"range": gspread.utils.rowcol_to_a1(r_idx, lb_col), "values": [["Sold out"]]})
                                if kg_col != -1:
                                    upds_by_sn.setdefault(sn, []).append({"range": gspread.utils.rowcol_to_a1(r_idx, kg_col), "values": [["Sold out"]]})
                                cnt += 1
                    if cnt > 0:
                        for sn, upds in upds_by_sn.items():
                            sh.worksheet(sn).batch_update(upds)
                        fetch_all_google_data.clear()
                        ph.empty()
                        st.balloons()
                        st.session_state["ghost_data"] = None
                        time.sleep(1.2)
                        st.rerun()
                    else:
                        ph.empty()
                        st.warning("⚠️ 沒有勾選任何要清除的項目。")

    # ==========================================
    # 🗂️ 子分頁 3: Mapping 總管
    # ==========================================
    with adm3:
        m_tab1, m_tab2 = st.tabs(["🤖 AI 語意錯綁偵測", "🔍 手動全庫搜尋"])
        with m_tab1:
            if st.button("🚀 執行 AI 語意巡邏", type="primary", use_container_width=True):
                ph = st.empty()
                ph.markdown(get_wavy_loading_html("正在巡邏 Mapping 語意..."), unsafe_allow_html=True)
                gc, sh, _ = get_google_connection()
                try:
                    mapping_raw = sh.worksheet("Mapping").get_all_records()
                except Exception:
                    mapping_raw = []
                sus_list = []
                stop_chars = set("巴西美國澳洲紐西蘭中國阿根廷日本急凍冷藏新鮮廠牌kglb磅件箱x*1234567890. -/")
                for idx, row in enumerate(mapping_raw):
                    sup = str(row.get("供應商", "")).strip()
                    raw = str(row.get("供應商原文", "")).strip()
                    sku = str(row.get("對應SKU", "")).strip()
                    std_name = sku_std_map.get(sku, "")
                    if not std_name:
                        continue
                    c_raw = clean_string(raw)
                    c_std = clean_string(std_name)
                    is_sus, reason = False, ""
                    main_keys = [(k, al) for k, al in STATIC_DICT.items() if k in c_std or any(a in c_std for a in al)]
                    if main_keys:
                        if not any(k in c_raw or any(a in c_raw for a in al) for k, al in main_keys):
                            is_sus, reason = True, "關鍵字完全不符 (語意衝突)"
                    else:
                        s_std, s_raw = set(c_std) - stop_chars, set(c_raw) - stop_chars
                        if s_std and s_raw and not (s_std & s_raw):
                            is_sus, reason = True, "零文字重疊 (疑似錯綁)"
                    if is_sus:
                        sus_list.append({
                            "🗑️ 刪除": False, "✔️ 修正 SKU": False,
                            "供應商": sup, "報價單原文": raw, "原綁定 SKU": f"[{sku}] {std_name}",
                            "系統判定": f"🚨 {reason}", "🔄 重新綁定至 (新SKU)": "請選擇對應產品...", "excel_row": idx + 2,
                        })
                ph.empty()
                if sus_list:
                    st.session_state["semantic_data"] = sus_list
                else:
                    st.success("✅ Mapping 語意巡邏全部合理！")
                    st.session_state["semantic_data"] = None

            if st.session_state.get("semantic_data"):
                edited_sem = st.data_editor(
                    pd.DataFrame(st.session_state["semantic_data"]),
                    column_config={
                        "🗑️ 刪除": st.column_config.CheckboxColumn("🗑️"),
                        "✔️ 修正 SKU": st.column_config.CheckboxColumn("✔️ 修正"),
                        "供應商": st.column_config.TextColumn(disabled=True),
                        "報價單原文": st.column_config.TextColumn(disabled=True),
                        "原綁定 SKU": st.column_config.TextColumn(disabled=True),
                        "系統判定": st.column_config.TextColumn(disabled=True),
                        "🔄 重新綁定至 (新SKU)": st.column_config.SelectboxColumn("重新綁定", options=all_db_options),
                        "excel_row": None,
                    },
                    use_container_width=True, hide_index=True, height=400,
                )
                if st.button("💾 執行語意修正", type="primary", key="fix_sem_map"):
                    gc, sh, _ = get_google_connection()
                    map_ws = sh.worksheet("Mapping")
                    c_upd, r_del = [], []
                    for _, row in edited_sem.iterrows():
                        tr = row.get("excel_row", -1)
                        if tr == -1:
                            continue
                        if row.get("🗑️ 刪除", False):
                            r_del.append(int(tr))
                        elif row.get("✔️ 修正 SKU", False):
                            ns = row.get("🔄 重新綁定至 (新SKU)", "")
                            m = re.search(r"\[(.*?)\]", ns)
                            if "請選擇" not in ns and m:
                                c_upd.append({"range": gspread.utils.rowcol_to_a1(int(tr), 3), "values": [[m.group(1)]]})
                    for r in sorted(set(r_del), reverse=True):
                        map_ws.delete_rows(r)
                    if c_upd:
                        map_ws.batch_update(c_upd)
                    if r_del or c_upd:
                        fetch_all_google_data.clear()
                        st.session_state["semantic_data"] = None
                        st.rerun()

        with m_tab2:
            search_kw = st.text_input("🔍 手動搜尋 Mapping", placeholder="例如：美亞、雞翼、3010")
            if search_kw.strip():
                gc, sh, _ = get_google_connection()
                try:
                    all_maps_raw = sh.worksheet("Mapping").get_all_records()
                except Exception:
                    all_maps_raw = []
                kw_low = search_kw.strip().lower()
                filtered_maps = []
                for idx, r in enumerate(all_maps_raw):
                    sup = str(r.get("供應商", "")).strip()
                    raw = str(r.get("供應商原文", "")).strip()
                    sku = str(r.get("對應SKU", "")).strip()
                    std = sku_std_map.get(sku, "")
                    if kw_low in sup.lower() or kw_low in raw.lower() or kw_low in sku.lower() or kw_low in std.lower():
                        filtered_maps.append({
                            "🗑️ 刪除": False, "✔️ 修正 SKU": False,
                            "供應商": sup, "報價單原文": raw,
                            "目前綁定 SKU": f"[{sku}] {std}",
                            "🔄 修改為 (新SKU)": "請選擇對應產品...", "excel_row": idx + 2,
                        })
                if filtered_maps:
                    edited_full = st.data_editor(
                        pd.DataFrame(filtered_maps),
                        column_config={
                            "🗑️ 刪除": st.column_config.CheckboxColumn("🗑️"),
                            "✔️ 修正 SKU": st.column_config.CheckboxColumn("✔️ 修正"),
                            "供應商": st.column_config.TextColumn(disabled=True),
                            "報價單原文": st.column_config.TextColumn(disabled=True),
                            "目前綁定 SKU": st.column_config.TextColumn(disabled=True),
                            "🔄 修改為 (新SKU)": st.column_config.SelectboxColumn("修改為", options=all_db_options),
                            "excel_row": None,
                        },
                        use_container_width=True, hide_index=True, height=min(460, len(filtered_maps) * 40 + 48),
                    )
                    if st.button("💾 執行操作", type="primary", key="fix_full_map"):
                        map_ws = sh.worksheet("Mapping")
                        c_upd, r_del = [], []
                        for _, row in edited_full.iterrows():
                            tr = row.get("excel_row", -1)
                            if tr == -1:
                                continue
                            if row.get("🗑️ 刪除", False):
                                r_del.append(int(tr))
                            elif row.get("✔️ 修正 SKU", False):
                                ns = row.get("🔄 修改為 (新SKU)", "")
                                m = re.search(r"\[(.*?)\]", ns)
                                if "請選擇" not in ns and m:
                                    c_upd.append({"range": gspread.utils.rowcol_to_a1(int(tr), 3), "values": [[m.group(1)]]})
                        for r in sorted(set(r_del), reverse=True):
                            map_ws.delete_rows(r)
                        if c_upd:
                            map_ws.batch_update(c_upd)
                        if r_del or c_upd:
                            fetch_all_google_data.clear()
                            st.rerun()
                else:
                    st.info("找不到符合的 Mapping 紀錄。")

    # ==========================================
    # 🩺 子分頁 4: 體檢與黑名單
    # ==========================================
    with adm4:
        st.markdown("#### 🩺 Mapping 母表健康體檢")
        if st.button("🚀 立即執行全面體檢", type="primary", use_container_width=True):
            ph = st.empty()
            ph.markdown(get_wavy_loading_html("正在檢查 Mapping 完整性..."), unsafe_allow_html=True)
            gc, sh, _ = get_google_connection()
            try:
                mapping_raw = sh.worksheet("Mapping").get_all_records()
            except Exception:
                mapping_raw = []
            valid_skus = {str(r[0]).strip() for vals in cat_data.values() if len(vals) > 2 for r in vals[2:] if r and str(r[0]).strip()}
            errors = []
            for idx, row in enumerate(mapping_raw):
                er = idx + 2
                sup = str(row.get("供應商", "")).strip()
                raw = str(row.get("供應商原文", "")).strip()
                sku = str(row.get("對應SKU", "")).strip()
                if not sup or not raw or not sku:
                    errors.append({"🗑️ 刪除此行": False, "行數": er, "供應商": sup, "產品原文": raw, "SKU": sku, "錯誤類型": "❌ 欄位空白"})
                    continue
                if sku not in valid_skus:
                    errors.append({"🗑️ 刪除此行": False, "行數": er, "供應商": sup, "產品原文": raw, "SKU": sku, "錯誤類型": "👻 幽靈 SKU"})
                nl = raw.lower()
                if sku.startswith("1") and any(x in nl for x in ["豬", "pork", "雞", "chicken", "羊", "lamp", "lamb"]):
                    errors.append({"🗑️ 刪除此行": False, "行數": er, "供應商": sup, "產品原文": raw, "SKU": sku, "錯誤類型": "🚨 類別衝突 (應為牛)"})
                elif sku.startswith("2") and any(x in nl for x in ["牛", "beef", "雞", "chicken", "羊", "lamp", "lamb"]):
                    errors.append({"🗑️ 刪除此行": False, "行數": er, "供應商": sup, "產品原文": raw, "SKU": sku, "錯誤類型": "🚨 類別衝突 (應為豬)"})
                elif sku.startswith("3") and any(x in nl for x in ["牛", "beef", "豬", "pork", "羊", "lamp", "lamb"]):
                    errors.append({"🗑️ 刪除此行": False, "行數": er, "供應商": sup, "產品原文": raw, "SKU": sku, "錯誤類型": "🚨 類別衝突 (應為雞)"})
                elif sku.startswith("4") and any(x in nl for x in ["牛", "beef", "豬", "pork", "雞", "chicken"]):
                    errors.append({"🗑️ 刪除此行": False, "行數": er, "供應商": sup, "產品原文": raw, "SKU": sku, "錯誤類型": "🚨 類別衝突 (應為羊)"})
            ph.empty()
            if errors:
                st.session_state["health_errors"] = errors
            else:
                st.balloons()
                st.success("✅ 體檢完美通過！")
                st.session_state["health_errors"] = None

        if st.session_state.get("health_errors"):
            edited_err = st.data_editor(
                pd.DataFrame(st.session_state["health_errors"]),
                column_config={
                    "🗑️ 刪除此行": st.column_config.CheckboxColumn("🗑️"),
                    "行數": st.column_config.NumberColumn(disabled=True),
                    "供應商": st.column_config.TextColumn(disabled=True),
                    "產品原文": st.column_config.TextColumn(disabled=True),
                    "SKU": st.column_config.TextColumn(disabled=True),
                    "錯誤類型": st.column_config.TextColumn(disabled=True),
                },
                use_container_width=True, hide_index=True,
            )
            if st.button("💾 刪除勾選的錯誤紀錄", type="primary", key="del_err"):
                mapping_ws = get_google_connection()[1].worksheet("Mapping")
                rows_to_del = [int(row["行數"]) for _, row in edited_err.iterrows() if row["🗑️ 刪除此行"]]
                for r in sorted(set(rows_to_del), reverse=True):
                    mapping_ws.delete_rows(r)
                if rows_to_del:
                    fetch_all_google_data.clear()
                    st.session_state["health_errors"] = None
                    st.rerun()

        st.markdown("---")
        st.markdown("#### 🚯 黑名單 (Ignore List) 快速管理")
        with st.form("add_ignore_form", border=True):
            c_ig1, c_ig2 = st.columns([1, 2])
            with c_ig1:
                ig_sup = st.selectbox("選擇供應商", ACTIVE_SUPPLIERS)
            with c_ig2:
                ig_val = st.text_input("要忽略的產品原文（如：膠袋、運費）")
            if st.form_submit_button("➕ 加入黑名單", use_container_width=True) and ig_val.strip():
                get_google_connection()[1].worksheet("Ignore_List").append_row(
                    [ig_sup, ig_val.strip(), datetime.now(pytz.timezone("Asia/Hong_Kong")).strftime("%Y-%m-%d %H:%M:%S")]
                )
                fetch_all_google_data.clear()
                st.success("✅ 已加入黑名單！")
                time.sleep(1)
                st.rerun()

        if ignore_dict:
            ig_rows = [{"供應商": s, "已忽略項目": v} for s, vals in ignore_dict.items() for v in vals]
            with st.expander(f"📋 檢視目前黑名單 ({len(ig_rows)} 筆)", expanded=False):
                st.dataframe(pd.DataFrame(ig_rows), use_container_width=True, hide_index=True)
