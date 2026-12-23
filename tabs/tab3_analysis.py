import html
from datetime import datetime, timedelta
import altair as alt
import pandas as pd
import streamlit as st

from modules.config import (
    QUICK_SEARCH_TAGS,
    identify_supplier,
    extract_date_from_filename,
)
from modules.search_engine import parse_query, score_match
from tabs.tab2_search import list_drive_pdfs, cached_parse_cloud_pdf, _add_to_cart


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
        x=alt.X("日期:T", title="報價日期", axis=alt.Axis(format="%m/%d", labelAngle=-30)),
        y=alt.Y(
            f"{price_col}:Q",
            title=f"價錢 ({unit_label})",
            scale=alt.Scale(zero=False, padding=15),
        ),
        color=alt.Color(f"{color_field}:N", title=color_field, legend=alt.Legend(orient="bottom")),
        tooltip=tooltip_fields,
    )

    line = base.mark_line(strokeWidth=2.6)
    points = base.mark_point(size=75, filled=True)
    chart = line + points

    if hist_min_val is not None:
        rule_df = pd.DataFrame({"low": [hist_min_val], "label": [f"歷史低位 ${hist_min_val:.1f}"]})
        rule = (
            alt.Chart(rule_df)
            .mark_rule(color="#10B981", strokeDash=[6, 4], strokeWidth=1.8)
            .encode(y="low:Q")
        )
        chart = chart + rule

    return chart.properties(height=360).interactive()


