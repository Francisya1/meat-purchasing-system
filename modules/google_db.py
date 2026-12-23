import re
from datetime import datetime
import streamlit as st
import gspread
from google.oauth2.service_account import Credentials
from googleapiclient.discovery import build

from modules.config import ACTIVE_SUPPLIERS, HEADER_MAP, clean_string
from modules.search_engine import build_master_products

DEFAULT_SHEET_ID = "181Zx5T1OLwnE08uf86-_bi_FK22PwCfbuB_Pr7AG2rE"
DEFAULT_DRIVE_FOLDER_ID = "0AIplxVbt1LTaUk9PVA"

SUPPLIERS = ["新興城", "金山洋行", "廣隆", "哲朗", "浩新", "一峰行", "恆盛", "萬安(遠東)"]

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
]


def _get_sheet_id():
    try:
        return st.secrets.get("sheet_id", DEFAULT_SHEET_ID)
    except Exception:
        return DEFAULT_SHEET_ID


def _get_drive_folder_id():
    try:
        return st.secrets.get("drive_folder_id", DEFAULT_DRIVE_FOLDER_ID)
    except Exception:
        return DEFAULT_DRIVE_FOLDER_ID


NEW_SHEET_ID = DEFAULT_SHEET_ID
DRIVE_FOLDER_ID = DEFAULT_DRIVE_FOLDER_ID


@st.cache_resource
def get_google_credentials():
    """快取 Service Account 憑證，供多執行緒安全建立獨立 Drive Client"""
    s_dict = st.secrets["gcp_service_account"]
    return Credentials.from_service_account_info(s_dict, scopes=SCOPES)


def get_google_connection():
    creds = get_google_credentials()
    gc = gspread.authorize(creds)
    sh = gc.open_by_key(_get_sheet_id())
    drive_service = build("drive", "v3", credentials=creds, cache_discovery=False)
    return gc, sh, drive_service


def get_drive_connection():
    """建立獨立且執行緒安全的 Drive Service（使用已快取憑證，速度極快）"""
    creds = get_google_credentials()
    return build("drive", "v3", credentials=creds, cache_discovery=False)


@st.cache_data(ttl=600, show_spinner=False)
def fetch_all_google_data():
    gc, sh, _ = get_google_connection()

    mapping_data = sh.worksheet("Mapping").get_all_records()
    target_dict = {}
    for row in mapping_data:
        sup = str(row.get("供應商", "")).strip()
        raw_name = str(row.get("供應商原文", "")).strip()
        sku = str(row.get("對應SKU", "")).strip()
        if sup and raw_name and sku:
            target_dict.setdefault(sup, []).append({"sku": sku, "name": raw_name})

    cat_data = {}
    global_origins = set()
    for cat in ["Beef", "Pork", "Chicken", "Lamp"]:
        try:
            ws = sh.worksheet(cat)
            vals = ws.get_all_values()
            cat_data[cat] = vals
            if len(vals) > 2:
                for r in vals[2:]:
                    if len(r) > 1 and str(r[1]).strip():
                        global_origins.add(str(r[1]).strip())
        except Exception:
            cat_data[cat] = []

    try:
        hist_vals = sh.worksheet("History_Log").get_all_values()
    except Exception:
        hist_vals = []

    ignore_dict = {}
    try:
        ignore_data = sh.worksheet("Ignore_List").get_all_records()
        for row in ignore_data:
            sup = str(row.get("供應商", "")).strip()
            val = str(row.get("供應商原文", "")).strip()
            if sup and val:
                ignore_dict.setdefault(sup, []).append(val)
    except Exception:
        pass

    return target_dict, cat_data, hist_vals, sorted(list(global_origins)), ignore_dict


def parse_history_records(hist_vals):
    """完整解析 History_Log（保留供應商、原文、$/LB、$/KG 與日期）"""
    records = []
    if not hist_vals or len(hist_vals) <= 1:
        return records

    for hr in hist_vals[1:]:
        if len(hr) < 6:
            continue
        try:
            if len(hr) >= 7 and re.match(r"^\d{4}-\d{2}-\d{2}", str(hr[1]).strip()):
                date_str = str(hr[1]).strip().split()[0]
                sup = str(hr[2]).strip()
                sku = str(hr[3]).strip()
                raw_name = str(hr[4]).strip()
                price_lb_str = str(hr[5]).strip()
                price_kg_str = str(hr[6]).strip()
            else:
                date_str = str(hr[0]).strip().split()[0]
                sup = str(hr[1]).strip()
                sku = str(hr[2]).strip()
                raw_name = str(hr[3]).strip()
                price_lb_str = str(hr[4]).strip()
                price_kg_str = str(hr[5]).strip()

            if sku == "系統紀錄" or not sku:
                continue

            q_date = datetime.strptime(date_str, "%Y-%m-%d")
            p_lb = float(price_lb_str)
            if p_lb <= 0:
                continue
            try:
                p_kg = float(price_kg_str)
            except Exception:
                p_kg = round(p_lb * 2.2046, 1)

            records.append({
                "date": q_date,
                "date_str": date_str,
                "supplier": sup,
                "sku": sku,
                "raw_name": raw_name,
                "price": round(p_lb, 1),
                "price_kg": round(p_kg, 1),
            })
        except Exception:
            continue
    return records


def get_supplier_latest_dates(hist_vals):
    """正確取每個供應商真正最新的報價日期（max）"""
    latest = {}
    if not hist_vals or len(hist_vals) <= 1:
        return latest

    for row in hist_vals[1:]:
        if len(row) < 6:
            continue
        if len(row) >= 7 and re.match(r"^\d{4}-\d{2}-\d{2}", str(row[1]).strip()):
            date_val = str(row[1]).strip().split()[0]
            sup = str(row[2]).strip()
        else:
            date_val = str(row[0]).strip().split()[0]
            sup = str(row[1]).strip()

        if sup and re.match(r"^\d{4}-\d{2}-\d{2}$", date_val):
            if sup not in latest or date_val > latest[sup]:
                latest[sup] = date_val
    return latest


@st.cache_data(ttl=600, show_spinner=False)
def get_prepared_master_bundle():
    """
    一次性快取所有已預處理的母表資料與歷史索引，
    令每次點擊按鈕／篩選重跑只需 <10ms！
    """
    target_dict, cat_data, hist_vals, global_origins, ignore_dict = fetch_all_google_data()
    parsed_history = parse_history_records(hist_vals)
    latest_dates = get_supplier_latest_dates(hist_vals)
    master_products = build_master_products(cat_data, target_dict, parsed_history, latest_dates, HEADER_MAP)
    return (
        target_dict,
        cat_data,
        hist_vals,
        global_origins,
        ignore_dict,
        parsed_history,
        latest_dates,
        master_products,
    )


def clear_all_db_caches():
    fetch_all_google_data.clear()
    get_prepared_master_bundle.clear()
