import json
import sys

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

sys.path.insert(0, "src")
import analysis as an  # noqa: E402

st.set_page_config(page_title="Zippto Night Owl", page_icon="🦉", layout="wide")


@st.cache_data
def load():
    orders, users, stores = an.load()
    with open("data_processed/audit.json") as f:
        audit = json.load(f)
    with open("data_processed/answers.json") as f:
        answers = json.load(f)
    return orders, users, stores, audit, answers


@st.cache_data
def experiment_results():
    o, u, _, _, _ = load()
    return (an.experiment_table(an.per_user(o, u)), an.weekly_lift(o, u),
            an.weekly_lift(o, u, [("Weeks 5-8", [13, 14, 15, 16])]).iloc[0],
            an.srm_p(u), an.city_balance_p(o, u))


orders, users, stores, audit, answers = load()
since = orders[orders.since_launch]
night = since[since.is_night]

# ---------- filters ----------
st.sidebar.title("Filters")
st.sidebar.caption("Night delivery launched on 28 Sep 2026 (week 9).")
cities = sorted(orders.city.unique())
bands = [b for b in an.BANDS if b in set(orders.hour_band)]
sel_city = st.sidebar.multiselect("City", cities, default=cities)
sel_band = st.sidebar.multiselect("Hour band", bands, default=bands)
weeks = st.sidebar.slider("Week", 1, 16, (9, 16))
sel_arm = st.sidebar.multiselect("Experiment group", an.ARMS, default=an.ARMS)
view = orders[orders.city.isin(sel_city) & orders.hour_band.isin(sel_band)
              & orders.week_num.between(*weeks) & orders.experiment_group.isin(sel_arm)]

# ---------- header ----------
st.title("Zippto Night Owl: are late-night orders making or losing money?")
st.markdown(
    f"**Losing money today: ₹{night.cm.mean():.2f} per night order "
    f"(₹{night.cm.sum():,.0f} in 8 weeks).** Recommendation: restore the ₹25 night fee, keep Bengaluru, "
    "trial fewer night stores in Mumbai, Gurugram and Hyderabad, and close those that miss break-even.")

t_over, t_econ, t_exp, t_bonus, t_ask, t_data = st.tabs(
    ["Overview", "Unit economics", "Experiment", "Spillover & forecast", "Ask the data", "Data quality"])

with t_over:
    if view.empty:
        st.warning("No orders match these filters.")
    else:
        s = an.summary(view)
        c = st.columns(6)
        c[0].metric("Orders", f"{s['Orders']:,}")
        c[1].metric("Net GMV", f"₹{s['Net GMV'] / 1e7:.2f} Cr")
        c[2].metric("AOV", f"₹{s['AOV']:.0f}")
        c[3].metric("Margin / order", f"₹{s['Margin / order']:.2f}")
        c[4].metric("Repeat rate", f"{s['Repeat rate %']:.1f}%", help="Customers with 2+ orders in this view")
        c[5].metric("On-time", f"{s['On-time %']:.1f}%")

        wk = view.groupby(["week_num", "is_night"]).agg(orders=("order_id", "size"), margin=("cm", "mean")).reset_index()
        wk["period"] = wk.is_night.map({True: "Night", False: "Day"})
        left, right = st.columns(2)
        left.plotly_chart(px.bar(wk, x="week_num", y="orders", color="period", title="Orders by week"))
        right.plotly_chart(px.line(wk, x="week_num", y="margin", color="period", markers=True,
                                   title="Margin per order by week (₹)"))

        st.subheader("Drill down: city, then store, then hour")
        city = st.selectbox("City to drill into", sorted(view.city.unique()))
        in_city = view[view.city == city]
        table = an.economics(in_city, ["store_id"]).merge(stores[["store_id", "night_enabled"]], on="store_id")
        st.dataframe(table.round(2), hide_index=True)
        store = st.selectbox("Store to drill into", table.store_id)
        by_hour = an.economics(in_city[in_city.store_id == store], ["hour"])
        st.plotly_chart(px.bar(by_hour, x="hour", y="cm", hover_data=["orders"],
                               title=f"{store}: margin per order by hour (₹, includes night store cost)"))

