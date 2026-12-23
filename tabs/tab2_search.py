import io
import html
from datetime import datetime
import pandas as pd
import streamlit as st
from googleapiclient.http import MediaIoBaseDownload

from modules.config import (
    identify_supplier,
    extract_date_from_filename,
)
from modules.google_db import get_drive_connection, _get_drive_folder_id
from modules.pdf_parser import parse_cloud_pdf_bytes
from modules.search_engine import parse_query, score_match

CLEAN_QUICK_TAGS = ["雞翼", "雞比", "西冷", "肉眼", "梅肉", "牛展"]


def _set_search_query(tag: str):
    """透過 on_click callback 安全更新搜尋框（避免 StreamlitWidgetAlreadyInstantiatedError）"""
    st.session_state["search_query_input"] = tag


@st.cache_data(show_spinner=False, ttl=1800)
def list_drive_pdfs():
    """快取雲端 Drive PDF 清單"""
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


PARSER_VERSION = "v2.3_jinshan_fix"


@st.cache_data(show_spinner=False, ttl=86400)
def cached_parse_cloud_pdf(file_id, supplier, file_name, parser_ver=PARSER_VERSION):
    # parser_ver 不加底線，Streamlit 會把版本號納入快取 key，升級時自動失效舊快取
    _ = parser_ver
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
        if sup == "未知供應商":
            latest_list.extend(flist[:5])
        else:
            latest_list.append(flist[0])
    return latest_list


