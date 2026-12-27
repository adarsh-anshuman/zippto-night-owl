"""Build report/zippto_night_owl_report.pdf from the data. Run src/pipeline.py first."""
import json
import sys
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (PageBreak, Paragraph, Preformatted, SimpleDocTemplate, Spacer, Table, TableStyle)

sys.path.insert(0, "src")
import analysis as an  # noqa: E402

F = "fonts/"
for name, file in [("Body", "DejaVuSans.ttf"), ("Bold", "DejaVuSans-Bold.ttf"), ("Mono", "DejaVuSansMono.ttf")]:
    pdfmetrics.registerFont(TTFont(name, F + file))
pdfmetrics.registerFontFamily("Body", normal="Body", bold="Bold", italic="Body", boldItalic="Bold")

ss = getSampleStyleSheet()
for st_ in ss.byName.values():
    st_.fontName = "Body"
for k in ("Title", "Heading1", "Heading2"):
    ss[k].fontName = "Bold"
ss["BodyText"].fontSize, ss["BodyText"].leading = 10, 13.5
cell = ss["BodyText"].clone("cell", fontSize=8, leading=10)
code = ss["Code"].clone("sql", fontName="Mono", fontSize=6.3, leading=7.6, leftIndent=0)

P = lambda t, s="BodyText": Paragraph(t, ss[s])
bullets = lambda items: [Paragraph(i, ss["BodyText"], bulletText="•") for i in items]


def table(rows, widths=None):
    t = Table([[Paragraph(str(c), cell) if isinstance(c, str) else c for c in r] for r in rows],
              colWidths=widths, repeatRows=1, hAlign="LEFT")
    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, colors.grey), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                           ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E8E8F4"))]))
    return t


orders, users, stores = an.load()
audit = json.load(open("data_processed/audit.json"))
ans = json.load(open("data_processed/answers.json"))
since = orders[orders.since_launch]
night = since[since.is_night]
exp = an.experiment_table(an.per_user(orders, users))
weekly = an.weekly_lift(orders, users)
late = an.weekly_lift(orders, users, [("5-8", [13, 14, 15, 16])]).iloc[0]
did = an.spillover_did(orders, users)
_, fc, slope = an.forecast(orders, users)
paid = {k: an.scenario(orders, users, k).set_index("city") for k in (4, 3, 2)}
PLAN = {"Bengaluru": 4, "Mumbai": 3, "Gurugram": 2, "Hyderabad": 2}


def plan_value(retention):
    return sum(an.scenario(orders, users, k, retention=1 if c == "Bengaluru" else retention)
               .set_index("city").total_margin_8_weeks[c] for c, k in PLAN.items())


nm, dm = night.cm.mean(), since[~since.is_night].cm.mean()
before = night.cm.mean() + night.store_cost.mean()
u = exp.set_index("metric")
margin = u.loc["Night margin per user before store cost (Rs)"]

story = []
# ---------- CFO memo (one page) ----------
story += [
    P("CFO memo: Zippto Night Owl", "Title"),
    P(f"<b>Decision.</b> Keep night delivery only on conditions. Restore the ₹25 night fee now. Keep 4 night stores "
      f"in Bengaluru. Run a 4-week trial with 3 stores in Mumbai and 2 each in Gurugram and Hyderabad, and close "
      f"nights in any city that misses break-even."),
    P(f"<b>Where we are.</b> Nights lose ₹{-nm:.2f} per order, ₹{-night.cm.sum() / 1e5:.2f} lakh over 8 weeks. "
      f"Day orders earn ₹{dm:.2f}."),
    P("Three pieces of evidence", "Heading2"),
    *bullets([
        f"<b>The loss is mainly fixed cost.</b> Before store cost a night order earns ₹{before:.2f}. Night stores "
        f"cost ₹{night.store_cost.mean():.2f} per order, so volume per store decides the result.",
        f"<b>Free delivery costs more than it brings.</b> It raised night orders per user by "
        f"{100 * (u.loc['Night orders per user'].free_delivery / u.loc['Night orders per user'].control - 1):.1f}% "
        f"but cut night margin per user by ₹{-margin.difference:.2f} "
        f"(95% interval ₹{-margin.ci_high:.2f} to ₹{-margin.ci_low:.2f}). The lift fell from "
        f"{weekly.lift_pct.iloc[0]:.0f}% in week 1 to about zero in week 8.",
        f"<b>No sign of a wider habit.</b> {ans['Q8']['rows'][0]['night_repeat_pct']}% of night customers ordered "
        f"at night again, but daytime ordering did not clearly change (experiment p = "
        f"{u.loc['Day orders per user'].p_value:.2f}).",
    ]),
    P("Plan and expected 8-week margin", "Heading2"),
    table([["City", "Night stores", "Margin per order at ₹25", "Demand that must be retained to break even"]] +
          [[c, str(k), f"₹{paid[k].margin_per_order[c]:+.2f}",
            f"{paid[k].retention_to_break_even_pct[c]:.0f}%"] for c, k in PLAN.items()], [90, 70, 130, 190]),
    P(f"If stores that remain keep all demand, the plan makes about ₹{plan_value(1) / 1e5:+.2f} lakh in 8 weeks. "
      f"If the three trial cities keep 90%, ₹{plan_value(.9) / 1e5:+.2f} lakh; 80%, ₹{plan_value(.8) / 1e5:+.2f} lakh. "
      f"Closing nights everywhere gives ₹0 from nights and avoids today's loss."),
    P("Risks", "Heading2"),
    *bullets([
        "Demand retention with fewer stores is assumed, not measured. Longer distances could also hurt on-time %.",
        "The ₹25 figures come from the control group. Users who had free delivery may react badly to losing it.",
        f"8 weeks of data. Week 8 alone cannot show the lift is gone: weeks 5-8 together were "
        f"{late.lift_pct:+.1f}% (p = {late.p_value:.3f}).",
        "Night refund rate is higher than day, and some night orders may have moved from the day.",
    ]),
    PageBreak(),
]

