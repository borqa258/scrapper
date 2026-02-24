import streamlit as st
from script import load_companies, scrape_company

st.set_page_config(page_title="Stock Analyzer", layout="wide")

st.title("📊 Screener Stock Analyzer")

# Load CSV companies
companies = load_companies()

if not companies:
    st.error("CSV not loaded")
    st.stop()

# Search box
search = st.text_input("🔍 Search Company")

matches = [
    c for c in companies
    if search.lower() in c["symbol"].lower()
    or search.lower() in c["name"].lower()
] if search else []

if matches:
    selected = st.selectbox(
        "Select Company",
        matches,
        format_func=lambda x: f"{x['symbol']} - {x['name']}"
    )

    if st.button("Analyze"):
        st.info("Running analysis... check terminal output")
        scrape_company(selected["symbol"])
else:
    if search:
        st.warning("No matches found")