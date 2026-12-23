import re
from difflib import SequenceMatcher
from modules.config import STATIC_DICT, HEADER_MAP, find_price_columns

# 港式 / 繁簡常見異體字統一
CHAR_NORMALIZE = str.maketrans({
    "𦟌": "展",
    "腱": "展",
    "髀": "脾",
    "脢": "梅",
    "脷": "舌",
    "鸡": "雞",
    "猪": "豬",
    "鸭": "鴨",
    "鹅": "鵝",
    "鱼": "魚",
    "虾": "蝦",
    "国": "國",
    "澳": "澳",
    "纽": "紐",
    "兰": "蘭",
    "东": "東",
    "广": "廣",
    "万": "萬",
    "丰": "豐",
    "华": "華",
    "冻": "凍",
    "鲜": "鮮",
})

CATEGORY_KEYWORDS = {
    "Beef": ["牛", "beef", "wagyu", "和牛", "安格斯", "angus", "ribeye", "肉眼", "西冷", "striploin", "sirloin", "tenderloin", "牛柳", "brisket", "chuck", "shortrib", "牛仔骨", "肥牛", "oxtail", "ox ", "pastrami"],
    "Pork": ["豬", "猪", "pork", "梅肉", "脢肉", "梅頭", "五花", "腩肉", "豬扒", "豬排", "豬頸", "豬手", "豬腳", "豬鞍", "肋排", "排骨", "iberico", "黑毛豬", "collar", "belly", "jowl", "sparerib"],
    "Chicken": ["雞", "鸡", "chicken", "中翼", "雞翼", "雞中翼", "雞脾", "雞髀", "雞比", "雞扒", "雞胸", "雞柳", "雞腿", "雞腎", "雞腳", "翼尖", "wing", "thigh", "drumstick", "breast"],
    "Lamp": ["羊", "lamb", "mutton", "羊架", "羊排", "羊腩", "羊腿", "羊肩", "rack"],
}


def normalize_text(text):
    if not text:
        return ""
    s = str(text).lower().translate(CHAR_NORMALIZE)
    s = re.sub(r"[\s\-_/|()（）\[\]【】.,，。:：*×]+", "", s)
    return s


def expand_token(token):
    """為單個關鍵字展開所有同義詞"""
    norm_t = normalize_text(token)
    if not norm_t:
        return set()
    aliases = {norm_t}
    for key, vals in STATIC_DICT.items():
        norm_key = normalize_text(key)
        norm_vals = [normalize_text(v) for v in vals]
        if norm_t == norm_key or norm_t in norm_vals or (len(norm_t) >= 2 and (norm_t in norm_key or norm_key in norm_t)):
            aliases.add(norm_key)
            aliases.update(norm_vals)
    return {a for a in aliases if a}


def parse_query(query):
    """支援空格／逗號分隔的多關鍵字搜尋，每個詞獨立做同義詞展開"""
    if not query or not str(query).strip():
        return [], []
    raw_tokens = [t.strip() for t in re.split(r"[\s,，+]+", str(query).strip()) if t.strip()]
    token_groups = []
    display_terms = []
    for tok in raw_tokens:
        expanded = expand_token(tok)
        if expanded:
            token_groups.append(expanded)
            display_terms.append((tok, sorted(expanded)))
    return token_groups, display_terms


def score_match(token_groups, full_text, sku=""):
    """
    多關鍵字 AND 評分引擎：
    - 每個輸入的詞組都必須命中（完全包含或高相似度模糊命中）
    - 回傳 (matched: bool, score: float)
    """
    if not token_groups:
        return True, 1.0

    norm_text = normalize_text(full_text)
    norm_sku = normalize_text(sku)
    combined = f"{norm_sku}{norm_text}"
    raw_lower = f"{sku} {full_text}".lower()
    if not combined:
        return False, 0.0

    total_score = 0.0
    for group in token_groups:
        best_token_score = 0.0
        # 1. 精準子字串命中（純英文短詞要求單字邊界，避免 WINGHAM 誤中 wing）
        for alias in group:
            if alias == norm_sku and norm_sku:
                best_token_score = max(best_token_score, 120.0)
            elif re.match(r"^[a-z0-9]+$", alias):
                if re.search(rf"(?<![a-z]){re.escape(alias)}(?![a-z])", raw_lower):
                    best_token_score = max(best_token_score, 60.0 + min(len(alias) * 5.0, 30.0))
            elif alias in combined:
                best_token_score = max(best_token_score, 60.0 + min(len(alias) * 5.0, 30.0))

        # 2. 模糊容錯比對（僅針對中文字詞且 >= 2 字，避免英文品牌誤觸）
        if best_token_score == 0.0:
            for alias in group:
                if len(alias) >= 2 and re.search(r"[\u4e00-\u9fa5]", alias):
                    win = len(alias)
                    if len(norm_text) >= win:
                        best_ratio = 0.0
                        for i in range(0, len(norm_text) - win + 1):
                            r = SequenceMatcher(None, alias, norm_text[i:i + win]).ratio()
                            if r > best_ratio:
                                best_ratio = r
                        if best_ratio >= 0.78:
                            best_token_score = max(best_token_score, best_ratio * 45.0)
                    else:
                        r = SequenceMatcher(None, alias, norm_text).ratio()
                        if r >= 0.78:
                            best_token_score = max(best_token_score, r * 45.0)

        if best_token_score == 0.0:
            return False, 0.0
        total_score += best_token_score

    return True, total_score