# ---------- data quality ----------
a = audit
story += [P("1. Data quality", "Heading1"), table([
    ["Issue", "Rows affected", "Fix", "Rows before → after"],
    ["City spellings (13 variants for 4 cities)", f"{a['non_canonical_city_rows']:,} non-standard",
     "Trim, lower-case, map to 4 names", f"{a['raw_rows']:,} → {a['raw_rows']:,}"],
    ["UTC and IST mixed", f"{a['utc_rows']:,} UTC",
     f"Add 5h30 to 'Z' timestamps. This changes the night/day flag on {a['utc_night_flag_changed']:,} raw rows",
     f"{a['raw_rows']:,} → {a['raw_rows']:,}"],
    ["Duplicate rows", f"{a['duplicates_removed']:,}", "Keep one row per order_id and status",
     f"{a['raw_rows']:,} → {a['rows_after_dedup']:,}"],
    ["Test orders", f"{a['test_rows_raw']:,} raw, {a['test_rows_removed']:,} after de-duplication", "Drop is_test",
     f"{a['rows_after_dedup']:,} → {a['rows_after_test']:,}"],
    ["Refunds as negative rows", f"{a['refund_rows']:,}",
     f"Join to the original order by id without '-R'; {a['unmatched_refunds']} unmatched",
     "Not counted as orders"],
    ["Cancelled orders", f"{a['cancelled_rows']:,}", "Excluded (delivered only)",
     f"Final delivered orders: {a['delivered_orders']:,}"],
], [115, 95, 180, 100])]

# ---------- unit economics ----------
hb = an.economics(since, ["hour_band"])
cc = an.economics(since, ["city", "is_night"])
story += [
    P("2. Unit economics (since launch)", "Heading1"),
    P("Margin = 22% × (GMV − discount) + delivery fee − rider − ₹7 packaging − night store cost. Store cost is "
      "₹2,300 per night store per night for all 56 nights, including nights with no orders, spread over that "
      f"store's night orders that week. <b>Night orders are not margin-positive: ₹{nm:.2f} each.</b>"),
    table([["Hour band", "Orders", "GMV", "Discount", "Fee", "Net revenue", "Rider", "Pack", "Store", "Margin"]] +
          [[r.hour_band, f"{r.orders:,}"] + [f"{v:.2f}" for v in (
              r.gmv, r.discount, r.delivery_fee, r.net_revenue, r.rider_cost, r.packaging_cost, r.store_cost, r.cm)]
           for r in hb.itertuples()], [88, 40, 42, 52, 34, 50, 38, 36, 40, 45]),
    Spacer(1, 8),
    table([["City", "Period", "Orders", "Margin per order (₹)", "Total margin (₹)"]] +
          [[r.city, "Night" if r.is_night else "Day", f"{r.orders:,}", f"{r.cm:.2f}", f"{r.total_cm:,.0f}"]
           for r in cc.itertuples()], [90, 50, 60, 110, 110]),
    P("Net revenue follows the cost sheet formula, on GMV before refunds. Deducting refunded GMV as well would "
      "lower night margin to about ₹-24.36 and day margin to ₹94.88 per order."),
    P("There are no orders between 04:00 and 06:00."),
]

