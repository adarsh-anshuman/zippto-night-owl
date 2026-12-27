"""All analysis in one place, so the dashboard and the report show the same numbers."""
import numpy as np
import pandas as pd
from scipy import stats

STORE_WEEK_COST = 2300 * 7
BANDS = ["00-04 Night", "04-06 Early", "06-12 Morning", "12-18 Afternoon", "18-22 Evening", "22-24 Late Evening"]
ARMS = ["free_delivery", "control"]


def load(folder="data_processed"):
    orders = pd.read_csv(f"{folder}/orders.csv.gz", parse_dates=["ts_ist"])
    orders["cm"] = orders.net_revenue - orders.rider_cost - orders.packaging_cost - orders.store_cost
    users = pd.read_csv(f"{folder}/users.csv.gz")
    stores = pd.read_csv(f"{folder}/stores.csv")
    return orders, users, stores


def summary(df):
    n = df.groupby("customer_id").size()
    return {
        "Orders": len(df),
        "Net GMV": df.net_gmv.sum(),
        "AOV": df.gmv.mean(),
        "Margin / order": df.cm.mean(),
        "Repeat rate %": 100 * (n >= 2).mean(),
        "On-time %": 100 * df.on_time.mean(),
    }


def economics(df, by):
    """Margin build-up per order, grouped by any columns."""
    g = df.groupby(by, observed=True)
    out = g[["gmv", "discount", "delivery_fee", "net_revenue", "rider_cost",
             "packaging_cost", "store_cost", "cm"]].mean()
    out.insert(0, "orders", g.size())
    out["total_cm"] = g.cm.sum()
    return out.reset_index()


def _diff(a, b):
    """Free delivery minus control: means, 95% interval and Welch p-value."""
    a, b = a.dropna(), b.dropna()
    d = a.mean() - b.mean()
    se = np.sqrt(a.var() / len(a) + b.var() / len(b))
    return {"free_delivery": a.mean(), "control": b.mean(), "difference": d,
            "ci_low": d - 1.96 * se, "ci_high": d + 1.96 * se,
            "p_value": stats.ttest_ind(a, b, equal_var=False).pvalue}


def per_user(orders, users):
    """One row per assigned user, including users with no orders (intent to treat)."""
    u = users[["customer_id", "experiment_group"]].set_index("customer_id")
    post = orders[orders.since_launch]
    night = post[post.is_night].assign(cm_before_store=lambda d: d.cm + d.store_cost)
    g = night.groupby("customer_id")
    u["night_orders"] = g.size()
    u["night_margin"] = g.cm_before_store.sum()
    u["night_aov"] = g.gmv.mean()  # stays empty for users with no night order
    u["day_orders"] = post[~post.is_night].groupby("customer_id").size()
    u["pre_orders"] = orders[~orders.since_launch].groupby("customer_id").size()
    cols = ["night_orders", "night_margin", "day_orders", "pre_orders"]
    u[cols] = u[cols].fillna(0)
    u["converted"] = (u.night_orders > 0).astype(float)
    return u


def experiment_table(u):
    metrics = {
        "Conversion (any night order)": "converted",
        "Night orders per user": "night_orders",
        "Night AOV per ordering user (Rs)": "night_aov",
        "Night margin per user before store cost (Rs)": "night_margin",
        "Day orders per user": "day_orders",
        "Balance check: orders per user before launch": "pre_orders",
    }
    f, c = u[u.experiment_group == ARMS[0]], u[u.experiment_group == ARMS[1]]
    return pd.DataFrame([{"metric": k, **_diff(f[v], c[v])} for k, v in metrics.items()])


def srm_p(users):
    return stats.chisquare(users.experiment_group.value_counts()).pvalue


def city_balance_p(orders, users):
    """Are cities split evenly across arms? Uses each user's most frequent city."""
    city = orders.groupby("customer_id").city.agg(lambda s: s.mode().iat[0])
    table = pd.crosstab(users.customer_id.map(city), users.experiment_group)
    return stats.chi2_contingency(table).pvalue


def weekly_lift(orders, users, weeks=None):
    """Lift in night orders per assigned user, week by week, with a 95% interval."""
    night = orders[orders.since_launch & orders.is_night]
    rows = []
    for label, ws in weeks or [(f"Week {w - 8}", [w]) for w in range(9, 17)]:
        x = users.customer_id.map(night[night.week_num.isin(ws)].groupby("customer_id").size()).fillna(0)
        d = _diff(x[users.experiment_group == ARMS[0]], x[users.experiment_group == ARMS[1]])
        base = d["control"]
        rows.append({"period": label, "lift_pct": 100 * d["difference"] / base,
                     "ci_low_pct": 100 * d["ci_low"] / base, "ci_high_pct": 100 * d["ci_high"] / base,
                     "p_value": d["p_value"]})
    return pd.DataFrame(rows)


def spillover_did(orders, users):
    """Day orders per user per 8 weeks: night adopters' change minus everyone else's change."""
    day = orders[~orders.is_night]
    pre = users.customer_id.map(day[~day.since_launch].groupby("customer_id").size()).fillna(0)
    post = users.customer_id.map(day[day.since_launch].groupby("customer_id").size()).fillna(0)
    adopter = users.customer_id.isin(orders[orders.is_night].customer_id)
    change = post - pre
    d = _diff(change[adopter], change[~adopter])
    return {"adopters_change": d["free_delivery"], "others_change": d["control"],
            "did": d["difference"], "ci_low": d["ci_low"], "ci_high": d["ci_high"], "p_value": d["p_value"]}


def forecast(orders, users):
    """Night orders per week for weeks 17-20 if everyone pays the fee (control arm, scaled up)."""
    night = orders[orders.since_launch & orders.is_night & (orders.experiment_group == "control")]
    scale = len(users) / (users.experiment_group == "control").sum()
    y = night.groupby("week_num").size() * scale
    x = y.index.to_numpy(float)
    fit = stats.linregress(x, y)
    resid = y - (fit.intercept + fit.slope * x)
    s = np.sqrt((resid ** 2).sum() / (len(x) - 2))
    new = np.arange(17, 21, dtype=float)
    half = stats.t.ppf(0.975, len(x) - 2) * s * np.sqrt(
        1 + 1 / len(x) + (new - x.mean()) ** 2 / ((x - x.mean()) ** 2).sum())
    pred = fit.intercept + fit.slope * new
    fc = pd.DataFrame({"week": new.astype(int), "forecast": pred, "low": pred - half, "high": pred + half})
    return y.rename("orders").reset_index(), fc, fit.slope


def scenario(orders, users, stores_per_city, fee_arm="control", retention=1.0):
    """8-week night economics by city.

    fee_arm: 'control' is behaviour at the Rs 25 fee, 'free_delivery' at no fee.
    retention: share of night demand kept when fewer stores are open (an assumption).
    """
    night = orders[orders.since_launch & orders.is_night & (orders.experiment_group == fee_arm)]
    scale = len(users) / (users.experiment_group == fee_arm).sum()
    g = night.assign(v=night.cm + night.store_cost).groupby("city").v
    n = g.size() * scale * retention
    cost = stores_per_city * 8 * STORE_WEEK_COST
    total = n * g.mean() - cost
    return pd.DataFrame({
        "orders_8_weeks": n.round(), "margin_before_store": g.mean(), "store_cost_per_order": cost / n,
        "margin_per_order": total / n, "total_margin_8_weeks": total,
        "retention_to_break_even_pct": 100 * cost / (g.size() * scale * g.mean()),
    }).reset_index()