with t_econ:
    st.caption("Since launch, all customers. These tables ignore the sidebar filters.")
    st.markdown("Margin = 22% × (GMV − discount) + delivery fee − rider − packaging (₹7) − night store cost.")
    hb = an.economics(since, ["hour_band"])
    st.subheader("By hour band (₹ per order)")
    st.dataframe(hb.round(2), hide_index=True)
    ch = an.economics(since, ["city", "hour_band"])
    st.subheader("Margin per order by city and hour band (₹)")
    st.dataframe(ch.pivot(index="city", columns="hour_band", values="cm").round(2))

    n = hb[hb.hour_band == "00-04 Night"].iloc[0]
    st.plotly_chart(go.Figure(go.Waterfall(
        x=["Net revenue", "Rider", "Packaging", "Night store", "Margin"],
        measure=["relative"] * 4 + ["total"],
        y=[n.net_revenue, -n.rider_cost, -n.packaging_cost, -n.store_cost, 0],
    )).update_layout(title="One night order (₹)"))

    st.subheader("What if: night fee and number of night stores (8 weeks)")
    a, b, c = st.columns(3)
    fee = a.radio("Night delivery fee", ["₹25", "Free"], horizontal=True)
    k = b.slider("Night stores per city", 1, 4, 4)
    keep = c.slider("Night demand retained (%)", 40, 100, 100, 5)
    st.dataframe(an.scenario(orders, users, k, "control" if fee == "₹25" else "free_delivery",
                             keep / 100).round(2), hide_index=True)
    st.caption("Order behaviour comes from the experiment group that saw that fee. Demand retained with fewer "
               "stores is an assumption, not something this data measures. The last column is the retention needed "
               "to break even; above 100% means it cannot break even at that store count.")

with t_exp:
    table, weekly, late, srm, city_p = experiment_results()
    st.subheader("Free delivery vs control, per assigned user, weeks 9-16")
    a, b, c = st.columns(3)
    a.metric("Users: free / control", f"{(users.experiment_group == 'free_delivery').sum():,} / "
                                      f"{(users.experiment_group == 'control').sum():,}")
    b.metric("Sample ratio test p", f"{srm:.3f}")
    c.metric("City balance test p", f"{city_p:.3f}")
    st.dataframe(table.style.format(precision=4, subset=["free_delivery", "control", "difference",
                                                         "ci_low", "ci_high"])
                 .format("{:.2g}", subset=["p_value"]), hide_index=True)
    st.caption("95% intervals, Welch t-test. Store cost is left out of margin per user because it is fixed per "
               "store-night and does not depend on the group. AOV only covers users who ordered at night, "
               "so it is not a clean randomised comparison.")
    fig = px.line(weekly, x="period", y="lift_pct", markers=True, title="Novelty check: weekly lift in night orders (%)",
                  error_y=weekly.ci_high_pct - weekly.lift_pct, error_y_minus=weekly.lift_pct - weekly.ci_low_pct)
    fig.add_hline(y=0, line_dash="dash")
    st.plotly_chart(fig)
    st.info(f"The lift fell sharply. Week 8 shows none, but its interval is wide. Weeks 5-8 together: "
            f"{late.lift_pct:+.1f}% (95% interval {late.ci_low_pct:+.1f}% to {late.ci_high_pct:+.1f}%).")

with t_bonus:
    did = an.spillover_did(orders, users)
    st.subheader("Do night users order more during the day?")
    st.metric("Change in day orders per user: night adopters minus others", f"{did['did']:+.3f}",
              f"95% interval {did['ci_low']:+.3f} to {did['ci_high']:+.3f}", delta_color="off")
    st.caption("No clear effect. Adopters chose themselves, so this comparison is weaker than the randomised "
               "'Day orders per user' row on the Experiment tab, which also shows no clear effect.")
    hist, fc, slope = an.forecast(orders, users)
    fig = go.Figure([
        go.Scatter(x=hist.week_num, y=hist.orders, name="Actual, control group scaled up"),
        go.Scatter(x=fc.week, y=fc.forecast, name="Forecast",
                   error_y=dict(type="data", array=fc.high - fc.forecast, arrayminus=fc.forecast - fc.low))])
    st.subheader("Night orders per week, next 4 weeks, with the ₹25 fee")
    st.plotly_chart(fig.update_yaxes(rangemode="tozero"))
    st.caption(f"Straight-line trend ({slope:+.1f} orders a week) on 8 points, with 95% prediction intervals. "
               "It ignores holidays and season.")

with t_ask:
    st.caption("A keyword lookup over the 12 computed answers. It is not an AI model.")
    topics = {
        "Q1": ["delivered orders"], "Q2": ["gmv"], "Q3": ["share"], "Q4": ["order value", "aov"],
        "Q5": ["on-time", "on time"], "Q6": ["margin"], "Q7": ["city", "cities"], "Q8": ["repeat"],
        "Q9": ["refund"], "Q10": ["duplicate"], "Q11": ["utc", "timestamp"],
        "Q12": ["experiment", "lift", "free delivery"],
    }
    q = st.text_input("Ask about margin, cities, refunds, repeat rate, experiment...").lower()
    if q:
        hits = [k for k, words in topics.items() if any(w in q for w in words)]
        if not hits:
            st.info("No match. Try: margin, city, gmv, aov, on-time, repeat, refund, duplicate, utc, experiment.")
        for k in hits:
            st.write(f"**{k}**")
            st.dataframe(pd.DataFrame(answers[k]["rows"]), hide_index=True)
            with st.expander("SQL"):
                st.code(answers[k]["sql"], language="sql")

with t_data:
    st.subheader("Cleaning audit")
    st.dataframe(pd.DataFrame({"check": audit.keys(), "rows": audit.values()}), hide_index=True)
