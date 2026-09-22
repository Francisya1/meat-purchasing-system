import streamlit as st
import pandas as pd
import re
import io
import datetime
import pdfplumber
from googleapiclient.http import MediaIoBaseDownload

# 💡 新增匯入 fetch_all_google_data 用於跨表查閱原文與歷史
from modules.google_db import clean_string, get_drive_connection, DRIVE_FOLDER_ID, fetch_all_google_data
from tabs.tab1_update import find_price_columns

def extract_date_from_filename(filename):
    match = re.search(r'(\d{4}[-/]\d{1,2}[-/]\d{1,2})', filename)
    if match:
        try: return datetime.datetime.strptime(match.group(1).replace('/', '-'), '%Y-%m-%d')
        except: pass
    match = re.search(r'(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})', filename)
    if match:
        try: return datetime.datetime(int(match.group(3)), int(match.group(2)), int(match.group(1)))
        except: pass
    match = re.search(r'(\d{1,2})[-/.]([A-Za-z]{3})[-/.](\d{4})', filename, re.IGNORECASE)
    if match:
        months = {'jan':1,'feb':2,'mar':3,'apr':4,'may':5,'jun':6,'jul':7,'aug':8,'sep':9,'oct':10,'nov':11,'dec':12}
        if match.group(2).lower() in months:
            try: return datetime.datetime(int(match.group(3)), months[match.group(2).lower()], int(match.group(1)))
            except: pass
    match = re.search(r'([A-Za-z]{3})[-/.](\d{4})', filename, re.IGNORECASE)
    if match:
        months = {'jan':1,'feb':2,'mar':3,'apr':4,'may':5,'jun':6,'jul':7,'aug':8,'sep':9,'oct':10,'nov':11,'dec':12}
        if match.group(1).lower() in months:
            try: return datetime.datetime(int(match.group(2)), months[match.group(1).lower()], 1)
            except: pass
    return datetime.datetime.min

