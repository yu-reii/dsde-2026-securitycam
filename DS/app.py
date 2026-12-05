"""Bangkok CCTV Congestion Dashboard.

Run:  streamlit run app.py
Needs: streamlit, pandas, plotly>=5.24

Reads the CSV files exported by ds_analysis.ipynb (and two small extra files,
camera_district.csv and date_rain.csv, exported from the DuckDB warehouse).

Important: congestion_index = pcu_total / (that camera's own 95th percentile) * 100.
So it tells us WHEN a camera is busy compared with its own normal, not WHICH camera
carries more traffic. Every chart here compares a camera with itself.
"""
from pathlib import Path

import pandas as pd
import plotly.express as px
import streamlit as st

# ---------- Paths: look next to app.py first, then in ../DS ----------
HERE = Path(__file__).resolve().parent
DATA_DIR = next(
    (d for d in [HERE / "data", HERE.parent / "DS" / "data"]
     if (d / "camera_clusters.csv").exists()),
    HERE,
)

CLUSTER_COLORS = {
    "Morning peak": "#E8A33D",
    "Midday peak": "#3A9E6F",
    "Late-afternoon rise": "#4C6FD1",
}
HOURS = list(range(6, 18))  # daytime only (06:00-17:59)
MAP_STYLE = "carto-positron"

st.set_page_config(page_title="Bangkok CCTV Congestion", layout="wide")


def show(fig):
    """Full-width chart that works on both old and new Streamlit versions."""
    try:
        st.plotly_chart(fig, width="stretch")
    except Exception:
        st.plotly_chart(fig, use_container_width=True)


def show_table(data):
    try:
        st.dataframe(data, width="stretch")
    except Exception:
        st.dataframe(data, use_container_width=True)


@st.cache_data
def load():
    cam = pd.read_csv(DATA_DIR / "camera_clusters.csv")
    cam["road_type"] = cam["road_type"].fillna("unknown")

    names_file = DATA_DIR / "camera_district.csv"
    if names_file.exists():
        cam = cam.merge(pd.read_csv(names_file), on="camera_id", how="left")
    for col in ["name_en", "district"]:
        if col not in cam:
            cam[col] = None
    cam["name_en"] = cam["name_en"].fillna(
        "camera " + cam["camera_id"].astype(str))
    cam["district"] = cam["district"].fillna("unknown")

    hourly = pd.read_csv(DATA_DIR / "camera_hourly.csv")
    hourly = hourly[hourly["hour"].isin(HOURS)].copy()
    # Compare each camera with ITSELF: z-score across its own 12 daytime hours.
    g = hourly.groupby("camera_id")["congestion_index"]
    hourly["vs_normal"] = (hourly["congestion_index"] -
                           g.transform("mean")) / g.transform("std")
    hourly["vs_normal"] = hourly["vs_normal"].fillna(0)

    date_hr = pd.read_csv(DATA_DIR / "date_hourly.csv")
    daytype = pd.read_csv(DATA_DIR / "hourly_weekday_weekend.csv")
    rain_file = DATA_DIR / "date_rain.csv"
    rain = pd.read_csv(rain_file) if rain_file.exists() else None
    return cam, hourly, date_hr, daytype, rain


cam, hourly, date_hr, daytype, rain = load()

# ---------- Header ----------
st.title("Bangkok CCTV Congestion: when is each spot busy?")
st.caption(
    "100 BMA cameras, 25-31 Aug 2026, daytime 06:00-17:59. "
    "Colours show congestion **compared with that camera's own normal** "
    "(red = busier than usual, blue = quieter than usual). "
    "The index is scaled per camera, so it does not rank which spot carries more traffic."
)

with st.expander("Key findings", expanded=True):
    st.markdown(
        """
- Congestion climbs from about **30 at 06:00 to about 47 by 11:00**, then stays high until 17:00.
- Cameras follow **three daily patterns**: morning peak (26), midday peak (42), late-afternoon rise (32).
  The groups overlap (silhouette about 0.18), so read them as tendencies.
- Road type, lanes, signals and nearby transit **do not explain** which pattern a camera follows.
- **Weekdays** are busier than weekends in the early morning and late afternoon.
- **Rain showed no measurable effect** for the same camera at the same hour (+0.13 points, p = 0.67).
"""
    )

# ---------- Sidebar filters (apply to every tab) ----------
st.sidebar.header("Filters")
all_clusters = [c for c in CLUSTER_COLORS if c in set(cam["cluster_name"])]
clusters = st.sidebar.multiselect(
    "Daily pattern (cluster)", all_clusters, default=all_clusters)
all_roads = sorted(cam["road_type"].unique())
roads = st.sidebar.multiselect("Road type", all_roads, default=all_roads)
all_districts = sorted(cam["district"].unique())
districts = st.sidebar.multiselect("District", all_districts, default=[],
                                   placeholder="All districts")
transit_only = st.sidebar.checkbox(
    "Only cameras with a transit station within 500 m")
signal_only = st.sidebar.checkbox(
    "Only cameras with a traffic signal within 100 m")

f = cam[cam["cluster_name"].isin(clusters) & cam["road_type"].isin(roads)]
if districts:
    f = f[f["district"].isin(districts)]
