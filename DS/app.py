import streamlit as st, pandas as pd

st.title("Bangkok CCTV Congestion")
cam = pd.read_csv("camera_clusters.csv")
hr = pd.read_csv("camera_hourly.csv")

tab1, tab2 = st.tabs(["Heatmap", "Hourly pattern"])
with tab1:
    st.components.v1.html(open("bangkok_congestion_heatmap.html", encoding="utf-8").read(), height=600)
with tab2:
    c = st.selectbox("Cluster", sorted(cam["cluster_name"].unique()))
    ids = cam.loc[cam["cluster_name"] == c, "camera_id"]
    st.line_chart(hr[hr["camera_id"].isin(ids)].groupby("hour")["congestion_index"].mean())