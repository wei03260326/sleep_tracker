# dashboard/dashboard.py
# -*- coding: utf-8 -*-
import os
import requests
import pandas as pd
import streamlit as st

API_BASE = os.getenv("API_BASE", "http://127.0.0.1:8000")

st.set_page_config(page_title="Sleep Tracker", layout="wide")
st.title("😴 Sleep Tracker Dashboard")

# --- Session 狀態保存 token ---
if "token" not in st.session_state:
    st.session_state["token"] = None

def auth_header():
    if st.session_state["token"]:
        return {"Authorization": f"Bearer {st.session_state['token']}"}
    return {}

with st.sidebar:
    st.header("🔐 登入 / 註冊")
    tab_login, tab_register = st.tabs(["登入", "註冊"])
    with tab_register:
        r_email = st.text_input("Email (註冊)")
        r_pwd = st.text_input("密碼", type="password")
        if st.button("建立帳號"):
            resp = requests.post(f"{API_BASE}/register", json={"email": r_email, "password": r_pwd})
            if resp.ok:
                st.success("註冊成功，請切換到登入")
            else:
                st.error(resp.json().get("detail", "註冊失敗"))

    with tab_login:
        l_email = st.text_input("Email (登入)")
        l_pwd = st.text_input("密碼", type="password")
        if st.button("登入"):
            # OAuth2PasswordRequestForm：用 form fields username/password
            data = {"username": l_email, "password": l_pwd}
            resp = requests.post(f"{API_BASE}/login", data=data)
            if resp.ok:
                st.session_state["token"] = resp.json()["access_token"]
                st.success("登入成功")
            else:
                st.error(resp.json().get("detail", "登入失敗"))

st.divider()

if not st.session_state["token"]:
    st.info("請先於左側登入或註冊。")
    st.stop()

# --- 新增紀錄 ---
st.subheader("➕ 新增睡眠紀錄")
col1, col2, col3, col4 = st.columns([1,1,1,2])
with col1:
    the_date = st.date_input("日期")
with col2:
    asleep_time = st.time_input("入睡時間")
with col3:
    wake_time = st.time_input("起床時間")
with col4:
    quality = st.slider("品質(1-5)", min_value=1, max_value=5, value=4)
note = st.text_input("備註（可留空）")

if st.button("新增"):
    payload = {
        "the_date": the_date.isoformat(),
        "asleep_time": asleep_time.isoformat(),
        "wake_time": wake_time.isoformat(),
        "quality": int(quality),
        "note": note or None
    }
    resp = requests.post(f"{API_BASE}/sleep", json=payload, headers=auth_header())
    if resp.ok:
        st.success("已新增")
    else:
        st.error(resp.text)

st.divider()

# --- 讀取列表 + 視覺化 ---
st.subheader("📋 我的睡眠紀錄")
resp = requests.get(f"{API_BASE}/sleep", headers=auth_header())
if not resp.ok:
    st.error(resp.text)
    st.stop()

rows = resp.json()
if not rows:
    st.info("尚無紀錄，請先新增。")
    st.stop()

df = pd.DataFrame(rows)
df["hours"] = df["duration_minutes"] / 60.0
df["the_date"] = pd.to_datetime(df["the_date"])

c1, c2 = st.columns([2,2], gap="large")
with c1:
    st.line_chart(df.set_index("the_date")["hours"], height=320)
with c2:
    st.bar_chart(df.set_index("the_date")["quality"].dropna(), height=320)

st.dataframe(
    df[["id","the_date","hours","quality","note"]].sort_values("the_date", ascending=False),
    use_container_width=True, height=360
)