def render_tab3(master_products, parsed_history, active_suppliers, get_wavy_loading_html):
    st.subheader("📈 價格走勢圖與智能入貨分析")
    st.caption("輸入產品（例如：`雞翼`、`美國 西冷`、`牛肋條`、`梅肉`），即時查看跨供應商歷史價格走勢圖與入貨建議。")

    # ==========================================
    # 🎯 第一步：搜尋目標產品 + 快捷選擇
    # ==========================================
    with st.container(border=True):
        c1, c2, c3 = st.columns([3.2, 1.4, 1.2])
        with c1:
            trend_query = st.text_input(
                "🔍 搜尋產品走勢（支援空格多關鍵字＋同義詞）",
                key="trend_query_input",
                placeholder="例如：雞翼、巴西 雞翼、美國 西冷、牛展...",
            )
        with c2:
            time_window = st.selectbox(
                "📅 時間範圍",
                ["全部紀錄", "近 30 日", "近 90 日", "近 180 日"],
                key="t3_window",
            )
        with c3:
            unit_mode = st.radio(
                "⚖️ 顯示單位",
                ["$/LB", "$/KG"],
                horizontal=True,
                key="t3_unit",
            )

        q_cols = st.columns([1.1] + [1] * len(QUICK_SEARCH_TAGS[:9]))
        q_cols[0].markdown("<div style='padding-top:6px;font-size:12px;color:#64748B;font-weight:700;'>⚡ 熱門走勢：</div>", unsafe_allow_html=True)
        for i, tag in enumerate(QUICK_SEARCH_TAGS[:9]):
            if q_cols[i + 1].button(tag, key=f"t3_tag_{tag}", use_container_width=True):
                st.session_state["trend_query_input"] = tag
                st.rerun()

    if not trend_query or not trend_query.strip():
        st.info("👆 輸入產品名稱或點擊上方熱門按鈕（例如「雞翼」），即可畫出各供應商價格走勢圖！")
        return

    token_groups, display_terms = parse_query(trend_query)
    price_col = "price_lb" if unit_mode == "$/LB" else "price_kg"

    # 找出符合的母表產品
    matched_prods = []
    for prod in master_products:
        ok, sc = score_match(token_groups, prod["search_blob"], prod["sku"])
        if ok:
            matched_prods.append({**prod, "_score": sc})

    # 依有貨優先、相關度次之排序
    matched_prods.sort(key=lambda x: (0 if x["in_stock_count"] > 0 else 1, -x["_score"]))

    # 同時準備 SKU 索引
    sku_to_prod = {p["sku"]: p for p in matched_prods}

    # ==========================================
    # 🎯 第二步：精準鎖定（產地 / SKU / 供應商）
    # ==========================================
    all_origins = sorted(list({p["origin"] for p in matched_prods if p["origin"]}))
    all_sku_labels = [f"[{p['sku']}] {p['std_name']}" for p in matched_prods]

    f1, f2, f3 = st.columns([1.2, 2.2, 1.4])
    with f1:
        sel_origins = st.multiselect("🌍 鎖定產地", all_origins, placeholder="全部產地", key="t3_origins")
    with f2:
        sel_sku_labels = st.multiselect("📌 鎖定精準 SKU", all_sku_labels, placeholder="全部符合產品", key="t3_skus")
    with f3:
        sel_sups = st.multiselect("🏢 鎖定供應商", active_suppliers, placeholder="全部供應商", key="t3_sups")

    filtered_prods = matched_prods
    if sel_origins:
        filtered_prods = [p for p in filtered_prods if p["origin"] in sel_origins]
    if sel_sku_labels:
        allowed_skus = {lbl.split("]")[0].lstrip("[") for lbl in sel_sku_labels}
        filtered_prods = [p for p in filtered_prods if p["sku"] in allowed_skus]

    selected_sku_set = {p["sku"] for p in filtered_prods}

    # ==========================================
    # 📊 整理歷史走勢數據（來自 History_Log）
    # ==========================================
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

        # 命中條件：屬於已選 SKU，或者（在沒有手動限定 SKU 時）原文直接命中關鍵字
        in_selected_sku = rec["sku"] in selected_sku_set
        raw_hit = False
        if not sel_sku_labels and not sel_origins and not in_selected_sku:
            ok, _ = score_match(token_groups, f"{rec['sku']} {rec['raw_name']}", rec["sku"])
            raw_hit = ok

        if in_selected_sku or raw_hit:
            prod_info = sku_to_prod.get(rec["sku"])
            prod_label = f"[{rec['sku']}] {prod_info['std_name']}" if prod_info else f"[{rec['sku']}] {rec['raw_name']}"
            hist_rows.append({
                "日期": rec["date"],
                "日期文字": rec["date_str"],
                "供應商": rec["supplier"] or "未標明",
                "SKU": rec["sku"],
                "產品": prod_label,
                "原文": rec["raw_name"],
                "price_lb": rec["price"],
                "price_kg": rec["price_kg"],
            })

    # ==========================================
    # 📈 主視覺：價格走勢圖區塊（支援 History_Log + 雲端 PDF 補充掃描）
    # ==========================================
    chart_tab1, chart_tab2 = st.tabs(["📊 母表歷史紀錄走勢 (即時)", "☁️ 雲端全部歷史 PDF 走勢 (跨期盲掃)"])

    with chart_tab1:
        if not hist_rows:
            st.info(
                "ℹ️ `History_Log` 目前沒有符合條件的歷史價格點。"
                "你可以切換到右側 **「☁️ 雲端全部歷史 PDF 走勢」**，直接從 Google Drive 歷期報價單掃出走勢圖！"
            )
        else:
            df_h = pd.DataFrame(hist_rows)
            # 同日同供應商同產品取最低價，避免雜訊重疊
            df_h = (
                df_h.sort_values(by=["日期", price_col])
                .drop_duplicates(subset=["日期文字", "供應商", "SKU"], keep="first")
            )

            # KPI 指標列
            min_row = df_h.loc[df_h[price_col].idxmin()]
            avg_price = df_h[price_col].mean()
            latest_date_in_h = df_h["日期"].max()
            latest_slice = df_h[df_h["日期"] == latest_date_in_h]
            latest_min_row = latest_slice.loc[latest_slice[price_col].idxmin()]
            diff_vs_avg_pct = ((latest_min_row[price_col] - avg_price) / avg_price * 100) if avg_price > 0 else 0.0

            m1, m2, m3, m4 = st.columns(4)
            m1.metric(
                f"最新期最低 ({latest_min_row['日期文字']})",
                f"${latest_min_row[price_col]:.1f} {unit_mode}",
                delta=f"{diff_vs_avg_pct:+.1f}% 較均價",
                delta_color="inverse",
            )
            m2.metric("📉 期間歷史最低", f"${min_row[price_col]:.1f} {unit_mode}", f"{min_row['供應商']} · {min_row['日期文字']}", delta_color="off")
            m3.metric("📊 期間平均價", f"${avg_price:.1f} {unit_mode}")
            m4.metric("📁 有效報價點", f"{len(df_h)} 筆（{df_h['供應商'].nunique()} 間供應商）")

            color_choice = st.radio(
                "圖表分色方式：",
                ["按供應商分線", "按產品 SKU 分線"],
                horizontal=True,
                key="t3_color_by",
            )
            color_col = "供應商" if color_choice == "按供應商分線" else "產品"

            # 按分組取每日最低價讓線條最乾淨
            df_plot = (
                df_h.sort_values(by=["日期", price_col])
                .groupby(["日期", color_col], as_index=False)
                .first()
            )
            chart = _build_trend_chart(df_plot, price_col, unit_mode, color_col, hist_min_val=float(min_row[price_col]))
            st.altair_chart(chart, use_container_width=True)

            with st.expander("📋 展開歷史報價明細表", expanded=False):
                show_df = df_h.sort_values(by="日期", ascending=False)[["日期文字", "供應商", "SKU", "原文", "price_lb", "price_kg"]]
                show_df.columns = ["報價日期", "供應商", "SKU", "報價單原文", "$/LB", "$/KG"]
                st.dataframe(show_df, use_container_width=True, hide_index=True, height=300)

    # ==========================================
    # ☁️ 雲端歷期 PDF 走勢（針對未建檔或其他供應商 PDF）
    # ==========================================
    with chart_tab2:
        st.write("直接讀取 Google Drive 內**所有歷史期數嘅供應商報價單 PDF**，即使貨品未建檔入母表，都可以畫出真實跨月價格走勢圖！")
        c_sup_pick, c_max_pick, c_go = st.columns([2.2, 1.3, 1.3])
        with c_sup_pick:
            drive_sups = st.multiselect("篩選要掃描的供應商（留空＝全部）", active_suppliers, key="t3_drive_sups")
        with c_max_pick:
            max_per_sup = st.slider("每間供應商最多掃最近幾期", 3, 15, 8, key="t3_drive_max")
        with c_go:
            st.markdown("<div style='height:26px;'></div>", unsafe_allow_html=True)
            run_drive_trend = st.button("🚀 掃描雲端歷期走勢", type="primary", use_container_width=True, key="t3_drive_btn")

        if run_drive_trend:
            ph = st.empty()
            ph.markdown(get_wavy_loading_html("正在跨期掃描 Google Drive 歷史 PDF..."), unsafe_allow_html=True)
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

                cloud_trend_rows = []
                scanned_count = 0
                for sup, flist in by_sup.items():
                    flist.sort(key=lambda x: x["dt"], reverse=True)
                    for f in flist[:max_per_sup]:
                        scanned_count += 1
                        items = cached_parse_cloud_pdf(f["id"], sup, f["name"])
                        for it in items:
                            if sel_origins and it["產地"] not in sel_origins:
                                continue
                            ok, _ = score_match(token_groups, it["search_string"])
                            if ok:
                                cloud_trend_rows.append({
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
                st.session_state["t3_cloud_trend_rows"] = cloud_trend_rows
                st.session_state["t3_cloud_scanned_cnt"] = scanned_count
                st.session_state["t3_cloud_query"] = trend_query
            except Exception as e:
                ph.empty()
                st.error(f"❌ 掃描雲端歷期 PDF 失敗：{e}")

        if st.session_state.get("t3_cloud_trend_rows") and st.session_state.get("t3_cloud_query") == trend_query:
            df_ct = pd.DataFrame(st.session_state["t3_cloud_trend_rows"])
            st.success(
                f"✅ 已掃描 **{st.session_state.get('t3_cloud_scanned_cnt', 0)}** 份雲端歷史 PDF，"
                f"抽出 **{len(df_ct)}** 筆符合「{trend_query}」的歷期報價！"
            )
            df_ct_plot = (
                df_ct.sort_values(by=["日期", price_col])
                .groupby(["日期", "供應商"], as_index=False)
                .first()
            )
            c_min = float(df_ct_plot[price_col].min())
            st.altair_chart(
                _build_trend_chart(df_ct_plot, price_col, unit_mode, "供應商", hist_min_val=c_min),
                use_container_width=True,
            )
            with st.expander("📋 查看雲端歷期抽出明細", expanded=False):
                show_ct = df_ct.sort_values(by="日期", ascending=False)[["日期文字", "供應商", "產品", "原文", "price_lb", "price_kg", "來源檔案"]]
                show_ct.columns = ["日期", "供應商", "解析品名", "原文", "$/LB", "$/KG", "來源檔"]
                st.dataframe(show_ct, use_container_width=True, hide_index=True, height=320)
        elif run_drive_trend:
            st.warning(f"ℹ️ 在雲端歷期 PDF 中沒有找到與「{trend_query}」相關的報價。")

    # ==========================================
    # 💡 下半部：各 SKU 智能入貨決策卡
    # ==========================================
    st.markdown("---")
    st.markdown(f"### 💡 各產品入貨決策建議（{len(filtered_prods)} 款）")

    if not filtered_prods:
        st.warning("⚠️ 目前篩選條件下沒有符合的母表產品，請放寬產地或 SKU 篩選。")
        return

    for idx_i, prod in enumerate(filtered_prods):
        sku = prod["sku"]
        quotes = prod["quotes"]
        if sel_sups:
            quotes = [q for q in quotes if q["supplier"] in sel_sups]
        in_stock = [q for q in quotes if not q["is_sold_out"]]
        cheapest = in_stock[0] if in_stock else None

        sku_hist = [r for r in parsed_history if r["sku"] == sku and (not sel_sups or r["supplier"] in sel_sups)]
        date_best = {}
        for rec in sku_hist:
            d = rec["date_str"]
            val = rec["price"] if unit_mode == "$/LB" else rec["price_kg"]
            if d not in date_best or val < date_best[d][0]:
                date_best[d] = (val, rec["supplier"])
        sorted_d = sorted(date_best.keys(), reverse=True)
        recent_5 = [(d, date_best[d][0], date_best[d][1]) for d in sorted_d[:5]]

        hist_vals_unit = [v[0] for v in date_best.values()]
        hist_min_u = min(hist_vals_unit) if hist_vals_unit else None
        hist_avg_u = (sum(hist_vals_unit) / len(hist_vals_unit)) if hist_vals_unit else None

        cur_min_u = None
        if cheapest:
            cur_min_u = cheapest["price_lb"] if unit_mode == "$/LB" else cheapest["price_kg"]

        # 報價膠囊
        if in_stock:
            pills = []
            for q in in_stock:
                v = q["price_lb"] if unit_mode == "$/LB" else q["price_kg"]
                is_b = (v == cur_min_u)
                cls = "price-pill price-pill-best" if is_b else "price-pill"
                star = "🏆 " if is_b else ""
                pills.append(f"<span class='{cls}'>{star}{html.escape(q['supplier'])}：${v:.1f}</span>")
            pills_html = "".join(pills)
        else:
            pills_html = "<span class='price-pill price-pill-soldout'>全行斷貨 (Sold out)</span>"

        # 結論判定
        if cur_min_u is None:
            verdict_html = "<div class='verdict-muted'>🛑 <b>系統建議：</b> 目前全行斷貨，暫無貨可入。</div>"
        elif hist_min_u is None:
            verdict_html = f"<div class='verdict-fair'>ℹ️ <b>系統建議：</b> 暫無歷史報價基準，現時最低為 <b>${cur_min_u:.1f} {unit_mode}</b>。</div>"
        elif cur_min_u <= hist_min_u:
            verdict_html = f"<div class='verdict-buy'>💡 <b>強烈建議入貨：</b> 現時最低價 (<b>${cur_min_u:.1f}</b>) 已平過或等於歷史低位 (${hist_min_u:.1f})！</div>"
        elif hist_avg_u and cur_min_u <= hist_avg_u:
            diff_low = cur_min_u - hist_min_u
            verdict_html = f"<div class='verdict-fair'>✅ <b>價位合理可入貨：</b> 現價 (${cur_min_u:.1f}) 低於歷史均價 (${hist_avg_u:.1f})，僅比歷史最低貴 ${diff_low:.1f}。</div>"
        else:
            diff_low = cur_min_u - hist_min_u
            verdict_html = f"<div class='verdict-wait'>⚠️ <b>建議觀望或講價：</b> 現價 (${cur_min_u:.1f}) 高於歷史均價 (${hist_avg_u:.1f})，比歷史最低貴 ${diff_low:.1f}。</div>"

        recent_html = (
            " ｜ ".join(f"{d}: <b>${v:.1f}</b> ({html.escape(s)})" for d, v, s in recent_5)
            if recent_5
            else "<span style='color:#94A3B8;'>尚無歷史報價紀錄</span>"
        )

        card_cls = "sku-card sku-card-soldout" if cur_min_u is None else "sku-card"
        c_card, c_btn = st.columns([4.8, 1.2])
        with c_card:
            st.markdown(
                f"<div class='{card_cls}'>"
                f"  <div class='sku-title'>【{html.escape(prod['origin'])}】 {html.escape(prod['std_name'])} "
                f"    <span class='tag tag-gray'>SKU: {html.escape(sku)}</span></div>"
                f"  <div class='price-pill-row'>{pills_html}</div>"
                f"  <div class='sku-meta' style='margin-top:8px;'>📅 最近報價：{recent_html}</div>"
                f"  {verdict_html}"
                f"</div>",
                unsafe_allow_html=True,
            )
        with c_btn:
            if cheapest:
                st.markdown("<div style='height:14px;'></div>", unsafe_allow_html=True)
                if st.button("🛒 加入最平", key=f"t3_add_{idx_i}_{sku}", use_container_width=True):
                    _add_to_cart(cheapest["supplier"], prod["std_name"], cheapest["price_lb"], prod["origin"], cheapest["raw_name"])
                    st.rerun()