# ---------- 12 questions ----------
def show(q):
    rows = ans[q]["rows"]
    return "<br/>".join(", ".join(f"{k}: {v:,}" if isinstance(v, (int, float)) else f"{k}: {v}"
                                  for k, v in r.items()) for r in rows)


titles = ["Delivered orders, all 16 weeks", "Net GMV by city since launch (₹)", "Night share of orders (%)",
          "AOV (₹)", "On-time (%)", "Contribution margin per order (₹)", "Night margin per order by city (₹)",
          "Night repeat rate (%)", "Refund rate (% of GMV)", "Duplicate rows removed", "Raw UTC rows",
          "Night orders per assigned user and lift"]
story += [PageBreak(), P("3. The 12 questions", "Heading1"),
          P("Queries run on the cleaned tables built at the top of sql/01_clean_and_questions.sql.")]
rows = [["Question and answer", "Query"]]
for i, t in enumerate(titles, 1):
    q = f"Q{i}"
    rows.append([Paragraph(f"<b>{q}. {escape(t)}</b><br/>{show(q)}", cell),
                 Preformatted(ans[q]["sql"], code, maxLineLength=75, newLineChars="")])
story.append(table(rows, [180, 310]))

# ---------- experiment ----------
story += [
    PageBreak(), P("4. Experiment: free delivery vs control", "Heading1"),
    P(f"Randomisation: {(users.experiment_group == 'free_delivery').sum():,} vs "
      f"{(users.experiment_group == 'control').sum():,} users (sample ratio p = {an.srm_p(users):.2f}); city mix "
      f"p = {an.city_balance_p(orders, users):.2f}; pre-launch orders per user "
      f"p = {u.loc['Balance check: orders per user before launch'].p_value:.2f}. No sign of a problem."),
    table([["Measure", "Free", "Control", "Difference", "95% interval", "p"]] +
          [[r.metric, f"{r.free_delivery:.4g}", f"{r.control:.4g}", f"{r.difference:+.4g}",
            f"{r.ci_low:+.4g} to {r.ci_high:+.4g}", f"{r.p_value:.2g}"] for r in exp.itertuples()],
          [160, 50, 50, 60, 120, 50]),
    P("Users with no orders are included (intent to treat), except for AOV. Welch t-test."),
    P("Novelty effect", "Heading2"),
    table([["Week since launch", "Lift in night orders", "95% interval"]] +
          [[r.period, f"{r.lift_pct:+.1f}%", f"{r.ci_low_pct:+.1f}% to {r.ci_high_pct:+.1f}%"]
           for r in weekly.itertuples()], [110, 110, 150]),
    P(f"The lift faded sharply. Weeks 5-8 together are still {late.lift_pct:+.1f}% "
      f"({late.ci_low_pct:+.1f}% to {late.ci_high_pct:+.1f}%), so it may not have gone completely."),
    P("5. Bonus", "Heading1"),
    P(f"<b>Daytime spillover.</b> Night adopters' day orders changed by {did['did']:+.3f} per user relative to "
      f"others (95% interval {did['ci_low']:+.3f} to {did['ci_high']:+.3f}). No clear effect; adopters are "
      "self-selected, so the randomised day-order row above is the better test."),
    P(f"<b>Night demand forecast at ₹25, weeks 17-20.</b> " +
      "; ".join(f"week {r.week}: {r.forecast:,.0f} ({r.low:,.0f} to {r.high:,.0f})" for r in fc.itertuples()) +
      f". Linear trend of {slope:+.1f} a week on control-group data; ignores holidays."),
    P("<b>Ask the data.</b> In the dashboard: a keyword lookup over the 12 answers, not an AI model."),
    P("6. AI judgment", "Heading1"),
    P("<b>Where AI helped.</b> AI tools (Claude and Gemini) helped draft the cleaning SQL, the analysis code, "
      "the Streamlit dashboard, and this report."),
    P("<b>How it was checked.</b> tests/check_answers.py recomputes key answers in pandas, separately from the SQL. "
      "The pipeline stops if a city spelling is unmapped, duplicate rows disagree, or store cost is left "
      "unallocated."),
    P("<b>Where it was wrong.</b> An earlier AI-assisted draft claimed the free-delivery novelty effect had fully "
      f"decayed based on week 8 alone. That week's confidence interval is wide, and weeks 5-8 pooled still show "
      f"{late.lift_pct:+.1f}% (p = {late.p_value:.3f}). The claim was weakened; the decision did not change."),
]

SimpleDocTemplate("report/zippto_night_owl_report.pdf", pagesize=A4, leftMargin=52, rightMargin=52,
                  topMargin=44, bottomMargin=44, title="Zippto Night Owl report").build(story)
print("written")
