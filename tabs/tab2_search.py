import io
import html
from datetime import datetime
import pandas as pd
import streamlit as st
from googleapiclient.http import MediaIoBaseDownload

from modules.config import (
    QUICK_SEARCH_TAGS,
    identify_supplier,
    extract_date_from_filename,
)
from modules.google_db import get_drive_connection, _get_drive_folder_id
from modules.pdf_parser import parse_cloud_pdf_bytes
from modules.search_engine import parse_query, score_match


@st.cache_data(show_spinner=False, ttl=1800)
def list_drive_pdfs():
    """快取雲端 Drive PDF 清單（避免每次點按鈕重複呼叫 Drive API）"""
    drive_service = get_drive_connection()
    folder_id = _get_drive_folder_id()
    all_files = []
    page_token = None
    while True:
        resp = drive_service.files().list(
            q=f"'{folder_id}' in parents and mimeType='application/pdf' and trashed=false",
            fields="nextPageToken, files(id, name, createdTime, modifiedTime)",
            pageSize=200,
            pageToken=page_token,
            supportsAllDrives=True,
            includeItemsFromAllDrives=True,
        ).execute()
        all_files.extend(resp.get("files", []))
        page_token = resp.get("nextPageToken")
        if not page_token:
            break
    return all_files


@st.cache_data(show_spinner=False, ttl=86400)
def cached_parse_cloud_pdf(file_id, supplier, file_name):
    drive_service = get_drive_connection()
    request = drive_service.files().get_media(fileId=file_id)
    fh = io.BytesIO()
    downloader = MediaIoBaseDownload(fh, request)
    done = False
    while not done:
        _, done = downloader.next_chunk()
    fh.seek(0)
    return parse_cloud_pdf_bytes(fh, supplier, file_name)


def clear_cloud_search_cache():
    list_drive_pdfs.clear()
    cached_parse_cloud_pdf.clear()


def _add_to_cart(supplier, name, cost_lb, origin, raw_note=""):
    st.session_state["quote_cart"].append({
        "supplier": supplier,
        "name": name,
        "cost": round(float(cost_lb), 2),
        "final_price": 0.0,
        "profit_pct": 12.0,
        "profit_dollar": 0.0,
        "origin": origin,
        "note": f"產地:{origin}" if origin and origin != "未標明" else "",
        "internal_raw": raw_note,
    })
    st.toast(f"✅ 已加入報價車：【{supplier}】{name} (${cost_lb:.1f}/LB)")


def _pick_latest_file_per_supplier(files):
    supplier_files = {}
    for f in files:
        sup = identify_supplier(f["name"])
        ctime = f.get("createdTime") or f.get("modifiedTime") or ""
        try:
            fallback_dt = datetime.strptime(ctime.split(".")[0].replace("Z", ""), "%Y-%m-%dT%H:%M:%S")
        except Exception:
            fallback_dt = datetime.min
        dt = extract_date_from_filename(f["name"])
        sort_dt = dt if dt != datetime.min else fallback_dt
        supplier_files.setdefault(sup, []).append({**f, "supplier": sup, "sort_dt": sort_dt})

    latest_list = []
    for sup, flist in supplier_files.items():
        flist.sort(key=lambda x: x["sort_dt"], reverse=True)
        # 未知供應商最多取最近 5 份，避免漏掃其他新供應商 PDF
        if sup == "未知供應商":
            latest_list.extend(flist[:5])
        else:
            latest_list.append(flist[0])
    return latest_list


