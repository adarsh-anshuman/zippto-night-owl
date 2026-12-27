"""Run the SQL, save the 12 answers, and write the small files the dashboard reads."""
import json
import re
from pathlib import Path

import duckdb

SQL_FILE = Path("sql/01_clean_and_questions.sql")
OUT = Path("data_processed")


def run():
    OUT.mkdir(exist_ok=True)
    con = duckdb.connect()
    setup, *parts = re.split(r"^-- (Q\d+)\n", SQL_FILE.read_text(), flags=re.M)
    con.execute(setup)

    answers = {}
    for name, query in zip(parts[::2], parts[1::2]):
        df = con.execute(query).df()
        answers[name] = {"sql": query.strip(), "rows": df.to_dict(orient="records")}

    one = lambda q: con.execute(q).fetchone()[0]

    # Guards: fail loudly if an assumption behind the cleaning breaks.
    assert one("SELECT count(*) FROM normalised WHERE city IS NULL") == 0, "unmapped city spelling"
    assert one("""SELECT count(*) FROM (SELECT order_id, status FROM normalised GROUP BY ALL
                  HAVING count(DISTINCT ts_ist) > 1 OR count(DISTINCT gmv) > 1)""") == 0, "duplicates disagree"
    spread = one("SELECT sum(store_cost) FROM orders_costed")
    total = one("SELECT sum(cost) FROM store_week_cost")
    assert abs(spread - total) < 1, "some store cost was not allocated"

    audit = {
        "raw_rows": one("SELECT count(*) FROM raw"),
        "city_spellings": one("SELECT count(DISTINCT city) FROM raw"),
        "non_canonical_city_rows": one("""SELECT count(*) FROM raw
            WHERE city NOT IN ('Bengaluru','Mumbai','Gurugram','Hyderabad')"""),
        "utc_rows": one("SELECT count(*) FROM raw WHERE created_at LIKE '%Z'"),
        "utc_night_flag_changed": one("""SELECT count(*) FROM normalised n JOIN raw r USING (rowid)
            WHERE r.created_at LIKE '%Z'
              AND (hour(n.ts_ist) < 4) <> (CAST(substr(r.created_at, 12, 2) AS INT) < 4)"""),
        "duplicates_removed": one("SELECT (SELECT count(*) FROM normalised) - (SELECT count(*) FROM deduped)"),
        "rows_after_dedup": one("SELECT count(*) FROM deduped"),
        "test_rows_raw": one("SELECT count(*) FROM raw WHERE is_test"),
        "test_rows_removed": one("SELECT count(*) FROM deduped WHERE is_test"),
        "rows_after_test": one("SELECT count(*) FROM no_test"),
        "refund_rows": one("SELECT count(*) FROM no_test WHERE status = 'REFUNDED'"),
        "unmatched_refunds": one("SELECT count(*) FROM refunds WHERE order_id NOT IN (SELECT order_id FROM orders)"),
        "cancelled_rows": one("SELECT count(*) FROM no_test WHERE status = 'CANCELLED'"),
        "delivered_orders": one("SELECT count(*) FROM orders"),
        "delivered_missing_minutes": one("""SELECT count(*) FROM no_test
            WHERE status = 'DELIVERED' AND delivered_minutes IS NULL"""),
    }

    con.execute(f"COPY (SELECT * FROM orders_costed ORDER BY ts_ist, order_id) "
                f"TO '{OUT}/orders.csv.gz' (HEADER, COMPRESSION gzip)")
    con.execute(f"COPY experiment TO '{OUT}/users.csv.gz' (HEADER, COMPRESSION gzip)")
    con.execute(f"COPY stores TO '{OUT}/stores.csv' (HEADER)")
    (OUT / "audit.json").write_text(json.dumps(audit, indent=2))
    (OUT / "answers.json").write_text(json.dumps(answers, indent=2, default=float))
    return audit, answers


if __name__ == "__main__":
    audit, answers = run()
    print(json.dumps(audit, indent=2))
    for name, a in answers.items():
        print(name, a["rows"])
