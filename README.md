# Zippto Night Owl: are late-night orders making or losing money?

India AI Open, Round 2, Data Analyst (Gen AI).

**Answer:** night orders lose Rs 21.52 each (Rs 6.32 lakh in 8 weeks). Restore the Rs 25 night fee, keep
Bengaluru, and trial fewer night stores in the other three cities.

- Report and CFO memo: [report/zippto_night_owl_report.pdf](report/zippto_night_owl_report.pdf)
- Live dashboard: (https://zippto-night-owl-adarsh.streamlit.app)

## Layout
| Path | What it does |
|---|---|
| `sql/01_clean_and_questions.sql` | Cleaning and the 12 questions (DuckDB) |
| `src/pipeline.py` | Runs the SQL and writes `data_processed/` |
| `src/analysis.py` | Margin, experiment, forecast and scenario calculations |
| `app.py` | Streamlit dashboard |
| `src/report.py` | Builds the PDF |
| `tests/check_answers.py` | Recomputes key answers in pandas and compares |

## Run (Python 3.13)
Unzip the competition dataset into `data/raw/`, then:

    pip install -r requirements.txt
    python src/pipeline.py
    python tests/check_answers.py
    streamlit run app.py
    python src/report.py   # uses the fonts in fonts/
