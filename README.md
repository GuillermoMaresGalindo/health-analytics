# health-analytics

A reproducible analysis of 7.8 million hospital discharges in Mexico, from 2023 to 2025:

1. **Length of stay:** why are people hospitalized, how long do they stay, and how does it vary by age, sex and state?
2. **Long-stay model:** can a stay of more than 7 days be anticipated at admission?

The result is one JSON file with KPIs, charts, highlights, limitations and model results, ready for a website to display.

## Results: length of stay

- Stays over 7 days are 13.3% of stays in 2025 but use 53.8% of bed-days.
- Pregnancy and childbirth is 33.4% of stays but 14.1% of bed-days. Mental health is 1.4% of stays and 4.4% of bed-days.
- Stays over 7 days went from 12.2% in 2023 to 13.3% in 2025. With the 2023 mix of diagnoses, 2025 would be 12.6%, so more than half of the rise comes from a change in who is hospitalized, mainly fewer births.
- Pregnancy and childbirth is the top reason for hospitalization, with 27.5% of discharges in 2025.
- Mental health has the highest share of long stays: 57.7% in 2025.
- After adjusting for diagnosis, age and sex, adult long stays range from 10.3% to 29.0% across states. This is not a quality ranking.

Length of stay excludes the short-stay service, where it is always 0 days.

## Results: long-stay model

Tested on 1,021,812 discharges from 2025, a year not used for training or model selection:

| | Diagnosis rate only | Gradient boosted trees |
|---|---|---|
| ROC AUC | 0.750 | 0.773 |
| Average precision | 0.432 | 0.474 |
| Long stays among the 10% rated highest risk | 51.2% | 55.0% |
| Share of all long stays found in that 10% | 26.5% | 28.4% |

- The gain over using the diagnosis alone is modest. Diagnosis carries most of the signal.
- Predictions are well calibrated: across ten risk groups, predicted and observed rates differ by at most 1.6 points.

## Run it

Requires Python 3.12.

```bash
python -m venv .venv
source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt

python main.py all --sample    # synthetic data, no network
python -m pytest
```

Sample results go to `output/sample/`. To use real data:

```bash
python main.py all             # downloads about 320 MB the first time, then writes output/health.json
```

`data`, `stays` and `model` run a single step and only print its results. Downloads are saved in `data/raw/` and not repeated. The source files may be corrected over time, so a new download may give slightly different numbers.

Years and thresholds are in `config.yaml`.

## How it works

```
DGIS open data ──> data/raw/ ──> DuckDB (sql/) ──┬──> length of stay ──┬──> output/health.json
                                                 └──> scikit-learn  ───┘
```

**Cleaning.** Stays over 365 days are removed, fewer than 300 per year. Diagnoses are grouped by ICD-10 chapter.

**Same mix of diagnoses.** Each year's long-stay rates by diagnosis chapter are weighted by the 2023 number of discharges.

**State adjustment.** Indirect standardization: each state's long stays are compared with the number expected from national rates for the same year, diagnosis chapter, age group and sex.

**Model.** It covers adults in regular hospitalization, without pregnancy, childbirth or administrative admissions. It uses only fields that describe the admission: diagnosis, age, sex, state, origin, visit type, insurance, month and weekday. Three candidates are trained on 2023, the one with the best average precision on 2024 is chosen, and 2025 is kept for the final test.

## Privacy

- The source data is public and has no patient identifier.
- Only aggregates are published, with no individual discharges, exact dates or hospital codes.
- Groups with fewer than 20 discharges are left out.
- Tests check these rules on the published JSON file.

## Limitations

- Only hospitals run by the Ministry of Health are covered, not social security or private hospitals.
- The admission diagnosis matches the final one in about 95% of cases, so it may have been recorded later. The model could look better here than it would in practice.
- Without a patient identifier, readmissions cannot be measured, and the same person may appear in more than one year.
- Deaths and transfers shorten a stay, so a short stay is not always a good outcome.
- State values are not adjusted for severity or type of hospital.
- This is a portfolio project, not a tool for clinical use.

## Data source

[Hospital discharges open data](http://www.dgis.salud.gob.mx), Dirección General de Información en Salud (DGIS), Secretaría de Salud, Mexico. This project is not affiliated with the DGIS.
