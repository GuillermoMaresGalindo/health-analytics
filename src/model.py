"""Modelo de estancia larga con datos conocidos al ingresar.

El primer año entrena, el segundo sirve para elegir y el último se usa solo para la prueba final.
"""

import pandas as pd
from sklearn.compose import make_column_transformer
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.inspection import permutation_importance
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score
from sklearn.model_selection import StratifiedKFold
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import OneHotEncoder, OrdinalEncoder, SplineTransformer, TargetEncoder

CATEGORIES = [
    "admission_chapter", "sex", "state_code", "origin_code", "visit_code", "insurance_code",
    "admission_month", "admission_weekday",
]
FEATURES = ["age_years", "diagnosis", *CATEGORIES]
TARGET = "long_stay"
IMPORTANCE_ROWS = 50_000


def read_year(con, year):
    # El diagnóstico va a tres caracteres (I21, K35): el cuarto es demasiado específico.
    data = con.execute(
        "SELECT *, admission_dx[1:3] AS diagnosis FROM adult_inpatients WHERE year = ?", [year]
    ).df()
    text = ["diagnosis", *CATEGORIES]
    data[text] = data[text].astype(object).where(data[text].notna(), "unknown").astype(str)
    return data[[*FEATURES, TARGET]]


def candidates(seed):
    folds = StratifiedKFold(5, shuffle=True, random_state=seed)
    return {
        # Referencia mínima: la tasa de estancias largas de cada diagnóstico.
        "diagnosis_rate": make_pipeline(
            make_column_transformer((TargetEncoder(cv=folds), ["diagnosis"])),
            LogisticRegression(),
        ),
        "logistic": make_pipeline(
            make_column_transformer(
                (SplineTransformer(), ["age_years"]),
                (OneHotEncoder(handle_unknown="infrequent_if_exist", min_frequency=50),
                 ["diagnosis", *CATEGORIES]),
            ),
            LogisticRegression(max_iter=1000),
        ),
        "boosted_trees": make_pipeline(
            make_column_transformer(
                ("passthrough", ["age_years"]),
                (TargetEncoder(cv=folds), ["diagnosis"]),
                (OrdinalEncoder(handle_unknown="use_encoded_value", unknown_value=float("nan")),
                 CATEGORIES),
            ),
            HistGradientBoostingClassifier(
                max_iter=300,
                categorical_features=list(range(2, 2 + len(CATEGORIES))),
                random_state=seed,
            ),
        ),
    }


def scores(actual, predicted):
    """Métricas generales y qué pasa si solo se revisa al 10% con más riesgo."""
    flagged = pd.Series(predicted, index=actual.index).nlargest(round(len(actual) / 10)).index
    return {
        "roc_auc": roc_auc_score(actual, predicted),
        "average_precision": average_precision_score(actual, predicted),
        "brier": brier_score_loss(actual, predicted),
        "top10_precision_pct": 100 * actual[flagged].mean(),
        "top10_recall_pct": 100 * actual[flagged].sum() / actual.sum(),
    }


def select(config, con):
    """Entrena los candidatos y elige el de mejor precisión promedio en el año de validación."""
    train_year, valid_year, _ = config["years"]
    train, valid = read_year(con, train_year), read_year(con, valid_year)
    models, rows = {}, []
    for name, model in candidates(config["seed"]).items():
        models[name] = model.fit(train[FEATURES], train[TARGET])
        predicted = model.predict_proba(valid[FEATURES])[:, 1]
        rows.append({"model": name, **scores(valid[TARGET], predicted)})
    comparison = pd.DataFrame(rows)
    best = comparison.loc[comparison["average_precision"].idxmax(), "model"]

    part = valid.sample(min(IMPORTANCE_ROWS, len(valid)), random_state=config["seed"])
    drop = permutation_importance(
        models[best], part[FEATURES], part[TARGET],
        scoring="roc_auc", n_repeats=3, random_state=config["seed"],
    )
    importance = pd.DataFrame({"feature": FEATURES, "auc_drop": drop.importances_mean})
    return {
        "name": best,
        "model": models[best],
        "baseline": models["diagnosis_rate"],
        "comparison": comparison,
        "importance": importance.sort_values("auc_drop", ascending=False, ignore_index=True),
    }


def observed_vs_predicted(test, groups, min_group):
    table = test.groupby(groups, observed=True).agg(
        rows=(TARGET, "size"), predicted_pct=("risk", "mean"), observed_pct=(TARGET, "mean")
    )
    table[["predicted_pct", "observed_pct"]] *= 100
    return table[table["rows"] >= min_group].rename_axis("group").reset_index()


def evaluate(config, con, chosen):
    """Prueba final con el último año. No se usa para elegir ni ajustar nada."""
    test = read_year(con, config["years"][-1])
    base_risk = chosen["baseline"].predict_proba(test[FEATURES])[:, 1]
    test["risk"] = chosen["model"].predict_proba(test[FEATURES])[:, 1]
    deciles = pd.qcut(test["risk"].rank(method="first"), 10, labels=range(1, 11))
    ages = pd.cut(test["age_years"], [18, 30, 45, 60, 75, 200], right=False,
                  labels=["18-29", "30-44", "45-59", "60-74", "75+"])
    return {
        "test": pd.DataFrame([
            {"model": "diagnosis_rate", **scores(test[TARGET], base_risk)},
            {"model": chosen["name"], **scores(test[TARGET], test["risk"])},
        ]),
        "calibration": observed_vs_predicted(test, deciles, config["min_group"]),
        "by_age": observed_vs_predicted(test, ages, config["min_group"]),
        "by_sex": observed_vs_predicted(test, "sex", config["min_group"]),
    }


def analyze(config, con):
    chosen = select(config, con)
    return {**chosen, **evaluate(config, con, chosen)}


def print_summary(result):
    print(f"\nModelo elegido: {result['name']}")
    for name in ("comparison", "importance", "test", "calibration", "by_age", "by_sex"):
        print(f"\n{name}\n" + result[name].round(3).to_string(index=False))