def render_tab2(global_origins, master_products, active_suppliers, get_wavy_loading_html):
    # ==========================================
    # 🔍 簡潔搜尋列（單行主輸入 + 6 個快捷掣）
    # ==========================================
    c1, c2, c3, c4 = st.columns([3.5, 1.5, 1.3, 0.9])
    with c1:
        search_query = st.text_input(
            "🔍 搜尋產品（支援空格組合如「美國 西冷」）",
            key="search_query_input",
            placeholder="輸入關鍵字：例如 雞翼、巴西 雞比、美國 西冷、牛展...",
        )
    with c2:
        selected_origins = st.multiselect("🌍 產地", global_origins, placeholder="全部產地", key="s_origin_filter")
    with c3:
        category_filter = st.selectbox("🥩 肉類", ["全部", "Beef (牛)", "Pork (豬)", "Chicken (雞)", "Lamp (羊)"], key="s_cat_filter")
    with c4:
        st.markdown("<div style='height:28px;'></div>", unsafe_allow_html=True)
        only_in_stock = st.toggle("只睇有貨", value=True, key="s_only_stock")

    # 乾淨 6 格常用快捷掣（使用 on_click callback，零報錯）
    q_cols = st.columns(len(CLEAN_QUICK_TAGS))
    for i, tag in enumerate(CLEAN_QUICK_TAGS):
        q_cols[i].button(
            tag,
            key=f"qtag_{tag}",
            use_container_width=True,
            on_click=_set_search_query,
            args=(tag,),
        )

    # 進階設定收進折疊區，保持主畫面極度清爽
    with st.expander("⚙️ 更多篩選與檢視設定（供應商／排序／表格模式）", expanded=False):
        a1, a2, a3 = st.columns([2.2, 1.4, 1.4])
        with a1:
            selected_suppliers = st.multiselect("🏢 篩選供應商", active_suppliers, placeholder="全部供應商", key="s_sup_filter")
        with a2:
            sort_mode = st.selectbox("↕️ 排序", ["最平優先", "相關度優先", "歷史低位優先"], key="s_sort_mode")
        with a3:
            view_mode = st.radio("👁️ 檢視", ["對比卡片", "精簡表格"], horizontal=True, key="s_view_mode")

    if not search_query or not search_query.strip():
        st.info("👆 輸入關鍵字（例如 `美國 西冷`、`巴西 雞翼`）或點擊上方快捷按鈕即時格價。")
        return

    token_groups, _ = parse_query(search_query)
    cat_code = None if category_filter == "全部" else category_filter.split(" ")[0]

    sub_tab1, sub_tab2 = st.tabs(["📂 母表跨供應商格價", "☁️ 雲端全部供應商 PDF"])

    # ==========================================
    # 📂 Sub-Tab 1: 母表跨供應商格價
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
            st.warning(f"🔍 母表找不到符合「{search_query}」的貨品（可嘗試關閉「只睇有貨」或切換至「☁️ 雲端全部供應商 PDF」）。")
        else:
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

            all_prices = [q["price_lb"] for it in matched_items for q in it["filtered_in_stock"]]
            min_txt = f" ｜ 全場最低 **${min(all_prices):.1f} / LB**" if all_prices else ""
            st.caption(f"找到 **{len(matched_items)}** 款產品{min_txt}")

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
                        "歷史低位": it["hist_min"],
                        "各供應商報價": quote_summary,
                    })
                st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True, height=min(560, len(rows) * 38 + 48))
            else:
                for idx_p, it in enumerate(matched_items):
                    ch = it["filtered_cheapest"]
                    is_all_soldout = ch is None
                    card_cls = "sku-card sku-card-soldout" if is_all_soldout else "sku-card"

                    tags_html = f"<span class='tag tag-blue'>{html.escape(it['origin'])}</span>"
                    if it["has_hist_low"]:
                        tags_html += "<span class='tag tag-red'>🔥 歷史低位</span>"

                    pills_html = []
                    for q in it["filtered_quotes"]:
                        if q["is_sold_out"]:
                            pills_html.append(f"<span class='price-pill price-pill-soldout'>{html.escape(q['supplier'])} 斷貨</span>")
                        else:
                            is_best = (ch is not None and q["price_lb"] == ch["price_lb"])
                            cls = "price-pill price-pill-best" if is_best else "price-pill"
                            diff_s = f" (+${q['price_lb'] - ch['price_lb']:.1f})" if (ch and q["price_lb"] > ch["price_lb"]) else ""
                            star = "🏆 " if is_best else ""
                            pills_html.append(
                                f"<span class='{cls}'>{star}{html.escape(q['supplier'])} ${q['price_lb']:.1f}{diff_s}</span>"
                            )

                    hist_s = f" ｜ 歷史最低 ${it['hist_min']:.1f}" if it["hist_min"] is not None else ""
                    raw_s = f" ｜ 最平原文：{html.escape(ch['raw_name'])}" if ch else ""

                    col_card, col_act = st.columns([5.0, 1.3])
                    with col_card:
                        st.markdown(
                            f"<div class='{card_cls}'>"
                            f"  <div class='sku-title'>{html.escape(it['std_name'])}{tags_html}</div>"
                            f"  <div class='price-pill-row'>{''.join(pills_html)}</div>"
                            f"  <div class='sku-meta'>SKU: {html.escape(it['sku'])}{hist_s}{raw_s}</div>"
                            f"</div>",
                            unsafe_allow_html=True,
                        )
                    with col_act:
                        if not is_all_soldout:
                            if len(it["filtered_in_stock"]) > 1:
                                sup_opts = [f"{q['supplier']} (${q['price_lb']:.1f})" for q in it["filtered_in_stock"]]
                                picked_lbl = st.selectbox(
                                    "供應商",
                                    sup_opts,
                                    key=f"pick_sup_{idx_p}_{it['sku']}",
                                    label_visibility="collapsed",
                                )
                                sel_q = it["filtered_in_stock"][sup_opts.index(picked_lbl)]
                            else:
                                sel_q = it["filtered_in_stock"][0]
                                st.markdown("<div style='height:10px;'></div>", unsafe_allow_html=True)

                            if st.button("🛒 加入報價車", key=f"add_cart_{idx_p}_{it['sku']}", use_container_width=True):
                                _add_to_cart(sel_q["supplier"], it["std_name"], sel_q["price_lb"], it["origin"], sel_q["raw_name"])
                                st.rerun()

    # ==========================================
    # ☁️ Sub-Tab 2: 雲端全部供應商 PDF 盲掃
    # ==========================================
    with sub_tab2:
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
                cloud_db.extend(cached_parse_cloud_pdf(f["id"], f["supplier"], f["name"]))
            search_ph2.empty()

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
                st.warning(f"ℹ️ 雲端最新 PDF 找不到符合「{search_query}」的貨品。")
            else:
                df_cloud = pd.DataFrame(list(filtered_cloud.values()))
                if sort_mode == "相關度優先":
                    df_cloud = df_cloud.sort_values(by=["_score", "換算價 ($/LB)"], ascending=[False, True])
                else:
                    df_cloud = df_cloud.sort_values(by=["換算價 ($/LB)", "_score"], ascending=[True, False])

                st.caption(
                    f"已掃描 **{len(files_to_scan)}** 份雲端最新 PDF ｜ 找到 **{len(df_cloud)}** 筆報價"
                    f" ｜ 最低 **${df_cloud['換算價 ($/LB)'].min():.1f} / LB**"
                )

                if view_mode == "精簡表格":
                    disp_cols = ["供應商", "產地", "品名(純)", "包裝規格", "換算價 ($/LB)", "換算價 ($/KG)", "原價", "原單位", "來源檔案"]
                    st.dataframe(df_cloud[disp_cols], use_container_width=True, hide_index=True, height=min(540, len(df_cloud) * 38 + 48))
                else:
                    for idx_row, (_, row) in enumerate(df_cloud.head(50).iterrows()):
                        c_left, c_right = st.columns([5.0, 1.3])
                        with c_left:
                            st.markdown(
                                f"<div class='sku-card'>"
                                f"  <div class='sku-header-row'>"
                                f"    <div class='sku-title'>【{html.escape(row['供應商'])}】 {html.escape(row['品名(純)'])} "
                                f"      <span class='tag tag-blue'>{html.escape(row['產地'])}</span>"
                                f"      <span class='tag tag-gray'>{html.escape(row['包裝規格'])}</span>"
                                f"    </div>"
                                f"    <div style='font-size:18px;font-weight:800;color:#047857;white-space:nowrap;'>${row['換算價 ($/LB)']:.1f} <span style='font-size:12px;color:#64748B;'>/LB</span></div>"
                                f"  </div>"
                                f"  <div class='sku-meta'>原文：{html.escape(row['原文'])}（${html.escape(str(row['原價']))}/{html.escape(str(row['原單位']))}） ｜ {html.escape(row['來源檔案'])}</div>"
                                f"</div>",
                                unsafe_allow_html=True,
                            )
                        with c_right:
                            st.markdown("<div style='height:12px;'></div>", unsafe_allow_html=True)
                            if st.button("🛒 加入報價車", key=f"cloud_add_{idx_row}", use_container_width=True):
                                _add_to_cart(
                                    row["供應商"],
                                    row["品名(純)"],
                                    row["換算價 ($/LB)"],
                                    row["產地"],
                                    f"{row['原文']} (${row['原價']}/{row['原單位']})",
                                )
                                st.rerun()
                    if len(df_cloud) > 50:
                        st.caption(f"尚有 {len(df_cloud) - 50} 筆，請加更多關鍵字或開啟「精簡表格」檢視全部。")
        except Exception as e:
            search_ph2.empty()
            st.error(f"❌ 雲端 PDF 搜尋失敗：{e}")
