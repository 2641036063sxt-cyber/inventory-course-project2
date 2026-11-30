"""Streamlit client; it never opens a database connection."""

import os

import pandas as pd
import requests
import streamlit as st

st.set_page_config(page_title="Inventory Reorder Advisor", layout="wide")
st.title("Inventory Reorder Advisor")


def api_base_url() -> str:
    try:
        return str(st.secrets.get("API_BASE_URL", os.getenv("API_BASE_URL", "http://127.0.0.1:8000"))).rstrip("/")
    except FileNotFoundError:
        return os.getenv("API_BASE_URL", "http://127.0.0.1:8000").rstrip("/")


def call_api(method: str, path: str, **kwargs):
    try:
        response = requests.request(method, f"{api_base_url()}{path}", timeout=15, **kwargs)
        response.raise_for_status()
        return response.json()
    except requests.RequestException as exc:
        detail = ""
        if exc.response is not None:
            try:
                detail = str(exc.response.json().get("detail", ""))
            except ValueError:
                detail = "The server returned an invalid response"
        st.error(f"API request failed: {detail or type(exc).__name__}")
        return None


with st.sidebar:
    st.header("Add a product")
    with st.form("add_product"):
        sku = st.text_input("SKU")
        name = st.text_input("Name")
        on_hand = st.number_input("Units on hand", min_value=0, step=1)
        demand = st.number_input("Average units sold per day", min_value=0.0, step=0.5)
        lead = st.number_input("Supplier lead days", min_value=0, step=1)
        safety = st.number_input("Safety stock", min_value=0, step=1)
        submitted = st.form_submit_button("Save product")
    if submitted:
        saved = call_api("POST", "/products", json={
            "sku": sku.strip(), "name": name.strip(), "on_hand": on_hand,
            "daily_demand": demand, "lead_days": lead, "safety_stock": safety,
        })
        if saved is not None:
            st.success(f"Saved {saved['name']}")

only_needed = st.checkbox("Show only products needing reorder")
recommendations = call_api("GET", "/recommendations", params={"only_needed": only_needed})
if recommendations is not None:
    if not recommendations:
        st.info("No matching products yet. Add one using the form.")
    else:
        rows = [
            {"SKU": row["product"]["sku"], "Product": row["product"]["name"],
             "On hand": row["product"]["on_hand"], "Reorder point": row["reorder_point"],
             "Suggested order": row["order_quantity"], "Needs reorder": row["needs_reorder"]}
            for row in recommendations
        ]
        st.dataframe(rows, use_container_width=True, hide_index=True)
        chart_rows = pd.DataFrame(rows).set_index("SKU")[["On hand", "Reorder point"]]
        st.subheader("Stock versus reorder point")
        st.bar_chart(chart_rows, x_label="SKU", y_label="Units")
        st.metric("Products needing reorder", sum(row["Needs reorder"] for row in rows))

st.caption("Suggestions are based on average daily demand, lead time and safety stock. Review quantities before purchasing.")
