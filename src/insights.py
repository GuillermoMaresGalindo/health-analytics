"""Convierte los análisis en el JSON que lee el sitio. Los textos van en inglés, como el sitio.

Todo lo que se publica es agregado: no salen egresos individuales, fechas ni claves de hospital.
"""

import json
from datetime import date

MODEL_NAMES = {
    "diagnosis_rate": "Diagnosis rate only",
    "logistic": "Logistic regression",
    "boosted_trees": "Gradient boosted trees",
}
FEATURE_NAMES = {
    "diagnosis": "Diagnosis (ICD-10, 3 characters)",
    "admission_chapter": "Diagnosis chapter",
    "age_years": "Age",
    "sex": "Sex",
    "state_code": "State",
    "origin_code": "Where the patient came from",
    "visit_code": "First or repeat visit",
    "insurance_code": "Insurance",
    "admission_month": "Month",
    "admission_weekday": "Weekday",
}


def kpi(label, value, unit="", delta=None):
    return {"label": label, "value": value, "unit": unit, "delta": delta}


def chart(id, type, title, x, series, data, filter_key=None):
    return {
        "id": id,
        "type": type,
        "title": title,
        "x": x,
        "series": [{"key": key, "label": label} for key, label in series.items()],
        "filter_key": filter_key,
        "data": data,
    }


def records(frame, columns, decimals=1):
    """Filas como dicts con tipos nativos de Python, redondeadas."""
    return json.loads(frame[columns].round(decimals).to_json(orient="records"))


def named_models(table):
    table = table.assign(model=table["model"].map(MODEL_NAMES))
    return records(table, list(table.columns), 3)


