import re
import pdfplumber
from datetime import datetime
from modules.config import clean_string, MONTH_MAP
from modules.pdf_xray import parse_supplier_row, deep_decode_item, normalize_spaced_price
from modules.search_engine import detect_meat_category


def extract_date_from_pdf_bytes(pdf_bytes):
    """從 PDF 第 1 頁文字自動偵測報價單日期（供更新報價單自動填入日期）"""
    try:
        pdf_bytes.seek(0)
        with pdfplumber.open(pdf_bytes) as pdf:
            if not pdf.pages:
                return None
            txt = pdf.pages[0].extract_text() or ""
    except Exception:
        return None
    finally:
        pdf_bytes.seek(0)

    head = "\n".join(txt.splitlines()[:12])

    # YYYY-MM-DD / YYYY/MM/DD / YYYY.MM.DD
    m = re.search(r"(20\d{2})[-./](\d{1,2})[-./](\d{1,2})", head)
    if m:
        try:
            return datetime(int(m.group(1)), int(m.group(2)), int(m.group(3))).date()
        except ValueError:
            pass

    # DD/MM/YYYY or DD-MM-YYYY (e.g. 形灃 20/12/2026, 萬安 09/12/2026, 新興城 28/11/2026, 恆盛 22/6/2026)
    m = re.search(r"(\d{1,2})[/.-](\d{1,2})[/.-](20\d{2})", head)
    if m:
        try:
            return datetime(int(m.group(3)), int(m.group(2)), int(m.group(1))).date()
        except ValueError:
            pass

    # YYYYMMDD (e.g. Date: 20261029)
    m = re.search(r"\b(20\d{2})(\d{2})(\d{2})\b", head)
    if m:
        try:
            return datetime(int(m.group(1)), int(m.group(2)), int(m.group(3))).date()
        except ValueError:
            pass

    # DD-Month-YYYY or DD Month YYYY
    m = re.search(r"(\d{1,2})[-\s]([A-Za-z]{3,9})[-\s,]+(20\d{2})", head, re.IGNORECASE)
    if m and m.group(2).lower() in MONTH_MAP:
        try:
            return datetime(int(m.group(3)), MONTH_MAP[m.group(2).lower()], int(m.group(1))).date()
        except ValueError:
            pass

    return None


def _parse_meiya_line(line):
    """美亞食品 (Amerasia) 專屬行解析（解決舊版雲端搜尋漏掉美亞的 Bug）"""
    line = line.strip()
    if not line:
        return None
    matches = list(
        re.finditer(
            r"\$\s*(\d+(?:\.\d+)?)\s*/?\s*(lb|kg|磅|公斤|包|件|箱|盒|碟|隻|條|塊|p|k)?",
            line,
            re.IGNORECASE,
        )
    )
    if not matches:
        return None

    best_match = matches[-1]
    price_val = best_match.group(1)
    unit = (best_match.group(2) or "lb").strip()

    first_price_idx = matches[0].start()
    raw_name = line[:first_price_idx].strip()
    # 移除產品編號前綴（如 BF1023 / PK0045A）
    raw_name = re.sub(r"^[A-Z]{2}\d{3,5}[A-Z]?\s*", "", raw_name).strip()
    # 移除常見倉位／促銷雜訊字尾
    raw_name = re.sub(
        r"(♥?美亞送貨|光一|其士|嘉2威強|平林|亞洲|單△|抵|平|新|NEW|推廣|熱賣).*$",
        "",
        raw_name,
    ).strip()

    try:
        if len(raw_name) > 2 and float(price_val) > 0:
            return {"price": price_val, "unit": unit, "raw_name": raw_name}
    except ValueError:
        pass
    return None


