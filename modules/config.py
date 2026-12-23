import re
from datetime import datetime

ACTIVE_SUPPLIERS = [
    "一峰行",
    "哲朗",
    "形澧",
    "恆盛",
    "新興城",
    "浩新",
    "美亞",
    "萬安(遠東)",
    "金山洋行",
    "廣隆",
]

HEADER_MAP = {
    "新興城": {"LB": "新興城 $/LB", "KG": "新興城 $/KG"},
    "金山洋行": {"LB": "金山 ($/lb)", "KG": "金山 ($/KG)"},
    "廣隆": {"LB": "廣隆 $/LB", "KG": "廣隆 $/KG"},
    "哲朗": {"LB": "哲朗 $/LB", "KG": "哲朗 $/KG"},
    "浩新": {"LB": "浩新 $/LB", "KG": "浩新 $/KG"},
    "一峰行": {"LB": "一峰行 $/LB", "KG": "一峰行 $/KG"},
    "恆盛": {"LB": "恆盛 $/LB", "KG": "恆盛 $/KG"},
    "萬安(遠東)": {"LB": "萬安 ($/lb)", "KG": "萬安 ($/kg)"},
    "形澧": {"LB": "形澧 $/LB", "KG": "形澧 $/KG"},
    "美亞": {"LB": "美亞 $/LB", "KG": "美亞 $/KG"},
}

FILENAME_MAPPING = {
    "新興城": "新興城",
    "06-07-2026": "新興城",
    "廣隆": "廣隆",
    "FEB-2026": "廣隆",
    "金山": "金山洋行",
    "花貨報價單": "金山洋行",
    "29-Jun-2026": "金山洋行",
    "哲朗": "哲朗",
    "浩新": "浩新",
    "Price list": "浩新",
    "一峰行": "一峰行",
    "恆盛": "恆盛",
    "恆誠": "恆盛",
    "2026-06-22": "恆盛",
    "萬安": "萬安(遠東)",
    "Million": "萬安(遠東)",
    "New Price List": "萬安(遠東)",
    "形澧": "形澧",
    "形灃": "形澧",
    "Quotation H": "形澧",
    "OCT29": "形澧",
    "美亞": "美亞",
    "Amerasia": "美亞",
    "WM09": "美亞",
}

