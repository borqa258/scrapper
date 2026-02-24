import csv
import time
import requests
import re
from contextlib import contextmanager
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service
from selenium.common.exceptions import TimeoutException, NoSuchElementException
from webdriver_manager.chrome import ChromeDriverManager
from bs4 import BeautifulSoup

# =============================================================================
# CONFIGURATION
# =============================================================================
CSV_FILE = "EQUITY_L.csv"
BASE_URL = "https://www.screener.in"

# =============================================================================
# URL DETECTION LOGIC
# =============================================================================
def choose_correct_url(symbol):
    urls = [
        f"{BASE_URL}/company/{symbol}/consolidated/",
        f"{BASE_URL}/company/{symbol}/"
    ]
    session = requests.Session()
    session.headers.update({"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
    for url in urls:
        try:
            r = session.get(url, timeout=6)
            if r.status_code != 200: continue
            soup = BeautifulSoup(r.text, "html.parser")
            for v in soup.select("#top-ratios span.value"):
                txt = v.get_text(strip=True)
                if txt and any(ch.isdigit() for ch in txt): return url
            pl = soup.select_one("section#profit-loss tbody")
            if pl:
                for row in pl.select("tr"):
                    cells = row.find_all(["td", "th"])
                    if len(cells) > 1:
                        for c in cells[1:]:
                            txt = c.get_text(strip=True)
                            if txt and any(ch.isdigit() for ch in txt): return url
        except: pass
    return f"{BASE_URL}/company/{symbol}/"

# =============================================================================
# DATA EXTRACTION UTILS
# =============================================================================
class DataExtractor:
    @staticmethod
    def safe_float(text):
        if not text: return 0.0
        try:
            clean = text.replace(",", "").replace("%", "").replace("Cr", "").replace("₹", "").strip()
            return float(clean)
        except ValueError: return 0.0

    @staticmethod
    def get_header_metrics(soup):
        metrics = {}
        try:
            ratios_ul = soup.select_one("#top-ratios")
            if ratios_ul:
                for li in ratios_ul.find_all("li"):
                    name_span = li.find("span", class_="name")
                    val_span = li.find("span", class_="value")
                    if name_span and val_span:
                        metrics[name_span.get_text(strip=True)] = val_span.get_text(strip=True)
        except: pass
        return metrics

    @staticmethod
    def extract_table_data(soup, section_id):
        section = soup.select_one(f"section#{section_id}")
        if not section: return {}, []
        headers = [h.text.strip() for h in section.select("thead th")]
        years = [h for h in headers if h]
        data = {}
        rows = section.select("tbody tr")
        for row in rows:
            cells = row.find_all(["td", "th"])
            if len(cells) > 1:
                name = cells[0].text.strip()
                values = [DataExtractor.safe_float(c.text) for c in cells[1:]]
                data[name] = values
        return data, years

    @staticmethod
    def find_row(data, keywords):
        for key, val in data.items():
            clean_key = key.lower().replace("+", "").strip()
            for kw in keywords:
                if kw.lower() == clean_key or clean_key.startswith(kw.lower()):
                    return key, val
        return None, None

# =============================================================================
# SCRAPER UTILITIES
# =============================================================================
@contextmanager
def get_driver(headless=True):
    opts = Options()
    if headless: opts.add_argument("--headless=new")
    opts.add_argument("--no-sandbox")
    opts.add_argument("--disable-dev-shm-usage")
    opts.add_argument("user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64)")
    driver = webdriver.Chrome(service=Service(ChromeDriverManager().install()), options=opts)
    try: yield driver
    finally: driver.quit()

def wait_for_numeric_data(driver):
    try: WebDriverWait(driver, 15).until(lambda d: any(char.isdigit() for char in d.find_element(By.TAG_NAME, "body").text))
    except: print("⚠️ Warning: Data load timeout.")

def expand_all_sections(driver):
    print("🔧 Expanding deep data sections...")
    for sec in ["profit-loss", "balance-sheet", "cash-flow", "shareholding"]:
        try:
            btns = driver.find_elements(By.CSS_SELECTOR, f"#{sec} button.button-plain")
            for btn in btns:
                if "+" in btn.text:
                    driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", btn)
                    driver.execute_script("arguments[0].click();", btn)
                    time.sleep(0.1)
        except: pass
    time.sleep(1)

# =============================================================================
# PRINTING
# =============================================================================
def print_growth_sub_section(data, years, config, title):
    if not data or not years: return
    valid_indices = [i for i, y in enumerate(years) if "Mar" in y and "TTM" not in y]
    if len(valid_indices) < 2: return

    display_indices = valid_indices[-5:]
    display_years = [years[i] for i in display_indices]
    
    print(f"\n[{title}]")
    print(f"{'Metric':<30} | " + " | ".join([f"{y:>10}" for y in display_years]) + " | " + f"{'Avg Growth':>10}")
    print("-" * (43 + 13 * len(display_years)))

    for keywords, label in config:
        _, values = DataExtractor.find_row(data, keywords)
        if not values: continue
        
        growths = []
        row_str = f"{label:<30} | "
        
        for idx in display_indices:
            try:
                current_pos = valid_indices.index(idx)
                if current_pos == 0: yoy = 0.0
                else:
                    prev_idx = valid_indices[current_pos - 1]
                    prev, curr = values[prev_idx], values[idx]
                    yoy = ((curr - prev) / abs(prev) * 100) if prev != 0 else 0.0
                    growths.append(yoy)
            except (IndexError, ValueError): yoy = 0.0
            row_str += f"{yoy:>9.2f}% | "
        
        avg_growth = sum(growths) / len(growths) if growths else 0.0
        row_str += f"{avg_growth:>9.2f}%"
        print(row_str)

def print_all_growth_metrics(soup):
    print("\n📈 COMPREHENSIVE GROWTH ANALYSIS (Yearly Data Only - Ending Mar)")
    print("-" * 110)
    
    pl_data, pl_years = DataExtractor.extract_table_data(soup, "profit-loss")
    pl_config = [
        (["Sales", "Revenue"], "Sales Growth"),
        (["Expenses"], "Expense Growth"),
        (["Operating Profit", "Financing Profit"], "EBITDA Growth"),
        (["Interest"], "Interest Growth"),
        (["Net Profit"], "Net Profit Growth")
    ]
    print_growth_sub_section(pl_data, pl_years, pl_config, "PROFIT & LOSS GROWTH")

    bs_data, bs_years = DataExtractor.extract_table_data(soup, "balance-sheet")
    bs_config = [
        (["Reserves"], "Reserves Growth"),
        (["Borrowings"], "Borrowings Growth"),
        (["Trade Receivables"], "Trade Rec. Growth"),
        (["Cash Equivalents"], "Cash & Equiv. Growth")
    ]
    print_growth_sub_section(bs_data, bs_years, bs_config, "BALANCE SHEET GROWTH")

    cf_data, cf_years = DataExtractor.extract_table_data(soup, "cash-flow")
    cf_config = [
        (["Cash from Operating Activity"], "CFO Growth")
    ]
    print_growth_sub_section(cf_data, cf_years, cf_config, "CASH FLOW GROWTH")

def print_custom_ratios(soup):
    print("\n🔢 KEY FINANCIAL RATIOS (Yearly Data Only - Ending Mar)")
    print("-" * 110)

    # 1. Extract Data
    pl_data, pl_years = DataExtractor.extract_table_data(soup, "profit-loss")
    bs_data, bs_years = DataExtractor.extract_table_data(soup, "balance-sheet")
    cf_data, cf_years = DataExtractor.extract_table_data(soup, "cash-flow")

    # 2. Helpers to map {Year_Str: Value}
    def get_time_series(data, years, keywords):
        _, row = DataExtractor.find_row(data, keywords)
        if not row: return {}
        # Only keep "Mar" years, exclude "TTM"
        return {y: val for y, val in zip(years, row) if "Mar" in y and "TTM" not in y}

    # 3. Get Data Series
    pat_map = get_time_series(pl_data, pl_years, ["Net Profit"])
    cfo_map = get_time_series(cf_data, cf_years, ["Cash from Operating Activity"])
    
    borr_map = get_time_series(bs_data, bs_years, ["Borrowings"])
    eq_map = get_time_series(bs_data, bs_years, ["Equity Capital"])
    res_map = get_time_series(bs_data, bs_years, ["Reserves"])

    op_map = get_time_series(pl_data, pl_years, ["Operating Profit", "Financing Profit"])
    oi_map = get_time_series(pl_data, pl_years, ["Other Income"]) # Added Other Income
    dep_map = get_time_series(pl_data, pl_years, ["Depreciation"])
    int_map = get_time_series(pl_data, pl_years, ["Interest"])

    # --- NEW DATA SERIES ADDED HERE ---
    sales_map = get_time_series(pl_data, pl_years, ["Sales", "Revenue"])
    tr_map = get_time_series(bs_data, bs_years, ["Trade Receivables"])
    pbt_map = get_time_series(pl_data, pl_years, ["Profit before tax"])
    assets_map = get_time_series(bs_data, bs_years, ["Total Assets"])
    tp_map = get_time_series(bs_data, bs_years, ["Trade Payables"])
    cash_map = get_time_series(bs_data, bs_years, ["Cash Equivalents"])
    inv_map = get_time_series(bs_data, bs_years, ["Inventories", "Inventory"])
    
    # Expanding with new data required for Liquidity, Margin, Leverage, and FCF calculations
    stb_map = get_time_series(bs_data, bs_years, ["Short term Borrowings"])
    oa_map = get_time_series(bs_data, bs_years, ["Other Assets -", "Other Assets"])
    ol_map = get_time_series(bs_data, bs_years, ["Other Liabilities -", "Other Liabilities"])
    fap_map = get_time_series(cf_data, cf_years, ["Fixed assets purchased"])

    # 4. Find valid common years (Last 5 from P&L)
    all_valid_years = sorted([y for y in pl_years if "Mar" in y and "TTM" not in y])
    valid_years = all_valid_years[-5:]
    
    print(f"{'Ratio':<30} | " + " | ".join([f"{y:>10}" for y in valid_years]))
    print("-" * (30 + 13 * len(valid_years)))

    # 5. Calculation Logic
    
    # A) CFO / PAT
    row_str = f"{'CFO / PAT':<30} | "
    for y in valid_years:
        cfo = cfo_map.get(y, 0)
        pat = pat_map.get(y, 0)
        ratio = (cfo / pat) if pat != 0 else 0.0
        row_str += f"{ratio:>10.2f} | "
    print(row_str.strip(" | "))

    # B) Debt to Equity
    row_str = f"{'Debt to Equity':<30} | "
    for y in valid_years:
        debt = borr_map.get(y, 0)
        equity = eq_map.get(y, 0) + res_map.get(y, 0)
        ratio = (debt / equity) if equity != 0 else 0.0
        row_str += f"{ratio:>10.2f} | "
    print(row_str.strip(" | "))

    # C) Interest Coverage Ratio (EBIT / Interest)
    # EBIT = Operating Profit + Other Income - Depreciation
    row_str = f"{'Interest Coverage (ICR)':<30} | "
    for y in valid_years:
        op = op_map.get(y, 0)
        oi = oi_map.get(y, 0) # Other Income
        dep = dep_map.get(y, 0)
        intr = int_map.get(y, 0)
        
        ebit = op + oi - dep
        ratio = (ebit / intr) if intr != 0 else 0.0
        row_str += f"{ratio:>10.2f} | "
    print(row_str.strip(" | "))

    # D) Trade Receivables / Sales
    row_str = f"{'Trade Rec. / Sales':<30} | "
    for y in valid_years:
        tr = tr_map.get(y, 0)
        sales = sales_map.get(y, 0)
        ratio = (tr / sales) if sales != 0 else 0.0
        row_str += f"{ratio:>10.2f} | "
    print(row_str.strip(" | "))

    # E) ROE
    row_str = f"{'ROE (%)':<30} | "
    for y in valid_years:
        pat = pat_map.get(y, 0)
        equity = eq_map.get(y, 0) + res_map.get(y, 0)
        ratio = (pat / equity * 100) if equity != 0 else 0.0
        row_str += f"{ratio:>10.2f} | "
    print(row_str.strip(" | "))

    # F) ROCE
    row_str = f"{'ROCE (%)':<30} | "
    for y in valid_years:
        pbt = pbt_map.get(y, 0)
        intr = int_map.get(y, 0)
        ebit_roce = pbt + intr
        equity = eq_map.get(y, 0) + res_map.get(y, 0)
        borrowings = borr_map.get(y, 0)
        capital_employed = equity + borrowings
        ratio = (ebit_roce / capital_employed * 100) if capital_employed != 0 else 0.0
        row_str += f"{ratio:>10.2f} | "
    print(row_str.strip(" | "))

    # G) ROA
    row_str = f"{'ROA (%)':<30} | "
    for y in valid_years:
        pbt = pbt_map.get(y, 0)
        intr = int_map.get(y, 0)
        ebit = pbt + intr # Using EBIT = PBT + Interest
        
        curr_assets = assets_map.get(y, 0)
        idx = all_valid_years.index(y)
        prev_assets = assets_map.get(all_valid_years[idx - 1], curr_assets) if idx > 0 else curr_assets
        avg_assets = (curr_assets + prev_assets) / 2
        
        ratio = (ebit / avg_assets * 100) if avg_assets != 0 else 0.0
        row_str += f"{ratio:>10.2f} | "
    print(row_str.strip(" | "))

    # H) Asset Turnover
    row_str = f"{'Asset Turnover':<30} | "
    for y in valid_years:
        sales = sales_map.get(y, 0)
        
        curr_assets = assets_map.get(y, 0)
        idx = all_valid_years.index(y)
        prev_assets = assets_map.get(all_valid_years[idx - 1], curr_assets) if idx > 0 else curr_assets
        avg_assets = (curr_assets + prev_assets) / 2
        
        ratio = (sales / avg_assets) if avg_assets != 0 else 0.0
        row_str += f"{ratio:>10.2f} | "
    print(row_str.strip(" | "))

    # I) Receivable Turnover
    row_str = f"{'Receivable Turnover':<30} | "
    for y in valid_years:
        sales = sales_map.get(y, 0)
        curr_rec = tr_map.get(y, 0)
        idx = all_valid_years.index(y)
        prev_rec = tr_map.get(all_valid_years[idx - 1], curr_rec) if idx > 0 else curr_rec
        avg_rec = (curr_rec + prev_rec) / 2
        ratio = (sales / avg_rec) if avg_rec != 0 else 0.0
        row_str += f"{ratio:>10.2f} | "
    print(row_str.strip(" | "))

    # J) Payable Turnover
    row_str = f"{'Payable Turnover':<30} | "
    for y in valid_years:
        sales = sales_map.get(y, 0)
        curr_pay = tp_map.get(y, 0)
        idx = all_valid_years.index(y)
        prev_pay = tp_map.get(all_valid_years[idx - 1], curr_pay) if idx > 0 else curr_pay
        avg_pay = (curr_pay + prev_pay) / 2
        ratio = (sales / avg_pay) if avg_pay != 0 else 0.0
        row_str += f"{ratio:>10.2f} | "
    print(row_str.strip(" | "))

    # K) Cash Turnover
    row_str = f"{'Cash Turnover':<30} | "
    for y in valid_years:
        sales = sales_map.get(y, 0)
        curr_cash = cash_map.get(y, 0)
        idx = all_valid_years.index(y)
        prev_cash = cash_map.get(all_valid_years[idx - 1], curr_cash) if idx > 0 else curr_cash
        avg_cash = (curr_cash + prev_cash) / 2
        ratio = (sales / avg_cash) if avg_cash != 0 else 0.0
        row_str += f"{ratio:>10.2f} | "
    print(row_str.strip(" | "))

    # L) Inventory Turnover
    row_str = f"{'Inventory Turnover':<30} | "
    for y in valid_years:
        sales = sales_map.get(y, 0)
        curr_inv = inv_map.get(y, 0)
        idx = all_valid_years.index(y)
        prev_inv = inv_map.get(all_valid_years[idx - 1], curr_inv) if idx > 0 else curr_inv
        avg_inv = (curr_inv + prev_inv) / 2
        ratio = (sales / avg_inv) if avg_inv != 0 else 0.0
        row_str += f"{ratio:>10.2f} | "
    print(row_str.strip(" | "))

    # M) Receivable Days
    row_str = f"{'Receivable Days':<30} | "
    for y in valid_years:
        sales = sales_map.get(y, 0)
        curr_rec = tr_map.get(y, 0)
        idx = all_valid_years.index(y)
        prev_rec = tr_map.get(all_valid_years[idx - 1], curr_rec) if idx > 0 else curr_rec
        avg_rec = (curr_rec + prev_rec) / 2
        turnover = (sales / avg_rec) if avg_rec != 0 else 0.0
        days = (365 / turnover) if turnover != 0 else 0.0
        row_str += f"{days:>10.2f} | "
    print(row_str.strip(" | "))

    # N) Payable Days
    row_str = f"{'Payable Days':<30} | "
    for y in valid_years:
        sales = sales_map.get(y, 0)
        curr_pay = tp_map.get(y, 0)
        idx = all_valid_years.index(y)
        prev_pay = tp_map.get(all_valid_years[idx - 1], curr_pay) if idx > 0 else curr_pay
        avg_pay = (curr_pay + prev_pay) / 2
        turnover = (sales / avg_pay) if avg_pay != 0 else 0.0
        days = (365 / turnover) if turnover != 0 else 0.0
        row_str += f"{days:>10.2f} | "
    print(row_str.strip(" | "))

    # O) Cash Days
    row_str = f"{'Cash Days':<30} | "
    for y in valid_years:
        sales = sales_map.get(y, 0)
        curr_cash = cash_map.get(y, 0)
        idx = all_valid_years.index(y)
        prev_cash = cash_map.get(all_valid_years[idx - 1], curr_cash) if idx > 0 else curr_cash
        avg_cash = (curr_cash + prev_cash) / 2
        turnover = (sales / avg_cash) if avg_cash != 0 else 0.0
        days = (365 / turnover) if turnover != 0 else 0.0
        row_str += f"{days:>10.2f} | "
    print(row_str.strip(" | "))

    # P) Inventory Days
    row_str = f"{'Inventory Days':<30} | "
    for y in valid_years:
        sales = sales_map.get(y, 0)
        curr_inv = inv_map.get(y, 0)
        idx = all_valid_years.index(y)
        prev_inv = inv_map.get(all_valid_years[idx - 1], curr_inv) if idx > 0 else curr_inv
        avg_inv = (curr_inv + prev_inv) / 2
        turnover = (sales / avg_inv) if avg_inv != 0 else 0.0
        days = (365 / turnover) if turnover != 0 else 0.0
        row_str += f"{days:>10.2f} | "
    print(row_str.strip(" | "))

    # Q) Cash Conversion Cycle (CCC)
    row_str = f"{'Cash Conversion Cycle (Days)':<30} | "
    for y in valid_years:
        sales = sales_map.get(y, 0)
        idx = all_valid_years.index(y)
        
        curr_rec = tr_map.get(y, 0)
        prev_rec = tr_map.get(all_valid_years[idx - 1], curr_rec) if idx > 0 else curr_rec
        avg_rec = (curr_rec + prev_rec) / 2
        rec_turnover = (sales / avg_rec) if avg_rec != 0 else 0.0
        rec_days = (365 / rec_turnover) if rec_turnover != 0 else 0.0

        curr_pay = tp_map.get(y, 0)
        prev_pay = tp_map.get(all_valid_years[idx - 1], curr_pay) if idx > 0 else curr_pay
        avg_pay = (curr_pay + prev_pay) / 2
        pay_turnover = (sales / avg_pay) if avg_pay != 0 else 0.0
        pay_days = (365 / pay_turnover) if pay_turnover != 0 else 0.0

        curr_inv = inv_map.get(y, 0)
        prev_inv = inv_map.get(all_valid_years[idx - 1], curr_inv) if idx > 0 else curr_inv
        avg_inv = (curr_inv + prev_inv) / 2
        inv_turnover = (sales / avg_inv) if avg_inv != 0 else 0.0
        inv_days = (365 / inv_turnover) if inv_turnover != 0 else 0.0
        
        ccc = inv_days + rec_days - pay_days
        row_str += f"{ccc:>10.2f} | "
    print(row_str.strip(" | "))

    # R) Current Ratio
    row_str = f"{'Current Ratio':<30} | "
    for y in valid_years:
        ca = oa_map.get(y, 0)
        cl = ol_map.get(y, 0) + stb_map.get(y, 0)
        ratio = (ca / cl) if cl != 0 else 0.0
        row_str += f"{ratio:>10.2f} | "
    print(row_str.strip(" | "))

    # S) Quick Ratio
    row_str = f"{'Quick Ratio (Acid Test)':<30} | "
    for y in valid_years:
        ca = oa_map.get(y, 0)
        qa = ca - inv_map.get(y, 0)
        cl = ol_map.get(y, 0) + stb_map.get(y, 0)
        ratio = (qa / cl) if cl != 0 else 0.0
        row_str += f"{ratio:>10.2f} | "
    print(row_str.strip(" | "))

    # T) Net Profit Margin
    row_str = f"{'Net Profit Margin (%)':<30} | "
    for y in valid_years:
        pat = pat_map.get(y, 0)
        sales = sales_map.get(y, 0)
        ratio = (pat / sales * 100) if sales != 0 else 0.0
        row_str += f"{ratio:>10.2f} | "
    print(row_str.strip(" | "))

    # U) EBITDA Margin / OPM
    row_str = f"{'EBITDA Margin / OPM (%)':<30} | "
    for y in valid_years:
        op = op_map.get(y, 0)
        sales = sales_map.get(y, 0)
        ratio = (op / sales * 100) if sales != 0 else 0.0
        row_str += f"{ratio:>10.2f} | "
    print(row_str.strip(" | "))

    # V) Debt to Asset Ratio
    row_str = f"{'Debt to Asset Ratio':<30} | "
    for y in valid_years:
        borr = borr_map.get(y, 0)
        assets = assets_map.get(y, 0)
        ratio = (borr / assets) if assets != 0 else 0.0
        row_str += f"{ratio:>10.2f} | "
    print(row_str.strip(" | "))

    # W) Free Cash Flow (FCF)
    row_str = f"{'Free Cash Flow (FCF)':<30} | "
    for y in valid_years:
        cfo = cfo_map.get(y, 0)
        fap = fap_map.get(y, 0) # Screener displays Capex as negative, taking absolute value
        fcf = cfo - abs(fap)
        row_str += f"{fcf:>10.2f} | "
    print(row_str.strip(" | "))

    # X) FCF to Sales
    row_str = f"{'FCF to Sales (%)':<30} | "
    for y in valid_years:
        cfo = cfo_map.get(y, 0)
        fap = fap_map.get(y, 0)
        fcf = cfo - abs(fap)
        sales = sales_map.get(y, 0)
        ratio = (fcf / sales * 100) if sales != 0 else 0.0
        row_str += f"{ratio:>10.2f} | "
    print(row_str.strip(" | "))

def print_raw_tables(soup):
    for sec_id, title in [("profit-loss", "PROFIT & LOSS"), ("balance-sheet", "BALANCE SHEET"), ("cash-flow", "CASH FLOW")]:
        print(f"\n📘 {title}")
        print("-" * 100)
        sec = soup.select_one(f"section#{sec_id}")
        if not sec: continue
        headers = [h.text.strip() for h in sec.select("thead th")]
        print(" | ".join(headers))
        print("=" * 100)
        for tr in sec.select("tbody tr"):
            row_text = [c.text.strip() for c in tr.find_all(["th", "td"])]
            if any(row_text): print(" | ".join(row_text))

def print_shareholding(soup):
    print(f"\n👥 SHAREHOLDING PATTERN")
    print("-" * 100)
    sec = soup.select_one("#shareholding")
    if sec:
        for tr in sec.select("table tbody tr"):
             cells = [c.text.strip() for c in tr.find_all(["td", "th"])]
             if any(cells): print(" | ".join(cells))

def print_common_size_analysis(soup):
    print("\n📊 COMMON SIZE ANALYSIS (LAST 5 YEARS - Mar ONLY)")
    print("-" * 100)
    pl_data, pl_years = DataExtractor.extract_table_data(soup, "profit-loss")
    bs_data, bs_years = DataExtractor.extract_table_data(soup, "balance-sheet")

    def print_section(data, years, base_keywords, title):
        if not data: return
        _, base_row = DataExtractor.find_row(data, base_keywords)
        if not base_row: return
        valid_indices = [i for i, y in enumerate(years) if "Mar" in y and "TTM" not in y]
        display_indices = valid_indices[-5:]
        if not display_indices: return

        print(f"\n[{title}]")
        print(f"{'Item':<30} | " + " | ".join([f"{years[i]:>10}" for i in display_indices]))
        print("-" * (30 + 13 * len(display_indices)))
        
        for name, values in data.items():
            # Filter out percentages, EPS, and growth rows to prevent nonsensical divisions
            if len(values) < len(years) or "growth" in name.lower() or "%" in name or "eps" in name.lower(): continue
            row_str = f"{name:<30} | "
            for i in display_indices:
                pct = (values[i] / base_row[i] * 100) if base_row[i] != 0 else 0.0
                row_str += f"{pct:>9.2f}% | "
            print(row_str.strip(" | "))

    print_section(pl_data, pl_years, ["Sales", "Revenue", "Interest Earned"], "P&L Common Size (Base: Sales)")
    print_section(bs_data, bs_years, ["Total Assets"], "Balance Sheet Common Size (Base: Assets)")

# =============================================================================
# MAIN
# =============================================================================
def scrape_company(symbol):
    url = choose_correct_url(symbol)
    print(f"\n🌐 Using URL: {url}")
    with get_driver() as driver:
        driver.get(url)
        try:
            wait_for_numeric_data(driver)
            expand_all_sections(driver)
            soup = BeautifulSoup(driver.page_source, "html.parser")
            name = soup.find("h1").text.strip() if soup.find("h1") else symbol
            
            print("="*100)
            print(f"REPORT: {name} ({symbol})")
            print("="*100)

            print_raw_tables(soup)
            print_shareholding(soup)
            print_common_size_analysis(soup)
            print_all_growth_metrics(soup)
            print_custom_ratios(soup)

            print("\n✅ Analysis Complete.")
        except Exception as e:
            print(f"❌ Error: {e}")

def load_companies():
    try:
        with open(CSV_FILE, newline="", encoding="utf-8") as f:
            return [{"symbol": r["SYMBOL"].strip(), "name": r["NAME OF COMPANY"].strip()} for r in csv.DictReader(f)]
    except Exception as e:
        print(f"❌ Error loading CSV: {e}")
        return []

def main():
    companies = load_companies()
    if not companies: return
    
    q = input("\n🔍 Search Company (Symbol/Name): ").strip().lower()
    matches = [c for c in companies if q in c["symbol"].lower() or q in c["name"].lower()]
    
    if not matches:
        print("❌ No matches found.")
        return

    for i, c in enumerate(matches[:5], 1):
        print(f"{i}. {c['symbol']} - {c['name']}")
    
    try:
        sel_input = input("\nSelect Number: ")
        if not sel_input: return
        sel = int(sel_input) - 1
        if 0 <= sel < len(matches):
            scrape_company(matches[sel]["symbol"])
    except ValueError:
        print("❌ Invalid input.")

if __name__ == "__main__":
    main()