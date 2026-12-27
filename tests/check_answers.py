"""Second opinion: recompute the key answers in plain pandas, without the SQL, and compare."""
import json

import numpy as np
import pandas as pd

o = pd.read_csv("data/raw/orders.csv")
utc = o.created_at.str.endswith("Z")
ts = pd.to_datetime(o.created_at.str.replace("Z", "").str.replace("T", " "))
o["ts"] = ts + pd.to_timedelta(np.where(utc, 330, 0), unit="m")
names = {"bengaluru": "Bengaluru", "bangalore": "Bengaluru", "blr": "Bengaluru", "mumbai": "Mumbai",
         "bombay": "Mumbai", "gurugram": "Gurugram", "gurgaon": "Gurugram", "hyderabad": "Hyderabad",
         "hyd": "Hyderabad"}
o["city"] = o.city.str.strip().str.lower().map(names)

clean = o.drop_duplicates(["order_id", "status"])
removed = len(o) - len(clean)
clean = clean[~clean.is_test]
d = clean[clean.status == "DELIVERED"].copy()
r = clean[clean.status == "REFUNDED"]
refund = r.gmv.abs().groupby(r.order_id.str.replace("-R$", "", regex=True)).sum()
d["refund"] = d.order_id.map(refund).fillna(0)

s = d[d.ts >= "2026-09-28"].copy()
s["night"] = s.ts.dt.hour < 4
rider = pd.read_csv("data/raw/cost_rider_by_hour.csv").set_index("hour").rider_cost_per_order
s["cm"] = 0.22 * (s.gmv - s.discount) + s.delivery_fee - s.ts.dt.hour.map(rider) - 7
cm = s.groupby("night").cm.sum()
n = s.groupby("night").size()

answers = json.load(open("data_processed/answers.json"))
first = lambda q: list(answers[q]["rows"][0].values())[0]
per_night = s[s.night].groupby("customer_id").size()

checks = {
    "Q1": (len(d), first("Q1")),
    "Q3": (round(100 * s.night.mean(), 2), first("Q3")),
    "Q6 night": (round((cm[True] - 16 * 56 * 2300) / n[True], 2), answers["Q6"]["rows"][0]["cm_per_order"]),
    "Q6 day": (round(cm[False] / n[False], 2), answers["Q6"]["rows"][1]["cm_per_order"]),
    "Q8": (round(100 * (per_night >= 2).mean(), 2), first("Q8")),
    "Q10": (removed, first("Q10")),
    "Q11": (int(utc.sum()), first("Q11")),
}
for name, (pandas_value, sql_value) in checks.items():
    ok = abs(pandas_value - sql_value) < 0.011
    print(f"{name}: pandas={pandas_value} sql={sql_value} {'OK' if ok else 'MISMATCH'}")
    assert ok