@st.cache_data(show_spinner=False, ttl=86400)
def cached_parse_cloud_pdf(file_id, supplier, file_name):
    drive_service = get_drive_connection()
    request = drive_service.files().get_media(fileId=file_id)
    fh = io.BytesIO()
    downloader = MediaIoBaseDownload(fh, request)
    done = False
    while not done: _, done = downloader.next_chunk()
    fh.seek(0)
    
    cloud_db = []
    from modules.pdf_xray import parse_supplier_row, deep_decode_item
    with pdfplumber.open(fh) as pdf:
        for page in pdf.pages:
            lines = []
            text = page.extract_text()
            if text: lines.extend(text.split('\n'))
            tables = page.extract_tables()
            for table in tables:
                for row in table:
                    row_str = " ".join([str(c).replace('\n', ' ').strip() for c in row if c])
                    lines.append(row_str)
            
            if supplier == "形澧":
                for line in lines:
                    line = line.strip()
                    if len(line) < 5: continue
                    raw_unit = ""
                    u_match = re.search(r'(kg|g|lb|lbs|oz|pc|box|箱|件|包|條|盒)', line, re.IGNORECASE)
                    if u_match: raw_unit = u_match.group(1)
                        
                    line = re.sub(r'(?<=\d)\s+(kg|g|lb|lbs|oz)\b', r'\1', line, flags=re.IGNORECASE)
                    line = re.sub(r'\s*([*xX])\s*', r'\1', line)
                    tokens = re.split(r'\s+|\|', line)
                    raw_price = 0.0
                    price_str_for_split = ""
                    for token in reversed(tokens):
                        tc = re.sub(r'[^0-9\.a-zA-Z\u4e00-\u9fa5]', '', token)
                        if not tc: continue
                        if re.search(r'(kg|g|lb|lbs|oz|pc|box|箱|件|包|條|盒)$', tc.lower()): continue
                        if re.match(r'^P\d+$', tc, re.IGNORECASE): continue
                        if re.match(r'^\d+(?:\.\d+)?$', tc):
                            val = float(tc)
                            if val > 0:
                                raw_price = val
                                price_str_for_split = token
                                break
                    if raw_price > 0:
                        raw_name_text = line.rsplit(price_str_for_split, 1)[0].strip()
                        raw_name_text = re.sub(r'^(抄碼|\d+(\.\d+)?[Kk][Gg]?)\s*', '', raw_name_text).strip()
                        raw_name_text = re.sub(r'[\$\s/\|]+$', '', raw_name_text).strip()
                        clean_raw = clean_string(raw_name_text)
                        if len(clean_raw) < 2 or not re.search(r'[\u4e00-\u9fa5]', raw_name_text): continue
                        origin, brand, clean_pname, spec, unit, price_lb, price_kg = deep_decode_item(raw_name_text, str(raw_price), "")
                        if price_lb and float(price_lb) > 0:
                            cloud_db.append({
                                "供應商": supplier, "產地": origin, "品牌": brand, "品名(純)": clean_pname, "包裝規格": spec,
                                "換算價 ($/LB)": price_lb, "來源檔案": file_name, 
                                "原價": str(raw_price), "原單位": raw_unit,
                                "search_string": f"{origin} {brand} {clean_pname} {supplier}".lower().replace(' ', '')
                            })
            else:
                for line in lines:
                    matches = re.finditer(r'(.*?)(?:\$|HKD|HK\$)\s*(\d+(?:\.\d+)?|清)\s*(磅|/\s*LB|/\s*KG|kg|lb|件|箱|包|條|盒|/lb)?', line, re.IGNORECASE)
                    for match in matches:
                        raw_name_text = match.group(1)
                        price_str = match.group(2)
                        unit_str = match.group(3) if match.group(3) else ""
                        raw_unit = unit_str.replace('/', '').strip()
                        
                        raw_name_text = re.sub(r'^(抄碼|\d+(\.\d+)?[Kk][Gg]?)\s*', '', raw_name_text).strip()
                        raw_name_text = re.sub(r'[\$\s/\|]+$', '', raw_name_text).strip()
                        clean_raw = clean_string(raw_name_text)
                        if len(clean_raw) < 2 or not re.search(r'[\u4e00-\u9fa5]', raw_name_text): continue
                        try:
                            if float(price_str) <= 0.0: continue 
                        except:
                            if price_str == "清" or "sold" in str(price_str).lower(): continue
                        origin, brand, clean_pname, spec, unit, price_lb, price_kg = deep_decode_item(raw_name_text, price_str, unit_str)
                        if price_lb and float(price_lb) > 0:
                            cloud_db.append({
                                "供應商": supplier, "產地": origin, "品牌": brand, "品名(純)": clean_pname, "包裝規格": spec,
                                "換算價 ($/LB)": price_lb, "來源檔案": file_name, 
                                "原價": price_str, "原單位": raw_unit,
                                "search_string": f"{origin} {brand} {clean_pname} {supplier}".lower().replace(' ', '')
                            })
                            
                for table in tables:
                    for row in table:
                        cells = [str(cell).replace('\n', '').strip() if cell else "" for cell in row]
                        extracted_parts = parse_supplier_row(supplier, cells)
                        for part in extracted_parts:
                            p_name = part[0]
                            if "@@@" in p_name: p_name = p_name.split("@@@")[0]
                            price_str = part[1]
                            unit_str = part[2]
                            raw_unit = unit_str.replace('/', '').strip()
                            
                            raw_name_text = re.sub(r'^(抄碼|\d+(\.\d+)?[Kk][Gg]?)\s*', '', p_name).strip()
                            raw_name_text = re.sub(r'[\$\s/\|]+$', '', raw_name_text).strip()
                            clean_raw = clean_string(raw_name_text)
                            if len(clean_raw) < 2 or not re.search(r'[\u4e00-\u9fa5]', raw_name_text): continue
                            try:
                                if float(price_str) <= 0.0: continue 
                            except:
                                if price_str == "清" or "sold" in str(price_str).lower(): continue
                            origin, brand, clean_pname, spec, unit, price_lb, price_kg = deep_decode_item(raw_name_text, price_str, unit_str)
                            if price_lb and float(price_lb) > 0:
                                cloud_db.append({
                                    "供應商": supplier, "產地": origin, "品牌": brand, "品名(純)": clean_pname, "包裝規格": spec,
                                    "換算價 ($/LB)": price_lb, "來源檔案": file_name,
                                    "原價": price_str, "原單位": raw_unit,
                                    "search_string": f"{origin} {brand} {clean_pname} {supplier}".lower().replace(' ', '')
                                })
    return cloud_db

