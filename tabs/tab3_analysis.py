import html
from datetime import datetime, timedelta
import altair as alt
import pandas as pd
import streamlit as st

from modules.config import identify_supplier, extract_date_from_filename
from modules.search_engine import parse_query, score_match
from tabs.tab2_search import CLEAN_QUICK_TAGS, list_drive_pdfs, cached_parse_cloud_pdf, _add_to_cart


def _set_trend_query(tag: str):
    """透過 on_click callback 安全更新走勢頁搜尋框（避免 StreamlitWidgetAlreadyInstantiatedError）"""
    st.session_state["trend_query_input"] = tag


def _build_trend_chart(df_plot, price_col, unit_label, color_field, hist_min_val=None):
    """建立清晰互動式 Altair 價格走勢圖（相容 Altair 5 / 6）"""
    tooltip_fields = [
        alt.Tooltip("日期:T", title="報價日期", format="%Y-%m-%d"),
        alt.Tooltip("供應商:N", title="供應商"),
        alt.Tooltip("產品:N", title="產品"),
        alt.Tooltip(f"{price_col}:Q", title=f"價錢 ({unit_label})", format="$.1f"),
    ]
    if "原文" in df_plot.columns:
        tooltip_fields.append(alt.Tooltip("原文:N", title="報價單原文"))

    base = alt.Chart(df_plot).encode(
        x=alt.X("日期:T", title="報價日期", axis=alt.Axis(format="%m/%d", labelAngle=-25)),
        y=alt.Y(
            f"{price_col}:Q",
            title=f"價錢 ({unit_label})",
            scale=alt.Scale(zero=False, padding=15),
        ),
        color=alt.Color(f"{color_field}:N", title=color_field, legend=alt.Legend(orient="bottom")),
        tooltip=tooltip_fields,
    )

    chart = base.mark_line(strokeWidth=2.5) + base.mark_point(size=70, filled=True)

    if hist_min_val is not None:
        rule_df = pd.DataFrame({"low": [hist_min_val]})
        rule = (
            alt.Chart(rule_df)
            .mark_rule(color="#10B981", strokeDash=[6, 4], strokeWidth=1.8)
            .encode(y="low:Q")
        )
        chart = chart + rule

    return chart.properties(height=360).interactive()