def build_health(stays, model, config, source):
    train_year, valid_year, test_year = config["years"]
    days = config["long_stay_days"]
    by_year, chapters, states = stays["by_year"], stays["by_chapter"], stays["by_state"]
    first, last = by_year.iloc[0], by_year.iloc[-1]
    ages = (
        stays["by_age_sex"]
        .assign(order=range(len(stays["by_age_sex"])))
        .pivot_table(index=["year", "age_group"], columns="sex",
                     values=["long_stay_pct", "order"], aggfunc="min")
    )
    ages = ages.sort_values(("order", "Men"))["long_stay_pct"].reset_index()

    baseline, final = model["test"].iloc[0], model["test"].iloc[1]
    group_columns = ["group", "rows", "predicted_pct", "observed_pct"]
    by_sex = model["by_sex"][model["by_sex"]["group"] != "unknown"]
    importance = model["importance"].assign(
        feature=model["importance"]["feature"].map(FEATURE_NAMES)
    )

    groups, fractures = stays["by_patient_group"], stays["fractures_by_state"]
    beds = stays["fracture_beds"].iloc[0]
    institutions = stays["by_institution"]
    bienestar = institutions[institutions["institution"] == "IMSS-Bienestar"]
    bienestar = bienestar.set_index("year")["share_pct"]
    heavy = groups[
        (groups["year"] == test_year)
        & groups["patient_group"].isin(["Newborns with complications", "Fractures", "Mental health"])
    ]

    top = chapters[chapters["year"] == last["year"]].iloc[0]
    longest = chapters[chapters["year"] == last["year"]].nlargest(1, "long_stay_pct").iloc[0]
    limitations = [
        "Covers public hospitals of the Ministry of Health, state health services and "
        "IMSS-Bienestar. Regular IMSS, ISSSTE, military and private hospitals are not included.",
        "The date of surgery is not recorded, so the data cannot show whether fracture patients "
        "were waiting for surgery or recovering from it.",
        "Fracture stays are adjusted for bone, age and sex, but not for severity, other injuries "
        "or how each hospital records its discharges.",
        "There is no patient identifier, so readmissions cannot be measured.",
        "Deaths and transfers shorten a stay, so a short stay is not always a good outcome.",
        "State values are adjusted for diagnosis, age and sex, but not for severity or type of "
        "hospital. They are not a quality ranking.",
        "The admission diagnosis matches the final one in about 95% of cases, so it may have been "
        "recorded later. The model could look better here than it would in practice.",
        "The model is a portfolio exercise, not a tool for clinical use.",
    ]
    if source == "sample":
        limitations.insert(0, "Synthetic sample data. The numbers do not describe real patients.")

    return {
        "project": "health-analytics",
        "generated_at": date.today().isoformat(),
        "source": source,
        "kpis": [
            kpi("Hospital discharges analyzed", int(by_year["discharges"].sum())),
            kpi(f"Stays over {days} days in {test_year}", round(float(last["long_stay_pct"]), 1), "%",
                round(float(last["long_stay_pct"] - first["long_stay_pct"]), 1)),
            kpi(f"Bed-days used by those stays in {test_year}",
                round(float(last["long_stay_days_pct"]), 1), "%",
                round(float(last["long_stay_days_pct"] - first["long_stay_days_pct"]), 1)),
            kpi(f"Stays over {days} days, with the {train_year} mix of diagnoses", round(float(last["same_mix_pct"]), 1), "%",
                round(float(last["same_mix_pct"] - first["same_mix_pct"]), 1)),
            kpi(f"Fracture beds a day above the typical hospital in {test_year}",
                round(float(beds["avoidable_beds"]))),
            kpi(f"Model ROC AUC on {test_year}", round(float(final["roc_auc"]), 3)),
        ],
        "charts": [
            chart(
                "long_stays", "line", f"Stays over {days} days (%)", "year",
                {"long_stay_pct": "Observed", "same_mix_pct": f"With the {train_year} mix of diagnoses"},
                records(by_year, ["year", "long_stay_pct", "same_mix_pct", "discharges"]),
            ),
            chart(
                "causes", "bar", "Reasons for hospitalization (% of discharges)", "chapter",
                {"share_pct": "Share of discharges"},
                records(chapters, ["year", "chapter", "share_pct", "discharges"]), "year",
            ),
            chart(
                "bed_days", "bar", "Who is admitted and who uses the beds (%)", "chapter",
                {"stays_pct": "Share of stays", "bed_days_pct": "Share of bed-days"},
                records(
                    chapters.sort_values(["year", "bed_days_pct"], ascending=[True, False]),
                    ["year", "chapter", "stays_pct", "bed_days_pct"],
                ), "year",
            ),
            chart(
                "long_stays_by_cause", "bar", f"Stays over {days} days by reason (%)", "chapter",
                {"long_stay_pct": f"Over {days} days"},
                records(
                    chapters.sort_values(["year", "long_stay_pct"], ascending=[True, False]),
                    ["year", "chapter", "long_stay_pct", "median_days", "mean_days"],
                ), "year",
            ),
            chart(
                "long_stays_by_age", "bar",
                f"Stays over {days} days by age and sex, without pregnancy (%)", "age_group",
                {"Men": "Men", "Women": "Women"},
                records(ages, ["year", "age_group", "Men", "Women"]), "year",
            ),
            chart(
                "long_stays_by_state", "bar",
                f"Adult stays over {days} days by state, {train_year}-{test_year} (%)", "state",
                {"adjusted_pct": "Adjusted", "long_stay_pct": "Observed"},
                records(states, ["state", "adjusted_pct", "long_stay_pct", "discharges"]),
            ),
            chart(
                "institutions", "bar", "Who runs the hospitals (% of discharges)", "institution",
                {"share_pct": "Share of discharges"},
                records(institutions, ["year", "institution", "share_pct", "discharges"]), "year",
            ),
            chart(
                "stay_length", "bar", "Stays and bed-days by length of stay (%)", "length",
                {"stays_pct": "Share of stays", "bed_days_pct": "Share of bed-days"},
                records(stays["by_length"], ["year", "length", "stays_pct", "bed_days_pct"]), "year",
            ),
            chart(
                "patient_groups", "bar", "Stays and bed-days by type of patient (%)", "patient_group",
                {"stays_pct": "Share of stays", "bed_days_pct": "Share of bed-days"},
                records(
                    groups,
                    ["year", "patient_group", "stays_pct", "bed_days_pct", "beds", "median_days"],
                ), "year",
            ),
            chart(
                "fractures_by_state", "bar",
                f"Days in hospital with an operated arm or leg fracture, adults, "
                f"{train_year}-{test_year}", "state",
                {"adjusted_days": "Adjusted average", "median_days": "Median"},
                records(fractures, ["state", "adjusted_days", "median_days", "discharges"]),
            ),
            chart(
                "calibration", "line", f"Predicted and observed long stays by risk group, {test_year} (%)",
                "group", {"predicted_pct": "Predicted", "observed_pct": "Observed"},
                records(model["calibration"], group_columns),
            ),
            chart(
                "importance", "bar", "What the model relies on (drop in ROC AUC when shuffled)", "feature",
                {"auc_drop": "Drop in ROC AUC"},
                records(importance, ["feature", "auc_drop"], 3),
            ),
        ],
        "highlights": [
            f"Stays over {days} days were {last['long_stay_pct']:.1f}% of stays in {test_year} but used "
            f"{last['long_stay_days_pct']:.1f}% of bed-days.",
            f"Newborns with complications, fractures and mental health were "
            f"{heavy['stays_pct'].sum():.0f}% of stays in {test_year} but "
            f"{heavy['bed_days_pct'].sum():.0f}% of bed-days.",
            f"For adults with an operated arm or leg fracture, the adjusted average stay ranges "
            f"from {fractures['adjusted_days'].min():.1f} to "
            f"{fractures['adjusted_days'].max():.1f} days across states.",
            f"If hospitals above the typical fracture stay matched it, about "
            f"{beds['avoidable_beds']:.0f} beds a day would be free in {test_year}.",
            f"IMSS-Bienestar hospitals went from {bienestar.get(train_year, 0):.0f}% of discharges "
            f"in {train_year} to {bienestar.get(test_year, 0):.0f}% in {test_year}.",
            f"The top reason for hospitalization in {test_year} was {top['chapter'].lower()}, "
            f"with {top['share_pct']:.1f}% of discharges.",
            f"Stays over {days} days went from {first['long_stay_pct']:.1f}% in {train_year} to "
            f"{last['long_stay_pct']:.1f}% in {test_year}. With the same mix of diagnoses, "
            f"{test_year} would be {last['same_mix_pct']:.1f}%.",
            f"{longest['chapter']} had the highest share of long stays in {test_year}: "
            f"{longest['long_stay_pct']:.1f}%.",
            f"Adjusted long stays range from {states['adjusted_pct'].min():.1f}% to "
            f"{states['adjusted_pct'].max():.1f}% across states.",
            f"Of the 10% of patients the model rates as highest risk, {final['top10_precision_pct']:.0f}% "
            f"had a long stay, against {baseline['top10_precision_pct']:.0f}% when using the "
            f"diagnosis alone.",
        ],
        "limitations": limitations,
        "model": {
            "name": MODEL_NAMES[model["name"]],
            "target": f"Stay longer than {days} days",
            "population": "Adults in regular hospitalization, without pregnancy, childbirth "
                          "or administrative admissions",
            "train_year": train_year,
            "validation_year": valid_year,
            "test_year": test_year,
            "validation": named_models(model["comparison"]),
            "test": named_models(model["test"]),
            "by_age": records(model["by_age"], group_columns),
            "by_sex": records(by_sex, group_columns),
        },
    }


def write(insights, path):
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(insights, ensure_ascii=False, indent=1, allow_nan=False)
    path.write_text(text + "\n", encoding="utf-8", newline="\n")