if transit_only:
    f = f[f["transit"] > 0]
if signal_only:
    f = f[f["signals"] > 0]

if f.empty:
    st.warning("No cameras match the current filters.")
    st.stop()

h = hourly.merge(f[["camera_id", "lat", "lon", "cluster_name", "name_en", "district"]],
                 on="camera_id")

# ---------- KPIs ----------
peak = h.loc[h.groupby("camera_id")["vs_normal"].idxmax(), "hour"]
k1, k2, k3, k4 = st.columns(4)
k1.metric("Cameras shown", f"{len(f)} / {len(cam)}")
k2.metric("Districts", f["district"].nunique())
k3.metric("Most common peak hour", f"{int(peak.mode().iloc[0]):02d}:00")
k4.metric("Near transit", f"{100 * (f['transit'] > 0).mean():.0f}%")

tab_map, tab_when, tab_days, tab_dist, tab_data = st.tabs(
    ["Map by hour", "When is each camera busy",
        "Days and rain", "Districts", "Data"]
)

# ---------- Tab 1: map by hour ----------
with tab_map:
    mode = st.radio("View", ["Slider", "Play animation"], horizontal=True)
    map_args = dict(
        lat="lat", lon="lon", color="vs_normal",
        color_continuous_scale="RdBu_r", range_color=(-2, 2),
        hover_name="name_en",
        hover_data={"camera_id": True, "cluster_name": True, "district": True,
                    "congestion_index": ":.1f", "vs_normal": ":.2f",
                    "lat": False, "lon": False},
        labels={"vs_normal": "vs own normal (SD)"},
        zoom=10.3, height=620,
        center={"lat": f["lat"].mean(), "lon": f["lon"].mean()},
    )
    if mode == "Slider":
        hour = st.slider("Hour of day", 6, 17, 8, format="%d:00")
        now = h[h["hour"] == hour]
        left, right = st.columns([3, 1])
        with left:
            fig = px.scatter_map(now, **map_args)
            fig.update_traces(marker=dict(size=13))
            fig.update_layout(map_style=MAP_STYLE,
                              margin=dict(l=0, r=0, t=0, b=0))
            show(fig)
        with right:
            st.markdown(f"**Busiest vs usual at {hour:02d}:00**")
            top = (now.nlargest(10, "vs_normal")[["name_en", "district", "vs_normal"]]
                      .rename(columns={"name_en": "camera", "vs_normal": "SD"})
                      .round(2).reset_index(drop=True))
            show_table(top)
            share = (now["vs_normal"] > 0.5).mean()
            st.caption(f"{share:.0%} of shown cameras are clearly busier than usual "
                       "(more than 0.5 SD above their own average).")
    else:
        fig = px.scatter_map(h.sort_values(
            "hour"), animation_frame="hour", **map_args)
        fig.update_traces(marker=dict(size=13))
        fig.update_layout(map_style=MAP_STYLE, margin=dict(l=0, r=0, t=0, b=0))
        show(fig)
        st.caption("Press ▶ to play the day from 06:00 to 17:00.")

    st.markdown("**Daily pattern of each camera**")
    fig = px.scatter_map(
        f, lat="lat", lon="lon", color="cluster_name",
        color_discrete_map=CLUSTER_COLORS, hover_name="name_en",
        hover_data={"camera_id": True, "district": True, "road_type": True,
                    "lat": False, "lon": False},
        zoom=10.3, height=500,
    )
    fig.update_traces(marker=dict(size=12))
    fig.update_layout(map_style=MAP_STYLE, margin=dict(l=0, r=0, t=0, b=0),
                      legend_title_text="pattern")
    show(fig)

# ---------- Tab 2: when is each camera busy ----------
with tab_when:
    st.subheader("Three daily patterns")
    prof = h.groupby(["cluster_name", "hour"])[
        "vs_normal"].mean().reset_index()
    counts = f["cluster_name"].value_counts()
    prof["pattern"] = prof["cluster_name"] + \
        " (n=" + prof["cluster_name"].map(counts).astype(str) + ")"
    fig = px.line(prof, x="hour", y="vs_normal", color="cluster_name", markers=True,
                  color_discrete_map=CLUSTER_COLORS,
                  labels={"vs_normal": "congestion vs own normal (SD)", "cluster_name": "pattern"})
    fig.update_xaxes(dtick=1)
    show(fig)

    st.subheader("Every camera, every hour")
    st.caption(
        "One row per camera, grouped by pattern. Red = busier than that camera's usual level.")
    peak_by_cam = h.loc[h.groupby("camera_id")["vs_normal"].idxmax(), [
        "camera_id", "hour"]]
    order = (f.assign(_c=f["cluster_name"].map({c: i for i, c in enumerate(CLUSTER_COLORS)}))
             .merge(peak_by_cam.rename(columns={"hour": "peak"}), on="camera_id")
             .sort_values(["_c", "peak"]))
    z = h.pivot(index="camera_id", columns="hour",
                values="vs_normal").loc[order["camera_id"]]
    z.index = [f"{n[:32]} ({c})" for n, c in zip(
        order["name_en"], order["camera_id"])]
    fig = px.imshow(z, color_continuous_scale="RdBu_r", zmin=-2, zmax=2, aspect="auto",
                    labels=dict(x="hour", y="", color="SD"))
    fig.update_layout(height=max(400, 14 * len(z)),
                      yaxis=dict(tickfont=dict(size=9)))
    fig.update_xaxes(dtick=1)
    show(fig)