def detect_meat_category(text):
    """判斷雲端 PDF 貨品的肉類分類，讓肉類篩選對雲端搜尋同樣生效"""
    norm = normalize_text(text)
    scores = {}
    for cat, kws in CATEGORY_KEYWORDS.items():
        sc = sum(1 for kw in kws if normalize_text(kw) in norm)
        if sc > 0:
            scores[cat] = sc
    if not scores:
        return "Other"
    return max(scores.items(), key=lambda x: x[1])[0]


def build_master_products(cat_data, target_dict, parsed_history, latest_dates, header_map=None):
    """將 Google Sheets 四大母表整合成結構化產品清單，供搜尋頁與走勢分析頁共用"""
    hmap = header_map or HEADER_MAP

    # 預先索引每個 SKU 的歷史價錢（避免迴圈內重複掃全表）
    sku_hist_map = {}
    for rec in parsed_history:
        p = rec.get("price", 0)
        if p and p > 0:
            sku_hist_map.setdefault(rec["sku"], []).append(rec)

    # 預先索引 (supplier, sku) -> raw_name
    raw_lookup = {}
    for sup_name, items in target_dict.items():
        for it in items:
            raw_lookup.setdefault((sup_name, it["sku"]), it["name"])

    products = []
    for sheet_name, all_vals in cat_data.items():
        if not all_vals or len(all_vals) <= 2:
            continue
        sup_cols = {}
        for sup_name in hmap.keys():
            lb_col, _ = find_price_columns(all_vals, sup_name, hmap)
            if lb_col != -1:
                sup_cols[sup_name] = lb_col - 1

        for r in all_vals[2:]:
            if not r:
                continue
            sku = str(r[0]).strip()
            if not sku:
                continue
            origin = str(r[1]).strip() if len(r) > 1 and str(r[1]).strip() else "未標明"
            name_parts = [str(r[i]).strip() for i in range(1, min(6, len(r))) if str(r[i]).strip()]
            std_name = " | ".join(name_parts) if name_parts else sku

            hist_recs = sku_hist_map.get(sku, [])
            valid_past_prices = [x["price"] for x in hist_recs]
            hist_min = min(valid_past_prices) if valid_past_prices else None
            hist_avg = (sum(valid_past_prices) / len(valid_past_prices)) if valid_past_prices else None

            quotes = []
            for sup_name, col_idx in sup_cols.items():
                p_val_str = str(r[col_idx]).strip() if col_idx < len(r) else ""
                nums = re.findall(r"\d+\.?\d*", p_val_str)
                num_val = float(nums[0]) if nums else 0.0
                is_sold_out = ("sold out" in p_val_str.lower()) or (num_val <= 0.0)
                raw_name = raw_lookup.get((sup_name, sku), "")

                # 如果母表空格而且從未 Mapping 過，跳過不製造雜訊
                if not p_val_str and not raw_name:
                    continue

                price_lb = None if is_sold_out else round(num_val, 1)
                is_hist_low = (price_lb is not None and hist_min is not None and price_lb <= hist_min)
                was_hot_soldout = (is_sold_out and len(valid_past_prices) > 0)

                quotes.append({
                    "supplier": sup_name,
                    "price_lb": price_lb,
                    "price_kg": round(price_lb * 2.2046, 1) if price_lb is not None else None,
                    "is_sold_out": is_sold_out,
                    "is_hist_low": is_hist_low,
                    "was_hot_soldout": was_hot_soldout,
                    "raw_name": raw_name or "手動填入／未綁定原文",
                    "source_file": f"{sup_name}_{latest_dates.get(sup_name, '未知日期')}.pdf",
                    "last_updated": latest_dates.get(sup_name, ""),
                })

            if not quotes:
                continue

            # 有貨的按價錢由低到高排，斷貨放最後
            quotes.sort(key=lambda q: (1 if q["is_sold_out"] else 0, q["price_lb"] if q["price_lb"] is not None else 999999.0))
            in_stock_quotes = [q for q in quotes if not q["is_sold_out"]]
            cheapest_quote = in_stock_quotes[0] if in_stock_quotes else None

            products.append({
                "sku": sku,
                "category": sheet_name,
                "origin": origin,
                "std_name": std_name,
                "search_blob": f"{sku} {origin} {std_name} " + " ".join(q["raw_name"] for q in quotes),
                "quotes": quotes,
                "in_stock_count": len(in_stock_quotes),
                "cheapest_price": cheapest_quote["price_lb"] if cheapest_quote else None,
                "cheapest_supplier": cheapest_quote["supplier"] if cheapest_quote else None,
                "has_hist_low": any(q["is_hist_low"] for q in in_stock_quotes),
                "hist_min": round(hist_min, 1) if hist_min is not None else None,
                "hist_avg": round(hist_avg, 1) if hist_avg is not None else None,
            })

    return products