# 凍肉行內高頻同義詞典（繁簡、港式用字、英文部位互通）
STATIC_DICT = {
    "雞翼": ["雞翼", "中翼", "雞中翼", "中亦", "單骨翼", "雞全翼", "全翼", "翼尖", "翼中", "midjoint", "wing", "wings"],
    "雞比": ["雞比", "雞脾", "雞髀", "雞腿", "雞下脾", "雞下髀", "上脾", "全脾", "去骨雞扒", "雞扒", "脾肉", "比肉", "餅比", "餅脾", "thigh", "drumstick", "leg"],
    "雞胸": ["雞胸", "雞柳", "雞胸肉", "breast", "fillet"],
    "牛上腦": ["牛上腦", "肩胛肉眼", "肩胛", "chuckroll", "chuck", "上腦"],
    "牛小排": ["牛小排", "牛仔骨", "無骨牛小排", "帶骨牛小排", "shortrib", "short rib", "牛排"],
    "金錢展": ["金錢展", "金展", "金錢𦟌", "牛展", "牛𦟌", "牛腱", "牛腱心", "shin", "shank", "bolar"],
    "肉眼": ["肉眼", "牛肉眼", "肉眼扒", "ribeye", "rib-eye", "cube roll", "cuberoll"],
    "西冷": ["西冷", "牛西冷", "西冷扒", "striploin", "sirloin", "strip loin"],
    "牛柳": ["牛柳", "牛裡脊", "tenderloin", "fillet", "psmo"],
    "肥牛": ["肥牛", "牛胸腹", "胸腹", "牛五花", "pastrami", "plate", "short plate", "shortplate", "karubi"],
    "牛腩": ["牛腩", "坑腩", "爽腩", "崩沙腩", "brisket", "flank", "navel"],
    "牛肋條": ["牛肋條", "肋條", "牛條", "rib finger", "intercostal"],
    "牛舌": ["牛舌", "牛脷", "ox tongue", "beef tongue", "tongue"],
    "牛尾": ["牛尾", "oxtail", "ox tail"],
    "和牛": ["和牛", "wagyu", "m9", "m8", "m7", "m6", "a4", "a5"],
    "安格斯": ["安格斯", "黑毛安格斯", "angus", "cab"],
    "豬扒": ["豬扒", "豬排", "帶骨豬扒", "無骨豬扒", "豬鞍", "pork chop", "pork loin", "loin"],
    "梅肉": ["梅肉", "豬梅肉", "豬梅", "梅頭", "脢肉", "豬脢肉", "脢頭", "pork collar", "collar", "butt"],
    "豬肋排": ["豬肋排", "肋排", "排骨", "一字排", "肉排", "仔骨", "spare rib", "sparerib", "baby back"],
    "五花腩": ["五花腩", "五花肉", "豬腩", "豬五花", "腩肉", "細腩", "pork belly", "belly"],
    "豬頸肉": ["豬頸肉", "松阪豬", "豬頰肉", "pork jowl", "jowl", "collar"],
    "豬手": ["豬手", "豬腳", "豬蹄", "pork knuckle", "trotter", "hock"],
    "豬肉眼": ["豬肉眼", "豬柳", "無骨豬柳", "pork tenderloin", "pork loin"],
    "羊架": ["羊架", "羊排", "法式羊架", "lamb rack", "rack", "lamb chop"],
    "羊腩": ["羊腩", "帶皮羊腩", "羊腿", "羊肩", "lamb", "mutton", "flap", "shoulder"],
    "薯條": ["薯條", "曲薯條", "粗薯條", "幼薯條", "french fries", "fries"],
}

QUICK_SEARCH_TAGS = ["雞翼", "雞比", "西冷", "肉眼", "牛肋條", "金錢展", "肥牛", "梅肉", "豬扒", "五花腩", "羊架"]

MONTH_MAP = {
    "jan": 1, "january": 1,
    "feb": 2, "february": 2,
    "mar": 3, "march": 3,
    "apr": 4, "april": 4,
    "may": 5,
    "jun": 6, "june": 6,
    "jul": 7, "july": 7,
    "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10,
    "nov": 11, "november": 11,
    "dec": 12, "december": 12,
}


def clean_string(s):
    s = str(s).lower()
    s = re.sub(r"\s+", "", s)
    return s


def identify_supplier(filename):
    """根據檔名精準識別供應商（涵蓋 10 間供應商所有常見命名格式）"""
    if not filename:
        return "未知供應商"
    fname = str(filename).strip()
    fl = fname.lower()

    # 1. 直接比對標準供應商名稱
    for s in ACTIVE_SUPPLIERS:
        if s in fname:
            return s

    # 2. 關鍵字映射
    for kw, s in FILENAME_MAPPING.items():
        if kw.lower() in fl:
            return s

    # 3. 常見命名樣式自動辨識
    if re.search(r"^\d{2}-\d{2}-20\d{2}報價單", fname):
        return "新興城"
    if re.search(r"^20\d{2}-\d{2}-\d{2}\s*報價單", fname):
        return "恆盛"
    if re.search(r"^\d{1,2}-[a-z]+-20\d{2}\.pdf$", fl):
        return "金山洋行"
    if re.search(r"(^|[\s_\(])(w?m\d{4}|m20\d{6})", fl):
        return "美亞"
    if re.search(r"quotation\s*h", fl):
        return "形澧"

    return "未知供應商"