def _parse_xingfeng_line(line):
    """形澧 / 形灃食品專屬行解析（報價一律為 $/LB，除非價錢本身明確標示 /kg 或 /k）"""
    line = line.strip()
    if len(line) < 5:
        return None

    cleaned = re.sub(r"(?<=\d)\s+(kg|g|lb|lbs|oz)\b", r"\1", line, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*([*xX])\s*", r"\1", cleaned)
    tokens = re.split(r"\s+|\|", cleaned)

    raw_price = 0.0
    price_token = ""
    raw_unit = "LB"
    for token in reversed(tokens):
        tc = re.sub(r"[^0-9\.a-zA-Z\u4e00-\u9fa5/]", "", token)
        if not tc:
            continue
        # 若價錢本身緊貼 /k 或 /kg（例如 45.0/k），才判為 KG
        m_k = re.match(r"^(\d+(?:\.\d+)?)\s*/\s*(?:kg|k)$", tc, re.IGNORECASE)
        if m_k:
            val = float(m_k.group(1))
            if 1.0 <= val <= 5000.0:
                raw_price = val
                price_token = token
                raw_unit = "KG"
                break
        if re.search(r"(kg|g|lb|lbs|oz|pc|box|箱|件|包|條|盒)$", tc.lower()):
            continue
        if re.match(r"^P\d+$", tc, re.IGNORECASE):
            continue
        if re.match(r"^\d+(?:\.\d+)?$", tc):
            val = float(tc)
            if 1.0 <= val <= 5000.0:
                raw_price = val
                price_token = token
                raw_unit = "LB"
                break

    if raw_price > 0:
        raw_name = cleaned.rsplit(price_token, 1)[0].strip()
        raw_name = re.sub(r"[\s\|]+$", "", raw_name)
        if len(clean_string(raw_name)) > 2:
            return {"price": str(raw_price), "unit": raw_unit, "raw_name": raw_name}
    return None


def extract_robust_pool(pdf_bytes, supplier):
    """
    統一深層 PDF 解析引擎（Tab 1 更新母表、Tab 4 新品雷達共用）
    回傳 dict: clean_raw -> {'price', 'unit', 'raw_name'}
    """
    robust_pool = {}
    pdf_bytes.seek(0)
    with pdfplumber.open(pdf_bytes) as pdf:
        for page in pdf.pages:
            text = page.extract_text()
            lines = text.split("\n") if text else []
            tables = page.extract_tables() or []

            if supplier in ["萬安(遠東)", "浩新", "形澧", "美亞"]:
                for table in tables:
                    for row in table:
                        row_str = " ".join([str(c).replace("\n", " ").strip() for c in row if c])
                        if row_str:
                            lines.append(row_str)

                for line in lines:
                    if supplier == "美亞":
                        parsed = _parse_meiya_line(line)
                        if parsed:
                            robust_pool[clean_string(parsed["raw_name"])] = parsed

                    elif supplier in ["萬安(遠東)", "浩新"]:
                        matches = re.finditer(
                            r"(.*?)(?:\$|HKD|HK\$)\s*(\d+(?:\.\d+)?|清)\s*(磅|/\s*LB|/\s*KG|kg|lb|件|箱|包|條|盒|/lb|/kg|/p|/k)?",
                            line,
                            re.IGNORECASE,
                        )
                        for match in matches:
                            raw_name = match.group(1).strip()
                            raw_name = re.sub(r"^(抄碼|\d+(\.\d+)?[Kk][Gg]?)\s*", "", raw_name, flags=re.IGNORECASE).strip()
                            raw_name = re.sub(r"[\$\s/\|]+$", "", raw_name).strip()
                            c_raw = clean_string(raw_name)
                            if len(c_raw) > 2:
                                robust_pool[c_raw] = {
                                    "price": match.group(2),
                                    "unit": match.group(3) or "",
                                    "raw_name": raw_name,
                                }

                    elif supplier == "形澧":
                        parsed = _parse_xingfeng_line(line)
                        if parsed:
                            robust_pool[clean_string(parsed["raw_name"])] = parsed
            else:
                for table in tables:
                    for row in table:
                        cells = [str(cell).replace("\n", "").strip() if cell else "" for cell in row]
                        parts = parse_supplier_row(supplier, cells)
                        for part in parts:
                            p_name = part[0].split("@@@")[0] if "@@@" in part[0] else part[0]
                            c_raw = clean_string(p_name)
                            if len(c_raw) > 2:
                                robust_pool[c_raw] = {"price": part[1], "unit": part[2], "raw_name": p_name}

                # 補充純文字掃描（金山洋行表格已經精準切欄，僅在無表格時才用純文字後備；先合併價錢內空格）
                if supplier != "金山洋行" or not tables:
                    for line in lines:
                        fixed_line = re.sub(r"\$\s*([\d.\s]+)", lambda m: "$" + re.sub(r"\s+", "", m.group(1)) + " ", line)
                        matches = re.finditer(
                            r"(.*?)(?:\$|HKD|HK\$)\s*(\d+(?:\.\d+)?|清)\s*(?:/\s*)?(磅|LB|KG|P|K|件|箱|包|條|盒)?",
                            fixed_line,
                            re.IGNORECASE,
                        )
                        for match in matches:
                            raw_name = match.group(1).strip()
                            raw_name = re.sub(r"^(抄碼|\d+(\.\d+)?[KkPp][Gg]?)\s*", "", raw_name).strip()
                            raw_name = re.sub(r"[\$\s/\|]+$", "", raw_name).strip()
                            c_raw = clean_string(raw_name)
                            if len(c_raw) > 2 and c_raw not in robust_pool:
                                robust_pool[c_raw] = {
                                    "price": match.group(2),
                                    "unit": match.group(3) or "",
                                    "raw_name": raw_name,
                                }
    return robust_pool


def parse_cloud_pdf_bytes(pdf_bytes, supplier, file_name):
    """
    統一雲端 PDF 盲掃解析（供 Tab 2 雲端搜尋使用，完整支援全部 10 間供應商包括美亞）
    """
    pool = extract_robust_pool(pdf_bytes, supplier)
    cloud_db = []

    for _, item in pool.items():
        raw_name_text = re.sub(r"^(抄碼|\d+(\.\d+)?[KkPp][Gg]?)\s*", "", item["raw_name"]).strip()
        raw_name_text = re.sub(r"[\$\s/\|]+$", "", raw_name_text).strip()
        if len(clean_string(raw_name_text)) < 2 or not re.search(r"[\u4e00-\u9fa5A-Za-z]", raw_name_text):
            continue

        price_str = normalize_spaced_price(item["price"])
        unit_str = str(item.get("unit", "")).strip()
        if not price_str or price_str == "清" or "sold" in price_str.lower():
            continue
        num_m = re.search(r"(\d+(?:\.\d+)?)", price_str)
        if not num_m or float(num_m.group(1)) <= 0.0:
            continue
        clean_price_num = num_m.group(1)
        if not unit_str:
            unit_str = price_str

        tagged_name = f"{raw_name_text}@@@{supplier}"
        origin, brand, clean_pname, spec, detected_unit, price_lb, price_kg = deep_decode_item(
            tagged_name, clean_price_num, unit_str
        )
        if price_lb and float(price_lb) > 0:
            raw_unit_disp = re.sub(r"[\d.\s/]+", "", unit_str).strip() or detected_unit
            category = detect_meat_category(f"{raw_name_text} {clean_pname}")
            cloud_db.append({
                "供應商": supplier,
                "產地": origin,
                "品牌": brand,
                "品名(純)": clean_pname,
                "原文": raw_name_text,
                "包裝規格": spec,
                "肉類": category,
                "換算價 ($/LB)": round(float(price_lb), 1),
                "換算價 ($/KG)": round(float(price_kg), 1) if price_kg else round(float(price_lb) * 2.2046, 1),
                "來源檔案": file_name,
                "原價": clean_price_num,
                "原單位": raw_unit_disp,
                "search_string": f"{origin} {brand} {clean_pname} {raw_name_text} {supplier}",
            })
    return cloud_db