def render_tab2(global_origins, STATIC_DICT, cat_data, HEADER_MAP, parsed_history, FILENAME_MAPPING, get_wavy_loading_html):
    col_s1, col_s2, col_s3, col_s4 = st.columns([3, 2, 2, 1])
    with col_s1: search_query = st.text_input("🔍 關鍵字 (輸入後按 Enter 或搜尋)：", placeholder="例如: 牛展, 雞翼...")
    with col_s2: selected_origins = st.multiselect("🌍 篩選產地 (選填)", global_origins, placeholder="全部產地")
    with col_s3: category_filter = st.selectbox("🥩 肉類分類 (強制隔離)", ["全部", "Beef (牛)", "Pork (豬)", "Chicken (雞)", "Lamp (羊)"])
    with col_s4: 
        st.markdown("<br>", unsafe_allow_html=True)
        search_btn = st.button("🔍 搜尋", use_container_width=True)

    if search_query:
        q_clean = clean_string(search_query)
        search_aliases = set([q_clean])
        for key, aliases in STATIC_DICT.items():
            if q_clean in aliases or q_clean in key or key in q_clean:
                search_aliases.update(aliases)
                search_aliases.add(key)
                            
        st.info(f"🧠 智能搜尋擴展：`{', '.join(search_aliases)}` (範圍: {category_filter})")
        sub_tab1, sub_tab2 = st.tabs(["📂 搜尋已建立內容", "☁️ 所有供應商中尋找"])

        with sub_tab1:
            search_ph1 = st.empty()
            search_ph1.markdown(get_wavy_loading_html(), unsafe_allow_html=True)
            
            # 💡 提取最新的字典與歷史紀錄，用於追溯原文與 PDF 名稱
            target_dict, _, hist_vals, _, _ = fetch_all_google_data()
            latest_dates = {}
            if len(hist_vals) > 1:
                for row in hist_vals[1:]:
                    if len(row) >= 6:
                        sup = row[2] if len(row) >= 7 else row[1]
                        date_val = row[1] if len(row) >= 7 and re.match(r'\d{4}-\d{2}-\d{2}', row[1]) else row[0].split()[0]
                        if sup not in latest_dates or date_val > latest_dates[sup]:
                            latest_dates[sup] = date_val

            compare_results = []
            for sn, all_vals in cat_data.items():
                if category_filter != "全部" and category_filter.split(" ")[0] != sn: continue
                if not all_vals: continue
                sup_cols = {}
                for sup_name in HEADER_MAP.keys():
                    lb_col, _ = find_price_columns(all_vals, sup_name, HEADER_MAP)
                    sup_cols[sup_name] = {"LB": lb_col - 1} 

                for row_idx, r in enumerate(all_vals[2:]):
                    if not r: continue
                    sku = str(r[0]).strip()
                    origin = str(r[1]).strip() if len(r) > 1 else "未標明"
                    if selected_origins and origin not in selected_origins: continue
                    std_name = " | ".join([str(r[i]).strip() for i in range(1, min(6, len(r))) if str(r[i]).strip()])
                    clean_sku = clean_string(sku); clean_std = clean_string(std_name)
                    
                    if any(alias in clean_sku or alias in clean_std for alias in search_aliases):
                        for sup_name, cols in sup_cols.items():
                            lb_col_idx = cols["LB"]
                            if lb_col_idx != -2:
                                p_val_str = str(r[lb_col_idx]).strip() if lb_col_idx < len(r) else ""
                                nums = re.findall(r'\d+\.?\d*', p_val_str)
                                
                                num_val = float(nums[0]) if nums else 0.0
                                is_sold_out_now = "sold out" in p_val_str.lower() or num_val <= 0.0
                                
                                hist_alert = ""; price_lb_numeric = 99999.9; display_price = "Sold out"
                                valid_past_prices = [x['price'] for x in parsed_history if x['sku'] == sku and x['price'] > 0]
                                
                                if is_sold_out_now and len(valid_past_prices) > 0: hist_alert = "🔥 曾經熱賣，現已斷貨！"
                                elif not is_sold_out_now:
                                    display_price = round(num_val, 1)
                                    price_lb_numeric = display_price
                                    if valid_past_prices and display_price <= min(valid_past_prices): hist_alert = "🔥🔥 歷史低位"
                                
                                # 💡 追溯原文與來源檔案
                                raw_name_found = "未知(可能已刪除或手動填入)"
                                for item in target_dict.get(sup_name, []):
                                    if item['sku'] == sku:
                                        raw_name_found = item['name']
                                        break
                                source_file = f"{sup_name}_{latest_dates.get(sup_name, '未知日期')}.pdf"

                                compare_results.append({
                                    "SKU": sku, "產地": origin, "標準品名": std_name, "供應商": sup_name,
                                    "每磅均價 ($/LB)": display_price, "sort_price": price_lb_numeric, "歷史低價提醒": hist_alert,
                                    "報價單原文": raw_name_found, "來源檔案": source_file # 💡 加入結果集
                                })
            search_ph1.empty()
            
            if compare_results:
                df_compare = pd.DataFrame(compare_results).sort_values(by="sort_price")
                st.markdown("<h4 style='color:#1f77b4;'>🏆 各品項最低報價：</h4>", unsafe_allow_html=True)
                cols_b = st.columns(3)
                col_idx = 0
                
                unique_items = df_compare['標準品名'].unique()
                for u_item in unique_items:
                    group = df_compare[df_compare['標準品名'] == u_item]
                    cheapest = group.iloc[0]
                    if cheapest['每磅均價 ($/LB)'] != "Sold out":
                        with cols_b[col_idx % 3]:
                            st.markdown(f"<div style='background-color:#e8f5e9; padding: 10px; border-radius: 8px; border-left: 5px solid #4caf50; margin-bottom: 10px;'><span style='font-size:11px; color:#2e7d32; font-weight:bold;'>🏆 {cheapest['供應商']}</span><br><span style='font-size:14px; font-weight:bold; color:#111;'>{u_item}</span><h3 style='margin:0; color:#2e7d32;'>${cheapest['每磅均價 ($/LB)']:.1f}/LB</h3></div>", unsafe_allow_html=True)
                        col_idx += 1
                        
                st.markdown("<hr style='margin:15px 0;'>", unsafe_allow_html=True)
                
                for idx, row in df_compare.iterrows():
                    is_soldout = (row['每磅均價 ($/LB)'] == "Sold out")
                    card_class = "product-card sold-out-card" if is_soldout else "product-card"
                    price_class = "product-card-price sold-out-price" if is_soldout else "product-card-price"
                    badge_class = "badge badge-danger" if is_soldout else "badge"
                    alert_html = f"<span class='{badge_class}'>{row['歷史低價提醒']}</span>" if row['歷史低價提醒'] else ""
                    price_display = "Sold out 斷貨" if is_soldout else f"${row['每磅均價 ($/LB)']:.1f} / LB"
                    
                    # 💡 生成透視 UI
                    trace_html = f"<div style='margin-top:6px;'><span style='font-size:11px; background-color:#EEEEEE; color:#555; padding:3px 6px; border-radius:4px;'>📄 原文: {row['報價單原文']} | 來源檔: {row['來源檔案']}</span></div>"

                    col_card, col_btn = st.columns([5, 1])
                    with col_card:
                        st.markdown(f"<div class='{card_class}'><div class='product-card-header'><span class='product-card-title'>【{row['供應商']}】 {row['標準品名']}</span></div><div class='product-card-body'>產地: <span style='color:#0066cc; font-weight:bold;'>{row['產地']}</span> | SKU: {row['SKU']}{trace_html}</div><div class='product-card-price-row'><span class='{price_class}'>{price_display}</span>{alert_html}</div></div>", unsafe_allow_html=True)
                    with col_btn:
                        st.markdown("<div style='margin-top: 35px;'></div>", unsafe_allow_html=True)
                        if not is_soldout:
                            if st.button("🛒 加入車內", key=f"t1_add_{idx}"):
                                st.session_state['quote_cart'].append({
                                    "supplier": row["供應商"], "name": row["標準品名"], "cost": float(row["每磅均價 ($/LB)"]),
                                    "final_price": 0.0, "profit_pct": 12.0, "profit_dollar": 0.0, 
                                    "note": f"產地:{row['產地']} (原文:{row['報價單原文']})" # 💡 將原文帶入購物車
                                })
                                st.toast(f"✅ 【{row['供應商']}】的 {row['標準品名']} 已加入報價車！")
            else: st.warning("🔍 沒找到符合條件的報價。")

        # ==========================================
        # ☁️ Sub-Tab 2: 所有供應商中尋找 (雲端)
        # ==========================================
        with sub_tab2:
            st.info("💡 雲端快取模式已啟動：首次搜尋較慢，後續搜尋將瞬間完成！")
            search_ph2 = st.empty()
            search_ph2.markdown(get_wavy_loading_html(), unsafe_allow_html=True)
            try:
                drive_service = get_drive_connection()
                results = drive_service.files().list(
                    q=f"'{DRIVE_FOLDER_ID}' in parents and mimeType='application/pdf' and trashed=false",
                    fields="files(id, name, createdTime)",
                    supportsAllDrives=True, includeItemsFromAllDrives=True
                ).execute()
                files = results.get('files', [])
                if not files: search_ph2.empty(); st.warning("資料夾內沒有 PDF。")
                else:
                    supplier_files = {}
                    def identify_sup(fname):
                        for s in list(HEADER_MAP.keys()):
                            if s in fname: return s
                        for kw, s in FILENAME_MAPPING.items():
                            if kw in fname: return s
                        return "未知供應商"

                    for f in files:
                        fname = f['name']
                        sup = identify_sup(fname)
                        if sup not in supplier_files: supplier_files[sup] = []
                        supplier_files[sup].append(f)
                    
                    files_to_scan = []
                    for sup, flist in supplier_files.items():
                        for f in flist:
                            ctime = f.get('createdTime')
                            if ctime:
                                try: f['fallback_time'] = datetime.datetime.strptime(ctime.split('.')[0].replace('Z',''), "%Y-%m-%dT%H:%M:%S")
                                except: f['fallback_time'] = datetime.datetime.min
                            else: f['fallback_time'] = datetime.datetime.min
                        sorted_flist = sorted(flist, key=lambda x: extract_date_from_filename(x['name']) if extract_date_from_filename(x['name']) != datetime.datetime.min else x['fallback_time'], reverse=True)
                        files_to_scan.append(sorted_flist[0])
                        
                    cloud_db = []
                    for file in files_to_scan:
                        supplier = identify_sup(file['name'])
                        parsed_items = cached_parse_cloud_pdf(file['id'], supplier, file['name'])
                        cloud_db.extend(parsed_items)
                        
                    search_ph2.empty()
                    
                    filtered_cloud_dict = {}
                    for item in cloud_db:
                        if any(alias in item["search_string"] for alias in search_aliases) and (not selected_origins or item["產地"] in selected_origins):
                            uid = f"{item['供應商']}_{item['產地']}_{item['品牌']}_{item['品名(純)']}_{item['包裝規格']}"
                            filtered_cloud_dict[uid] = item
                            
                    if filtered_cloud_dict:
                        df_cloud = pd.DataFrame(list(filtered_cloud_dict.values())).sort_values(by="換算價 ($/LB)")
                        
                        st.markdown("<h4 style='color:#1f77b4;'>🏆 雲端未建檔各品項最平：</h4>", unsafe_allow_html=True)
                        cols_c = st.columns(3)
                        col_idx_c = 0
                        
                        unique_cloud_items = df_cloud['品名(純)'].unique()
                        for u_item in unique_cloud_items[:6]:
                            group = df_cloud[df_cloud['品名(純)'] == u_item]
                            cheapest_cloud = group.iloc[0]
                            with cols_c[col_idx_c % 3]:
                                st.markdown(f"<div style='background-color:#e3f2fd; padding: 10px; border-radius: 8px; border-left: 5px solid #1976d2; margin-bottom: 10px;'><span style='font-size:11px; color:#1565c0; font-weight:bold;'>🏆 {cheapest_cloud['供應商']}</span><br><span style='font-size:14px; font-weight:bold; color:#111;'>{u_item}</span><h3 style='margin:0; color:#1565c0;'>${cheapest_cloud['換算價 ($/LB)']:.1f}/LB</h3></div>", unsafe_allow_html=True)
                            col_idx_c += 1
                        
                        st.markdown("<hr style='margin:15px 0;'>", unsafe_allow_html=True)
                        
                        for idx, row in df_cloud.iterrows():
                            col_c, col_b = st.columns([5, 1])
                            with col_c:
                                raw_unit_disp = row.get('原單位', '').strip()
                                if not raw_unit_disp: raw_unit_disp = "未知單位"
                                raw_html = f"<div style='margin-top:6px;'><span style='font-size:11px; background-color:#EEEEEE; color:#555; padding:3px 6px; border-radius:4px;'>📄 報價單原文: ${row.get('原價', '?')} / {raw_unit_disp}</span></div>"
                                
                                st.markdown(f"<div class='product-card'><div class='product-card-header'><span class='product-card-title'>【{row['供應商']}】 {row['品名(純)']}</span></div><div class='product-card-body'>產地: <span style='color:#0066cc; font-weight:bold;'>{row['產地']}</span> | 規格: {row['包裝規格']} | 品牌: {row['品牌']}<br><span style='font-size:10px; color:#888888 !important;'>來源檔: {row['來源檔案']}</span>{raw_html}</div><div class='product-card-price-row'><span class='product-card-price'>${row['換算價 ($/LB)']:.1f} / LB</span></div></div>", unsafe_allow_html=True)
                            with col_b:
                                st.markdown("<div style='margin-top: 35px;'></div>", unsafe_allow_html=True)
                                if st.button("🛒 加入車內", key=f"t2_add_{idx}"):
                                    st.session_state['quote_cart'].append({
                                        "supplier": row["供應商"], "name": row["品名(純)"], "cost": float(row["換算價 ($/LB)"]),
                                        "final_price": 0.0, "profit_pct": 12.0, "profit_dollar": 0.0, 
                                        "note": f"產地:{row['產地']} (原文:${row.get('原價','?')} / {raw_unit_disp})"
                                    })
                                    st.toast(f"✅ 【{row['供應商']}】的 {row['品名(純)']} 已加入報價車！")
                    else: st.warning(f"ℹ️ 在雲端未建檔的情報中，沒找到與 `{search_query}` 相關的產品。")
            except Exception as e: search_ph2.empty(); st.error(f"雲端解剖失敗：{e}")