def render_tab3(master_products, parsed_history, active_suppliers, get_wavy_loading_html):
    # ==========================================
    # 🔍 簡潔搜尋列 + 6 個快捷掣
    # ==========================================
    c1, c2, c3 = st.columns([3.4, 1.3, 1.1])
    with c1:
        trend_query = st.text_input(
            "📈 搜尋產品價格走勢（如：雞翼、西冷、牛展）",
            key="trend_query_input",
            placeholder="輸入產品名稱即時畫出跨供應商走勢圖...",
        )
    with c2:
        time_window = st.selectbox("📅 時間範圍", ["全部紀錄", "近 30 日", "近 90 日", "近 180 日"], key="t3_window")
    with c3:
        unit_mode = st.radio("⚖️ 單位", ["$/LB", "$/KG"], horizontal=True, key="t3_unit")

    q_cols = st.columns(len(CLEAN_QUICK_TAGS))
    for i, tag in enumerate(CLEAN_QUICK_TAGS):
        q_cols[i].button(
            tag,
            key=f"t3_tag_{tag}",
            use_container_width=True,
            on_click=_set_trend_query,
            args=(tag,),
        )

    if not trend_query or not trend_query.strip():
        st.info("👆 輸入產品名稱或點擊上方快捷按鈕（例如「雞翼」），即可查看歷史價格走勢圖與入貨建議。")
        return

    token_groups, _ = parse_query(trend_query)
    price_col = "price_lb" if unit_mode == "$/LB" else "price_kg"

    matched_prods = []
    for prod in master_products:
        ok, sc = score_match(token_groups, prod["search_blob"], prod["sku"])
        if ok:
            matched_prods.append({**prod, "_score": sc})
    matched_prods.sort(key=lambda x: (0 if x["in_stock_count"] > 0 else 1, -x["_score"]))
    sku_to_prod = {p["sku"]: p for p in matched_prods}

    # 細緻過濾（單行簡潔排布）
    all_origins = sorted(list({p["origin"] for p in matched_prods if p["origin"]}))
    all_sku_labels = [f"[{p['sku']}] {p['std_name']}" for p in matched_prods]

    f1, f2, f3 = st.columns([1.2, 2.2, 1.4])
    with f1:
        sel_origins = st.multiselect("🌍 產地", all_origins, placeholder="全部產地", key="t3_origins")
    with f2:
        sel_sku_labels = st.multiselect("📌 精準 SKU", all_sku_labels, placeholder="全部符合產品", key="t3_skus")
    with f3:
        sel_sups = st.multiselect("🏢 供應商", active_suppliers, placeholder="全部供應商", key="t3_sups")

    filtered_prods = matched_prods
    if sel_origins:
        filtered_prods = [p for p in filtered_prods if p["origin"] in sel_origins]
    if sel_sku_labels:
        allowed_skus = {lbl.split("]")[0].lstrip("[") for lbl in sel_sku_labels}
        filtered_prods = [p for p in filtered_prods if p["sku"] in allowed_skus]
    selected_sku_set = {p["sku"] for p in filtered_prods}

    cutoff_dt = None
    if time_window == "近 30 日":
        cutoff_dt = datetime.now() - timedelta(days=30)
    elif time_window == "近 90 日":
        cutoff_dt = datetime.now() - timedelta(days=90)
    elif time_window == "近 180 日":
        cutoff_dt = datetime.now() - timedelta(days=180)

    hist_rows = []
    for rec in parsed_history:
        if cutoff_dt and rec["date"] < cutoff_dt:
            continue
        if sel_sups and rec["supplier"] not in sel_sups:
            continue
        in_sel = rec["sku"] in selected_sku_set
        raw_hit = (not sel_sku_labels and not sel_origins and not in_sel and score_match(token_groups, f"{rec['sku']} {rec['raw_name']}", rec["sku"])[0])
        if in_sel or raw_hit:
            pinfo = sku_to_prod.get(rec["sku"])
            plbl = f"[{rec['sku']}] {pinfo['std_name']}" if pinfo else f"[{rec['sku']}] {rec['raw_name']}"
            hist_rows.append({
                "日期": rec["date"],
                "日期文字": rec["date_str"],
                "供應商": rec["supplier"] or "未標明",
                "SKU": rec["sku"],
                "產品": plbl,
                "原文": rec["raw_name"],
                "price_lb": rec["price"],
                "price_kg": rec["price_kg"],
            })

    # ==========================================
    # 📈 走勢圖分頁（母表歷史 + 雲端歷期 PDF）
    # ==========================================
    chart_tab1, chart_tab2 = st.tabs(["📊 母表歷史走勢圖", "☁️ 雲端歷期 PDF 走勢圖"])

    with chart_tab1:
        if not hist_rows:
            st.info("ℹ️ 母表歷史紀錄暫無相關數據，可切換到右側 **「☁️ 雲端歷期 PDF 走勢圖」** 直接掃描 Google Drive 歷期報價單！")
        else:
            df_h = (
                pd.DataFrame(hist_rows)
                .sort_values(by=["日期", price_col])
                .drop_duplicates(subset=["日期文字", "供應商", "SKU"], keep="first")
            )
            min_row = df_h.loc[df_h[price_col].idxmin()]
            avg_p = df_h[price_col].mean()
            latest_d = df_h["日期"].max()
            latest_min = df_h[df_h["日期"] == latest_d].sort_values(by=price_col).iloc[0]
            diff_pct = ((latest_min[price_col] - avg_p) / avg_p * 100) if avg_p > 0 else 0.0

            m1, m2, m3 = st.columns(3)
            m1.metric(f"最新最低 ({latest_min['日期文字']})", f"${latest_min[price_col]:.1f} {unit_mode}", f"{diff_pct:+.1f}% 較均價", delta_color="inverse")
            m2.metric("📉 期間歷史最低", f"${min_row[price_col]:.1f} {unit_mode}", f"{min_row['供應商']} · {min_row['日期文字']}", delta_color="off")
            m3.metric("📊 期間平均價", f"${avg_p:.1f} {unit_mode}")

            color_choice = st.radio("折線分組：", ["按供應商", "按產品 SKU"], horizontal=True, key="t3_color_by")
            color_col = "供應商" if color_choice == "按供應商" else "產品"

            df_plot = df_h.sort_values(by=["日期", price_col]).groupby(["日期", color_col], as_index=False).first()
            st.altair_chart(_build_trend_chart(df_plot, price_col, unit_mode, color_col, hist_min_val=float(min_row[price_col])), use_container_width=True)

            with st.expander(f"📋 查看歷史明細表 ({len(df_h)} 筆)", expanded=False):
                show_df = df_h.sort_values(by="日期", ascending=False)[["日期文字", "供應商", "SKU", "原文", "price_lb", "price_kg"]]
                show_df.columns = ["日期", "供應商", "SKU", "報價單原文", "$/LB", "$/KG"]
                st.dataframe(show_df, use_container_width=True, hide_index=True, height=280)

    with chart_tab2:
        c_s, c_n, c_go = st.columns([2.2, 1.3, 1.3])
        with c_s:
            drive_sups = st.multiselect("指定供應商（留空＝全部）", active_suppliers, key="t3_drive_sups")
        with c_n:
            max_per_sup = st.slider("每間最多掃最近幾期", 3, 15, 8, key="t3_drive_max")
        with c_go:
            st.markdown("<div style='height:28px;'></div>", unsafe_allow_html=True)
            run_drive_trend = st.button("🚀 掃描雲端歷期走勢", type="primary", use_container_width=True, key="t3_drive_btn")

        if run_drive_trend:
            ph = st.empty()
            ph.markdown(get_wavy_loading_html("正在跨期掃描雲端 PDF..."), unsafe_allow_html=True)
            try:
                files = list_drive_pdfs()
                by_sup = {}
                for f in files:
                    sup = identify_supplier(f["name"])
                    if drive_sups and sup not in drive_sups:
                        continue
                    dt = extract_date_from_filename(f["name"])
                    if dt == datetime.min:
                        ctime = f.get("createdTime") or ""
                        try:
                            dt = datetime.strptime(ctime.split(".")[0].replace("Z", ""), "%Y-%m-%dT%H:%M:%S")
                        except Exception:
                            continue
                    if cutoff_dt and dt < cutoff_dt:
                        continue
                    by_sup.setdefault(sup, []).append({**f, "supplier": sup, "dt": dt})

                cloud_rows = []
                scanned = 0
                for sup, flist in by_sup.items():
                    flist.sort(key=lambda x: x["dt"], reverse=True)
                    for f in flist[:max_per_sup]:
                        scanned += 1
                        for it in cached_parse_cloud_pdf(f["id"], sup, f["name"]):
                            if sel_origins and it["產地"] not in sel_origins:
                                continue
                            if score_match(token_groups, it["search_string"])[0]:
                                cloud_rows.append({
                                    "日期": f["dt"],
                                    "日期文字": f["dt"].strftime("%Y-%m-%d"),
                                    "供應商": sup,
                                    "產品": f"{it['產地']} {it['品名(純)']} ({it['包裝規格']})",
                                    "原文": it["原文"],
                                    "來源檔案": f["name"],
                                    "price_lb": it["換算價 ($/LB)"],
                                    "price_kg": it["換算價 ($/KG)"],
                                })
                ph.empty()
                st.session_state["t3_cloud_trend_rows"] = cloud_rows
                st.session_state["t3_cloud_scanned_cnt"] = scanned
                st.session_state["t3_cloud_query"] = trend_query
            except Exception as e:
                ph.empty()
                st.error(f"❌ 掃描雲端歷期 PDF 失敗：{e}")

        if st.session_state.get("t3_cloud_trend_rows") and st.session_state.get("t3_cloud_query") == trend_query:
            df_ct = pd.DataFrame(st.session_state["t3_cloud_trend_rows"])
            st.caption(f"已掃描 **{st.session_state.get('t3_cloud_scanned_cnt', 0)}** 份雲端歷期 PDF ｜ 抽出 **{len(df_ct)}** 筆報價")
            df_ct_plot = df_ct.sort_values(by=["日期", price_col]).groupby(["日期", "供應商"], as_index=False).first()
            st.altair_chart(_build_trend_chart(df_ct_plot, price_col, unit_mode, "供應商", hist_min_val=float(df_ct_plot[price_col].min())), use_container_width=True)
            with st.expander("📋 查看雲端歷期明細", expanded=False):
                show_ct = df_ct.sort_values(by="日期", ascending=False)[["日期文字", "供應商", "產品", "原文", "price_lb", "price_kg", "來源檔案"]]
                show_ct.columns = ["日期", "供應商", "品名", "原文", "$/LB", "$/KG", "來源檔"]
                st.dataframe(show_ct, use_container_width=True, hide_index=True, height=300)
        elif run_drive_trend:
            st.warning(f"ℹ️ 雲端歷期 PDF 找不到與「{trend_query}」相關的報價。")

    # ==========================================
    # 💡 各 SKU 入貨建議（簡潔卡片）
    # ==========================================
    if filtered_prods:
        st.markdown("---")
        st.markdown(f"**💡 入貨決策建議（{len(filtered_prods)} 款）**")

        for idx_i, prod in enumerate(filtered_prods):
            sku = prod["sku"]
            quotes = [q for q in prod["quotes"] if not sel_sups or q["supplier"] in sel_sups]
            in_stock = [q for q in quotes if not q["is_sold_out"]]
            cheapest = in_stock[0] if in_stock else None

            sku_hist = [r for r in parsed_history if r["sku"] == sku and (not sel_sups or r["supplier"] in sel_sups)]
            date_best = {}
            for rec in sku_hist:
                d = rec["date_str"]
                v = rec["price"] if unit_mode == "$/LB" else rec["price_kg"]
                if d not in date_best or v < date_best[d][0]:
                    date_best[d] = (v, rec["supplier"])
            hist_vals_u = [v[0] for v in date_best.values()]
            hist_min_u = min(hist_vals_u) if hist_vals_u else None
            hist_avg_u = (sum(hist_vals_u) / len(hist_vals_u)) if hist_vals_u else None
            cur_min_u = (cheapest["price_lb"] if unit_mode == "$/LB" else cheapest["price_kg"]) if cheapest else None

            if in_stock:
                pills_html = "".join(
                    f"<span class='{'price-pill price-pill-best' if (q['price_lb'] if unit_mode == '$/LB' else q['price_kg']) == cur_min_u else 'price-pill'}'>"
                    f"{'🏆 ' if (q['price_lb'] if unit_mode == '$/LB' else q['price_kg']) == cur_min_u else ''}"
                    f"{html.escape(q['supplier'])} ${(q['price_lb'] if unit_mode == '$/LB' else q['price_kg']):.1f}</span>"
                    for q in in_stock
                )
            else:
                pills_html = "<span class='price-pill price-pill-soldout'>全行斷貨</span>"

            if cur_min_u is None:
                verdict = "<div class='verdict-muted'>🛑 全行斷貨，暫無貨可入</div>"
            elif hist_min_u is None:
                verdict = f"<div class='verdict-fair'>ℹ️ 尚無歷史基準，現時最低 ${cur_min_u:.1f} {unit_mode}</div>"
            elif cur_min_u <= hist_min_u:
                verdict = f"<div class='verdict-buy'>💡 強烈建議入貨：現價 ${cur_min_u:.1f} 已平過或等於歷史低位 (${hist_min_u:.1f})</div>"
            elif hist_avg_u and cur_min_u <= hist_avg_u:
                verdict = f"<div class='verdict-fair'>✅ 價位合理：現價 ${cur_min_u:.1f} 低於歷史均價 (${hist_avg_u:.1f})</div>"
            else:
                verdict = f"<div class='verdict-wait'>⚠️ 建議觀望或講價：現價 ${cur_min_u:.1f} 較歷史低位 (${hist_min_u:.1f}) 貴 ${cur_min_u - hist_min_u:.1f}</div>"

            card_cls = "sku-card sku-card-soldout" if cur_min_u is None else "sku-card"
            c_card, c_btn = st.columns([5.0, 1.2])
            with c_card:
                st.markdown(
                    f"<div class='{card_cls}'>"
                    f"  <div class='sku-title'>{html.escape(prod['std_name'])} <span class='tag tag-blue'>{html.escape(prod['origin'])}</span> <span class='tag tag-gray'>{html.escape(sku)}</span></div>"
                    f"  <div class='price-pill-row'>{pills_html}</div>"
                    f"  {verdict}"
                    f"</div>",
                    unsafe_allow_html=True,
                )
            with c_btn:
                if cheapest:
                    st.markdown("<div style='height:14px;'></div>", unsafe_allow_html=True)
                    if st.button("🛒 加入最平", key=f"t3_add_{idx_i}_{sku}", use_container_width=True):
                        _add_to_cart(cheapest["supplier"], prod["std_name"], cheapest["price_lb"], prod["origin"], cheapest["raw_name"])
                        st.rerun()