# ---------- Tab 3: days and rain ----------
with tab_days:
    st.caption("This tab uses all 100 cameras (filters do not apply).")
    st.subheader("Average congestion by date and hour")
    dh = date_hr[date_hr["hour"].isin(HOURS)].copy()
    if rain is not None and "n_images" in rain:
        # Hide date-hours with almost no images (e.g. 27 Aug 06:00 has only 2 images).
        dh = dh.merge(rain[["date", "hour", "n_images"]],
                      on=["date", "hour"], how="left")
        dh.loc[dh["n_images"] < 50, "congestion_index"] = None
    dh["label"] = pd.to_datetime(dh["date"]).dt.strftime("%a %d %b")
    zd = dh.pivot(index="label", columns="hour", values="congestion_index")
    zd = zd.loc[dh.drop_duplicates("label").sort_values("date")["label"]]
    fig = px.imshow(zd, color_continuous_scale="Reds", aspect="auto", text_auto=".0f",
                    labels=dict(x="hour", y="", color="index"))
    fig.update_xaxes(dtick=1)
    show(fig)
    st.caption("Blank cell = fewer than 50 images in that hour (27 Aug 06:00 had only 2), "
               "so no reliable value.")

    left, right = st.columns(2)
    with left:
        st.subheader("Weekday vs weekend")
        dt = daytype[daytype["hour"].isin(HOURS)].copy()
        dt["day type"] = dt["is_weekend"].map({True: "weekend", False: "weekday",
                                               "True": "weekend", "False": "weekday"})
        fig = px.line(dt, x="hour", y="congestion_index", color="day type", markers=True,
                      labels={"congestion_index": "average congestion index"})
        fig.update_xaxes(dtick=1)
        show(fig)
        st.caption(
            "Only two weekend days (29-30 Aug), and 29 Aug was rainy almost all day.")
    with right:
        st.subheader("How often it rained")
        if rain is not None:
            rr = rain.copy()
            rr["label"] = pd.to_datetime(rr["date"]).dt.strftime("%a %d %b")
            zr = rr.pivot(index="label", columns="hour", values="rain_share")
            zr = zr.loc[rr.drop_duplicates(
                "label").sort_values("date")["label"]]
            fig = px.imshow(zr, color_continuous_scale="Blues", zmin=0, zmax=1, aspect="auto",
                            labels=dict(x="hour", y="", color="share raining"))
            fig.update_xaxes(dtick=1)
            show(fig)
            st.caption("Rain was mostly in the afternoon. That is why the raw rainy-vs-dry gap "
                       "(45.0 vs 42.3) disappears when the same camera is compared at the same hour.")
        else:
            st.info("date_rain.csv not found.")

# ---------- Tab 4: districts ----------
with tab_dist:
    st.subheader("Which daily pattern dominates in each district")
    dc = f.groupby(["district", "cluster_name"]
                   ).size().reset_index(name="cameras")
    tot = dc.groupby("district")["cameras"].transform("sum")
    dc["share"] = dc["cameras"] / tot
    dc["total"] = tot
    dist_order = (dc.groupby("district")["cameras"].sum()
                    .sort_values(ascending=False).index.tolist())
    fig = px.bar(dc, y="district", x="cameras", color="cluster_name", orientation="h",
                 color_discrete_map=CLUSTER_COLORS,
                 category_orders={"district": dist_order,
                                  "cluster_name": list(CLUSTER_COLORS)},
                 hover_data={"share": ":.0%", "total": False},
                 labels={"cluster_name": "pattern"})
    fig.update_layout(height=max(
        400, 26 * dc["district"].nunique()), barmode="stack")
    show(fig)
    st.caption("Many districts have only 1-3 cameras, so treat district patterns as examples, "
               "not as district-wide conclusions.")

    st.subheader("Peak hour by district")
    pk = (h.loc[h.groupby("camera_id")["vs_normal"].idxmax(), ["camera_id", "district", "hour"]]
          .groupby("district")["hour"].agg(cameras="size", median_peak="median",
                                           earliest="min", latest="max")
          .sort_values("median_peak").reset_index())
    show_table(pk)

# ---------- Tab 5: data ----------
with tab_data:
    cols = ["camera_id", "name_en", "district", "cluster_name", "road_type", "lanes",
            "signals", "transit", "lat", "lon"]
    show_table(f[[c for c in cols if c in f]])
    st.download_button("Download filtered cameras (CSV)",
                       f.to_csv(index=False).encode("utf-8-sig"),
                       "cameras_filtered.csv", "text/csv")
    st.download_button("Download hourly values for filtered cameras (CSV)",
                       h.to_csv(index=False).encode("utf-8-sig"),
                       "camera_hourly_filtered.csv", "text/csv")