def render_tab2(global_origins, master_products, active_suppliers, get_wavy_loading_html):
    # ==========================================
    # 🔍 頂部強效搜尋列 + 常用快捷標籤
    # ==========================================
    with st.container(border=True):
        c1, c2, c3 = st.columns([3.5, 1.5, 1.5])
        with c1:
            search_query = st.text_input(
                "🔍 搜尋產品（支援多關鍵字空格組合＋同義詞）",
                key="search_query_input",
                placeholder="例如：美國 西冷、巴西 雞翼、CP 雞扒、牛展、梅肉...",
            )
        with c2:
            category_filter = st.selectbox(
                "🥩 肉類分類",
                ["全部", "Beef (牛)", "Pork (豬)", "Chicken (雞)", "Lamp (羊)"],
                key="s_cat_filter",
            )
        with c3:
            selected_origins = st.multiselect(
                "🌍 產地篩選",
                global_origins,
                placeholder="全部產地",
                key="s_origin_filter",
            )

        # 快捷搜尋按鈕列
        q_cols = st.columns([1.1] + [1] * len(QUICK_SEARCH_TAGS[:9]))
        q_cols[0].markdown("<div style='padding-top:6px;font-size:12px;color:#64748B;font-weight:700;'>⚡ 常用快捷：</div>", unsafe_allow_html=True)
        for i, tag in enumerate(QUICK_SEARCH_TAGS[:9]):
            if q_cols[i + 1].button(tag, key=f"qtag_{tag}", use_container_width=True):
                st.session_state["search_query_input"] = tag
                st.rerun()

        # 第二層細緻過濾
        f1, f2, f3, f4 = st.columns([2.2, 1.4, 1.3, 1.2])
        with f1:
            selected_suppliers = st.multiselect(
                "🏢 供應商篩選",
                active_suppliers,
                placeholder="全部供應商",
                key="s_sup_filter",
            )
        with f2:
            sort_mode = st.selectbox(
                "↕️ 排序方式",
                ["最平優先", "相關度優先", "歷史低位優先"],
                key="s_sort_mode",
            )
        with f3:
            view_mode = st.radio(
                "👁️ 檢視方式",
                ["對比卡片", "精簡表格"],
                horizontal=True,
                key="s_view_mode",
            )
        with f4:
            st.markdown("<div style='height:26px;'></div>", unsafe_allow_html=True)
            only_in_stock = st.toggle("只睇有貨", value=True, key="s_only_stock")

    if not search_query or not search_query.strip():
        st.info("👆 輸入任何關鍵字（支援空格多條件如 `美國 西冷`、`巴西 雞翼`）或點擊上方快捷按鈕即時格價！")
        return

    token_groups, display_terms = parse_query(search_query)
    if display_terms:
        chips = " ＋ ".join(
            f"**{orig}** (`{', '.join(ex[:5])}{'…' if len(ex) > 5 else ''}`)"
            for orig, ex in display_terms
        )
        st.caption(f"🧠 智能搜尋展開：{chips}")

    cat_code = None if category_filter == "全部" else category_filter.split(" ")[0]

    sub_tab1, sub_tab2 = st.tabs(["📂 母表跨供應商格價", "☁️ 雲端全部供應商 PDF 盲掃"])

    # ==========================================
    # 📂 Sub-Tab 1: 母表即時跨供應商格價
    # ==========================================
    with sub_tab1:
        matched_items = []
        for prod in master_products:
            if cat_code and prod["category"] != cat_code:
                continue
            if selected_origins and prod["origin"] not in selected_origins:
                continue

            ok, sc = score_match(token_groups, prod["search_blob"], prod["sku"])
            if not ok:
                continue

            # 套用供應商及有貨過濾
            quotes = prod["quotes"]
            if selected_suppliers:
                quotes = [q for q in quotes if q["supplier"] in selected_suppliers]
            if only_in_stock:
                quotes = [q for q in quotes if not q["is_sold_out"]]
            if not quotes:
                continue

            in_stock = [q for q in quotes if not q["is_sold_out"]]
            cheapest = in_stock[0] if in_stock else None
            matched_items.append({
                **prod,
                "filtered_quotes": quotes,
                "filtered_in_stock": in_stock,
                "filtered_cheapest": cheapest,
                "match_score": sc,
            })

        if not matched_items:
            st.warning(f"🔍 母表內找不到符合「{search_query}」的產品（可嘗試關閉「只睇有貨」，或切換至右側「☁️ 雲端全部供應商 PDF 盲掃」）。")
        else:
            # 排序
            if sort_mode == "最平優先":
                matched_items.sort(
                    key=lambda x: (
                        0 if x["filtered_cheapest"] else 1,
                        x["filtered_cheapest"]["price_lb"] if x["filtered_cheapest"] else 999999.0,
                        -x["match_score"],
                    )
                )
            elif sort_mode == "歷史低位優先":
                matched_items.sort(
                    key=lambda x: (
                        0 if x["has_hist_low"] else 1,
                        0 if x["filtered_cheapest"] else 1,
                        x["filtered_cheapest"]["price_lb"] if x["filtered_cheapest"] else 999999.0,
                    )
                )
            else:
                matched_items.sort(
                    key=lambda x: (
                        -x["match_score"],
                        x["filtered_cheapest"]["price_lb"] if x["filtered_cheapest"] else 999999.0,
                    )
                )

            # KPI 摘要列
            all_in_stock_prices = [
                q["price_lb"] for it in matched_items for q in it["filtered_in_stock"]
            ]
            hist_low_cnt = sum(1 for it in matched_items if it["has_hist_low"])
            k1, k2, k3, k4 = st.columns(4)
            k1.metric("找到產品 (SKU)", f"{len(matched_items)} 款")
            k2.metric("有貨報價數", f"{len(all_in_stock_prices)} 筆")
            k3.metric("全場最低價", f"${min(all_in_stock_prices):.1f} / LB" if all_in_stock_prices else "全斷貨")
            k4.metric("🔥🔥 歷史低位", f"{hist_low_cnt} 款")

            # 🏆 Top 3 最平首選摘要卡
            top_in_stock = [it for it in matched_items if it["filtered_cheapest"]][:3]
            if top_in_stock:
                st.markdown("##### 🏆 最平首選推薦")
                t_cols = st.columns(len(top_in_stock))
                for idx_t, it in enumerate(top_in_stock):
                    ch = it["filtered_cheapest"]
                    with t_cols[idx_t]:
                        st.markdown(
                            f"<div class='best-mini-card'>"
                            f"<div style='font-size:11px;color:#15803D;font-weight:700;'>🏆 {html.escape(ch['supplier'])} ｜ {html.escape(it['origin'])}</div>"
                            f"<div style='font-size:14px;font-weight:800;color:#0F172A;margin:2px 0;'>{html.escape(it['std_name'])}</div>"
                            f"<div style='font-size:20px;font-weight:900;color:#15803D;'>${ch['price_lb']:.1f} <span style='font-size:12px;font-weight:500;'>/ LB (${ch['price_kg']:.1f}/KG)</span></div>"
                            f"</div>",
                            unsafe_allow_html=True,
                        )

            st.markdown("---")

            if view_mode == "精簡表格":
                rows = []
                for it in matched_items:
                    ch = it["filtered_cheapest"]
                    quote_summary = " ｜ ".join(
                        f"{q['supplier']} ${q['price_lb']:.1f}" if not q["is_sold_out"] else f"{q['supplier']} 斷貨"
                        for q in it["filtered_quotes"]
                    )
                    rows.append({
                        "SKU": it["sku"],
                        "產地": it["origin"],
                        "標準品名": it["std_name"],
                        "最平供應商": ch["supplier"] if ch else "斷貨",
                        "最低價 ($/LB)": ch["price_lb"] if ch else None,
                        "最低價 ($/KG)": ch["price_kg"] if ch else None,
                        "歷史低位 ($/LB)": it["hist_min"],
                        "全行報價一覽": quote_summary,
                    })
                st.dataframe(
                    pd.DataFrame(rows),
                    use_container_width=True,
                    hide_index=True,
                    height=min(600, len(rows) * 38 + 48),
                )

                # 快速加入報價車
                addable = [it for it in matched_items if it["filtered_cheapest"]]
                if addable:
                    with st.expander("🛒 快速將表格內最平產品加入報價車", expanded=False):
                        opt_map = {
                            f"[{it['sku']}] {it['std_name']} — 🏆 {it['filtered_cheapest']['supplier']} ${it['filtered_cheapest']['price_lb']:.1f}/LB": it
                            for it in addable
                        }
                        picked = st.multiselect("勾選要加入報價車的產品：", list(opt_map.keys()), key="tbl_quick_add")
                        if st.button("➕ 批次加入報價車", type="primary", key="tbl_quick_add_btn") and picked:
                            for label in picked:
                                it = opt_map[label]
                                ch = it["filtered_cheapest"]
                                _add_to_cart(ch["supplier"], it["std_name"], ch["price_lb"], it["origin"], ch["raw_name"])
                            st.rerun()
            else:
                # 🎴 跨供應商對比卡片模式（每款產品一張整潔卡片）
                for idx_p, it in enumerate(matched_items):
                    ch = it["filtered_cheapest"]
                    is_all_soldout = ch is None
                    card_cls = "sku-card sku-card-soldout" if is_all_soldout else "sku-card"

                    # 標籤組
                    tags_html = f"<span class='tag tag-blue'>{html.escape(it['origin'])}</span>"
                    tags_html += f"<span class='tag tag-gray'>{html.escape(it['category'])}</span>"
                    if it["has_hist_low"]:
                        tags_html += "<span class='tag tag-red'>🔥🔥 歷史低位</span>"

                    # 歷史基準文字
                    hist_info = ""
                    if it["hist_min"] is not None:
                        hist_info = f" ｜ 歷史最低: <b>${it['hist_min']:.1f}</b> / 均價: <b>${it['hist_avg']:.1f}</b>"

                    # 橫排供應商價錢膠囊
                    pills_html = []
                    for q in it["filtered_quotes"]:
                        if q["is_sold_out"]:
                            pills_html.append(f"<span class='price-pill price-pill-soldout'>{html.escape(q['supplier'])} 斷貨</span>")
                        else:
                            is_best = (ch is not None and q["price_lb"] == ch["price_lb"])
                            cls = "price-pill price-pill-best" if is_best else "price-pill"
                            diff_s = ""
                            if ch is not None and q["price_lb"] > ch["price_lb"]:
                                diff_s = f" <span style='font-size:11px;color:#64748B;'>(+${q['price_lb'] - ch['price_lb']:.1f})</span>"
                            star = "🏆 " if is_best else ""
                            low_mark = " 🔥" if q["is_hist_low"] else ""
                            pills_html.append(
                                f"<span class='{cls}'>{star}{html.escape(q['supplier'])}：${q['price_lb']:.1f}/LB{diff_s}{low_mark}</span>"
                            )

                    col_card, col_act = st.columns([4.6, 1.4])
                    with col_card:
                        st.markdown(
                            f"<div class='{card_cls}'>"
                            f"<div class='sku-card-top'>"
                            f"  <div>"
                            f"    <div class='sku-title'>{html.escape(it['std_name'])} {tags_html}</div>"
                            f"    <div class='sku-meta'>SKU: {html.escape(it['sku'])}{hist_info}</div>"
                            f"  </div>"
                            f"</div>"
                            f"<div class='price-pill-row'>{''.join(pills_html)}</div>"
                            f"</div>",
                            unsafe_allow_html=True,
                        )
                        with st.expander(f"📄 查看各供應商報價原文與來源檔 ({len(it['filtered_quotes'])})", expanded=False):
                            for q in it["filtered_quotes"]:
                                p_txt = "斷貨" if q["is_sold_out"] else f"${q['price_lb']:.1f}/LB (${q['price_kg']:.1f}/KG)"
                                st.markdown(f"- **{q['supplier']}** ({p_txt})：`{q['raw_name']}` · 來源 `{q['source_file']}`")

                    with col_act:
                        st.markdown("<div style='height:6px;'></div>", unsafe_allow_html=True)
                        if not is_all_soldout:
                            sup_opts = [f"{q['supplier']} (${q['price_lb']:.1f})" for q in it["filtered_in_stock"]]
                            if len(sup_opts) > 1:
                                picked_sup_label = st.selectbox(
                                    "選擇供應商",
                                    sup_opts,
                                    key=f"pick_sup_{idx_p}_{it['sku']}",
                                    label_visibility="collapsed",
                                )
                                sel_q = it["filtered_in_stock"][sup_opts.index(picked_sup_label)]
                            else:
                                sel_q = it["filtered_in_stock"][0]

                            if st.button("🛒 加入報價車", key=f"add_cart_{idx_p}_{it['sku']}", use_container_width=True):
                                _add_to_cart(sel_q["supplier"], it["std_name"], sel_q["price_lb"], it["origin"], sel_q["raw_name"])
                                st.rerun()

    # ==========================================
    # ☁️ Sub-Tab 2: 雲端全部供應商 PDF 盲掃
    # ==========================================
    with sub_tab2:
        st.caption("💡 自動讀取 Google Drive 內各供應商最新一份 PDF（含未建檔貨品及美亞等全系列，已啟用快取加速）。")
        search_ph2 = st.empty()
        search_ph2.markdown(get_wavy_loading_html("正在讀取雲端最新供應商 PDF..."), unsafe_allow_html=True)
        try:
            files = list_drive_pdfs()
            if not files:
                search_ph2.empty()
                st.warning("雲端資料夾內目前沒有 PDF 檔案。")
                return

            files_to_scan = _pick_latest_file_per_supplier(files)
            cloud_db = []
            for f in files_to_scan:
                parsed_items = cached_parse_cloud_pdf(f["id"], f["supplier"], f["name"])
                cloud_db.extend(parsed_items)
            search_ph2.empty()

            with st.expander(f"📁 本次涵蓋 {len(files_to_scan)} 份最新雲端報價單（點擊檢視清單）", expanded=False):
                scan_rows = [
                    {
                        "識別供應商": f["supplier"],
                        "檔案名稱": f["name"],
                        "偵測日期": f["sort_dt"].strftime("%Y-%m-%d") if f["sort_dt"] != datetime.min else "未知",
                    }
                    for f in sorted(files_to_scan, key=lambda x: x["supplier"])
                ]
                st.dataframe(pd.DataFrame(scan_rows), use_container_width=True, hide_index=True)

            # 套用多關鍵字 + 肉類分類 + 產地 + 供應商篩選
            filtered_cloud = {}
            for item in cloud_db:
                if selected_suppliers and item["供應商"] not in selected_suppliers:
                    continue
                if selected_origins and item["產地"] not in selected_origins:
                    continue
                if cat_code and item["肉類"] != "Other" and item["肉類"] != cat_code:
                    continue

                ok, sc = score_match(token_groups, item["search_string"])
                if not ok:
                    continue

                uid = f"{item['供應商']}_{item['產地']}_{item['品名(純)']}_{item['包裝規格']}_{item['換算價 ($/LB)']}"
                if uid not in filtered_cloud or sc > filtered_cloud[uid]["_score"]:
                    filtered_cloud[uid] = {**item, "_score": sc}

            if not filtered_cloud:
                st.warning(f"ℹ️ 雲端最新 PDF 中找不到符合「{search_query}」的貨品。")
            else:
                df_cloud = pd.DataFrame(list(filtered_cloud.values()))
                if sort_mode == "相關度優先":
                    df_cloud = df_cloud.sort_values(by=["_score", "換算價 ($/LB)"], ascending=[False, True])
                else:
                    df_cloud = df_cloud.sort_values(by=["換算價 ($/LB)", "_score"], ascending=[True, False])

                st.success(f"☁️ 雲端掃描找到 **{len(df_cloud)}** 筆符合報價（最低 **${df_cloud['換算價 ($/LB)'].min():.1f} / LB**）")

                # Top 3 雲端最平
                top_c = df_cloud.head(3)
                tc_cols = st.columns(len(top_c))
                for idx_c, (_, crow) in enumerate(top_c.iterrows()):
                    with tc_cols[idx_c]:
                        st.markdown(
                            f"<div class='best-mini-cloud'>"
                            f"<div style='font-size:11px;color:#1D4ED8;font-weight:700;'>🏆 {html.escape(crow['供應商'])} ｜ {html.escape(crow['產地'])}</div>"
                            f"<div style='font-size:14px;font-weight:800;color:#0F172A;margin:2px 0;'>{html.escape(crow['品名(純)'])}</div>"
                            f"<div style='font-size:19px;font-weight:900;color:#1D4ED8;'>${crow['換算價 ($/LB)']:.1f} <span style='font-size:12px;font-weight:500;'>/ LB</span></div>"
                            f"</div>",
                            unsafe_allow_html=True,
                        )

                st.markdown("---")

                if view_mode == "精簡表格":
                    disp_cols = ["供應商", "產地", "品名(純)", "包裝規格", "換算價 ($/LB)", "換算價 ($/KG)", "原價", "原單位", "來源檔案"]
                    st.dataframe(df_cloud[disp_cols], use_container_width=True, hide_index=True, height=min(550, len(df_cloud) * 38 + 48))
                else:
                    for idx_row, (_, row) in enumerate(df_cloud.head(60).iterrows()):
                        c_left, c_right = st.columns([4.8, 1.2])
                        with c_left:
                            st.markdown(
                                f"<div class='sku-card'>"
                                f"<div class='sku-card-top'>"
                                f"  <div>"
                                f"    <div class='sku-title'>【{html.escape(row['供應商'])}】 {html.escape(row['品名(純)'])} "
                                f"      <span class='tag tag-blue'>{html.escape(row['產地'])}</span>"
                                f"      <span class='tag tag-gray'>{html.escape(row['包裝規格'])}</span>"
                                f"    </div>"
                                f"    <div class='sku-meta'>原文：{html.escape(row['原文'])} ｜ 原報價：${html.escape(str(row['原價']))} / {html.escape(str(row['原單位']))} ｜ 來源：{html.escape(row['來源檔案'])}</div>"
                                f"  </div>"
                                f"  <div style='text-align:right;white-space:nowrap;'>"
                                f"    <div style='font-size:19px;font-weight:900;color:#DC2626;'>${row['換算價 ($/LB)']:.1f} <span style='font-size:12px;color:#64748B;'>/LB</span></div>"
                                f"    <div style='font-size:11px;color:#64748B;'>${row['換算價 ($/KG)']:.1f} /KG</div>"
                                f"  </div>"
                                f"</div>"
                                f"</div>",
                                unsafe_allow_html=True,
                            )
                        with c_right:
                            st.markdown("<div style='height:14px;'></div>", unsafe_allow_html=True)
                            if st.button("🛒 加入報價車", key=f"cloud_add_{idx_row}", use_container_width=True):
                                _add_to_cart(
                                    row["供應商"],
                                    row["品名(純)"],
                                    row["換算價 ($/LB)"],
                                    row["產地"],
                                    f"{row['原文']} (${row['原價']}/{row['原單位']})",
                                )
                                st.rerun()
                    if len(df_cloud) > 60:
                        st.info(f"尚有 {len(df_cloud) - 60} 筆結果，請加上更具體關鍵字或切換「精簡表格」檢視全部。")
        except Exception as e:
            search_ph2.empty()
            st.error(f"❌ 雲端 PDF 搜尋失敗：{e}")
