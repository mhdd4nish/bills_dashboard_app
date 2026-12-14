import os

import requests
import streamlit as st

def _get_backend_url() -> str:
    try:
        if "BACKEND_URL" in st.secrets:
            return str(st.secrets["BACKEND_URL"]).rstrip("/")
    except Exception:
        pass
    return os.getenv("BACKEND_URL", "http://backend:8000").rstrip("/")


BACKEND_URL = _get_backend_url()

st.set_page_config(page_title="Mini Nimbill", layout="wide")
st.title("Mini Nimbill")
st.caption("Cloud cost visibility across AWS, Azure, Snowflake, and Databricks")

with st.spinner("Checking backend health..."):
    try:
        response = requests.get(f"{BACKEND_URL}/health", timeout=5)
        response.raise_for_status()
        data = response.json()
        st.success(f"Backend: {data.get('status', 'unknown')} | Database: {data.get('database', 'unknown')}")
    except requests.RequestException as exc:
        st.error(f"Could not reach backend at {BACKEND_URL}: {exc}")
