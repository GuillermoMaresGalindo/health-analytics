# health-analytics

A reproducible analysis of 7.8 million hospital discharges in Mexico, from 2023 to 2025:

1. **Beds:** who fills public hospital beds?
2. **Fractures:** how much does the stay for an operated fracture change between states?
3. **Long-stay model:** can a stay of more than 7 days be anticipated at admission?

The result is one JSON file with KPIs, charts, highlights, limitations and model results, ready for a website to display.

## About the data

| | |
|---|---|
| Source | Hospital discharges open data, [Dirección General de Información en Salud (DGIS)](http://www.dgis.salud.gob.mx), Secretaría de Salud, Mexico |
| Downloaded | December 21, 2026 |
| One record | One discharge: a patient leaving a hospital, with dates, diagnosis, age, sex, procedures and reason for leaving |
| Size | 7,836,579 discharges from 2023 to 2025, after removing 828 stays of over 365 days |
| Covers | Public hospitals of the Ministry of Health, state health services and IMSS-Bienestar |
| Does not cover | Regular IMSS, ISSSTE, military and private hospitals |

**Who runs the hospitals changed.** IMSS-Bienestar hospitals went from 7% of discharges in 2023 to 69% in 2025, according to the institution code of each hospital.

**Tables used.** `Egresos` (one row per discharge) and `Procedimientos` (procedures, used to know who had surgery). Diagnoses use ICD-10 codes.

**Check it yourself.** The files come from `http://www.dgis.salud.gob.mx/descargas/datosabiertos/egresos/ssa_egresos_<year>.zip`. These are the SHA-256 hashes of the copies used here:

| File | SHA-256 |
|---|---|
| `ssa_egresos_2023.zip` | `8ad3e2e8b9c4e532e3f9c0ba2624f42f28864a7d4c278025658901987274b2c2` |
| `ssa_egresos_2024.zip` | `48225179ef83d32123735586e97b3384b6f7d1a04a7ac61d5bbcd75080b4b1bd` |
| `ssa_egresos_2025.zip` | `e1f86cd24c8ca0d6bdc583119adad918899e6d37be0833c66e50d0413bcabfcd` |

If a hash does not match, the DGIS may have corrected the file since then.

**Test files.** `data/sample/` holds generated files used only to run the tests without a network. No published result uses them, and a test fails if one does.

## Results: beds

- Stays over 7 days are 13.3% of stays in 2025 but use 53.8% of bed-days.
- Newborns with complications, fractures and mental health are 11% of stays but 24% of bed-days.
- Pregnancy and childbirth is 33.4% of stays but 14.1% of bed-days. Mental health is 1.4% of stays and 4.4% of bed-days.
- Stays over 7 days went from 12.2% in 2023 to 13.3% in 2025. With the 2023 mix of diagnoses, 2025 would be 12.6%, so more than half of the rise comes from a change in who is hospitalized, mainly fewer births.
- Pregnancy and childbirth is the top reason for hospitalization, with 27.5% of discharges in 2025.
- Mental health has the highest share of long stays: 57.7% in 2025.
- After adjusting for diagnosis, age and sex, adult long stays range from 10.3% to 29.0% across states. This is not a quality ranking.

Length of stay excludes the short-stay service, where it is always 0 days.

## Results: operated fractures

Adults who had surgery and whose main diagnosis was a fracture of the upper arm, forearm, thigh or lower leg, 2023 to 2025. Deaths and transfers are excluded.

- The average stay, adjusted for bone, age and sex, goes from 4.7 days in Aguascalientes to 13.7 in Quintana Roo.
- In 2025, 217 hospitals had at least 50 of these cases, which filled about 1,092 beds a day. If those above the typical hospital matched it, about 262 beds a day would be free.
- The data does not include the date of surgery, so it cannot show whether patients were waiting for it or recovering.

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

python main.py all --sample    # test files, no network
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

**Fracture beds.** Each hospital's days are compared with the national average for the same year, bone, age group and sex. The typical hospital is the median of that ratio. Extra days above it, divided by 365, are the beds.

**Model.** It covers adults in regular hospitalization, without pregnancy, childbirth or administrative admissions. It uses only fields that describe the admission: diagnosis, age, sex, state, origin, visit type, insurance, month and weekday. Three candidates are trained on 2023, the one with the best average precision on 2024 is chosen, and 2025 is kept for the final test.

## Privacy

- The source data is public and has no patient identifier.
- Only aggregates are published, with no individual discharges, exact dates or hospital codes.
- Groups with fewer than 20 discharges are left out.
- Tests check these rules on the published JSON file.

## Limitations

- The admission diagnosis matches the final one in about 95% of cases, so it may have been recorded later. The model could look better here than it would in practice.
- Without a patient identifier, readmissions cannot be measured, and the same person may appear in more than one year.
- Deaths and transfers shorten a stay, so a short stay is not always a good outcome.
- State and fracture values are not adjusted for severity, other injuries or type of hospital. The bed estimate is a size of the gap, not a promise of savings.
- This is a portfolio project, not a tool for clinical use.

This project is not affiliated with the DGIS.