def extract_date_from_filename(filename):
    """從檔名抽取日期，支援 YYYY-MM-DD, YYYY.MM.DD, DD-MM-YYYY, DD-Month-YYYY, M0916 等"""
    if not filename:
        return datetime.min
    fname = str(filename)

    # YYYY-MM-DD / YYYY.MM.DD / YYYY/MM/DD
    m = re.search(r"(20\d{2})[-./](\d{1,2})[-./](\d{1,2})", fname)
    if m:
        try:
            return datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            pass

    # YYYYMMDD (e.g. M20260902)
    m = re.search(r"(20\d{2})(\d{2})(\d{2})", fname)
    if m:
        try:
            return datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            pass

    # DD-MM-YYYY / DD.MM.YYYY
    m = re.search(r"(\d{1,2})[-./](\d{1,2})[-./](20\d{2})", fname)
    if m:
        try:
            return datetime(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        except ValueError:
            pass

    # DD-Month-YYYY (支援全寫如 August / July 及縮寫如 Sep / Oct)
    m = re.search(r"(\d{1,2})[-.\s]([A-Za-z]{3,9})[-.\s](20\d{2})", fname, re.IGNORECASE)
    if m and m.group(2).lower() in MONTH_MAP:
        try:
            return datetime(int(m.group(3)), MONTH_MAP[m.group(2).lower()], int(m.group(1)))
        except ValueError:
            pass

    # Month-YYYY (e.g. FEB-2026)
    m = re.search(r"([A-Za-z]{3,9})[-.\s](20\d{2})", fname, re.IGNORECASE)
    if m and m.group(1).lower() in MONTH_MAP:
        try:
            return datetime(int(m.group(2)), MONTH_MAP[m.group(1).lower()], 1)
        except ValueError:
            pass

    # M0916 / WM0903 (假設當前年份)
    m = re.search(r"(?:^|[\s_\(])W?M(\d{2})(\d{2})\b", fname, re.IGNORECASE)
    if m:
        try:
            return datetime(datetime.now().year, int(m.group(1)), int(m.group(2)))
        except ValueError:
            pass

    # OCT29
    m = re.search(r"\b([A-Za-z]{3})(\d{1,2})\b", fname, re.IGNORECASE)
    if m and m.group(1).lower() in MONTH_MAP:
        try:
            return datetime(datetime.now().year, MONTH_MAP[m.group(1).lower()], int(m.group(2)))
        except ValueError:
            pass

    return datetime.min


def find_price_columns(vals, supplier, header_map=None):
    """在母表前 5 行尋找供應商對應的 $/LB 與 $/KG 欄位索引 (1-based)"""
    hmap = header_map or HEADER_MAP
    lb_col, kg_col = -1, -1
    sup_clean = clean_string(supplier)
    h_lb = clean_string(hmap.get(supplier, {}).get("LB", ""))
    h_kg = clean_string(hmap.get(supplier, {}).get("KG", ""))

    for r_idx in range(min(5, len(vals))):
        if not vals[r_idx]:
            continue
        for c_idx, cv in enumerate(vals[r_idx]):
            c_str = clean_string(str(cv))
            if not c_str:
                continue

            if h_lb and h_lb == c_str:
                lb_col = c_idx + 1
            elif h_kg and h_kg == c_str:
                kg_col = c_idx + 1
            elif h_lb and h_lb in c_str and lb_col == -1:
                lb_col = c_idx + 1
            elif h_kg and h_kg in c_str and kg_col == -1:
                kg_col = c_idx + 1
            elif sup_clean in c_str:
                if "kg" in c_str:
                    kg_col = c_idx + 1
                elif "lb" in c_str or "磅" in c_str:
                    lb_col = c_idx + 1
                else:
                    if lb_col == -1:
                        lb_col = c_idx + 1
                    elif kg_col == -1:
                        kg_col = c_idx + 1
        if lb_col != -1 or kg_col != -1:
            break
    return lb_col, kg_col
