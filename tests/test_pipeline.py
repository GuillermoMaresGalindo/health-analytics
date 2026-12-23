import json
import re
import zipfile

import pytest
import requests

import main
from src import dgis, discharges, insights, model, stays

CONFIG = main.yaml.safe_load((main.ROOT / "config.yaml").read_text(encoding="utf-8"))
FIRST, VALIDATION, LAST = CONFIG["years"]


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def blocked(*args, **kwargs):
        raise AssertionError("La prueba intentó usar la red")

    monkeypatch.setattr(requests, "get", blocked)


@pytest.fixture(scope="module")
def sample():
    return discharges.load(CONFIG, main.SAMPLE)


@pytest.fixture(scope="module")
def chosen(sample):
    return model.select(CONFIG, sample)


@pytest.fixture(scope="module")
def sample_json(sample, chosen, tmp_path_factory):
    path = tmp_path_factory.mktemp("output") / "health.json"
    result = {**chosen, **model.evaluate(CONFIG, sample, chosen)}
    data = insights.build_health(stays.analyze(CONFIG, sample), result, CONFIG, "sample")
    insights.write(data, path)
    return path


@pytest.fixture(params=["sample", "published"])
def insights_text(request, sample_json):
    """El JSON recién generado con la muestra y el que está versionado en output/."""
    path = sample_json if request.param == "sample" else main.OUTPUT / "health.json"
    return path.read_text(encoding="utf-8")


# --- Contrato y privacidad ---


def test_contract(insights_text):
    data = json.loads(insights_text)
    assert set(data) == {
        "project", "generated_at", "source", "kpis", "charts", "highlights", "limitations", "model",
    }
    assert data["source"] in {"sample", "dgis"}
    assert data["kpis"] and data["charts"] and data["highlights"] and data["limitations"]
    for kpi in data["kpis"]:
        assert set(kpi) == {"label", "value", "unit", "delta"}
    for chart in data["charts"]:
        assert set(chart) == {"id", "type", "title", "x", "series", "filter_key", "data"}
        assert chart["type"] in {"line", "bar", "area", "heatmap"}
        assert chart["data"], chart["id"]
        needed = {chart["x"], *(series["key"] for series in chart["series"])}
        if chart["filter_key"]:
            needed.add(chart["filter_key"])
        for row in chart["data"]:
            assert needed <= set(row), chart["id"]
            assert None not in row.values(), chart["id"]


def test_published_json_uses_real_data():
    data = json.loads((main.OUTPUT / "health.json").read_text(encoding="utf-8"))
    assert data["source"] == "dgis"


def test_no_private_data(insights_text):
    data = json.loads(insights_text)
    del data["generated_at"]
    text = json.dumps(data, ensure_ascii=False)
    assert not re.search(r"[A-Z]{5}\d{6}", text), "parece la clave de un hospital (CLUES)"
    assert not re.search(r"\d{4}-\d{2}-\d{2}", text), "fecha exacta"

    allowed = {
        "year", "chapter", "age_group", "Men", "Women", "state", "group", "feature", "auc_drop",
        "discharges", "rows", "share_pct", "long_stay_pct", "same_mix_pct", "adjusted_pct",
        "institution", "length", "patient_group", "beds", "adjusted_days",
        "median_days", "mean_days", "stays_pct", "bed_days_pct", "predicted_pct", "observed_pct",
    }
    tables = [chart["data"] for chart in data["charts"]]
    tables += [data["model"]["by_age"], data["model"]["by_sex"]]
    for row in (row for table in tables for row in table):
        assert set(row) <= allowed
        for count in ("discharges", "rows"):
            assert row.get(count, CONFIG["min_group"]) >= CONFIG["min_group"], "grupo demasiado chico"


# --- Limpieza y descriptivo ---


def discharge(copies=1, **changes):
    row = {
        "CLUES": "ASSSA000001", "DIAS_ESTA": 2, "CVEEDAD": 5, "EDAD": 40, "SEXO": 1, "TIPSERV": 1,
        "PROCED": 1, "VEZ": 1, "DERHAB": 1, "MOTEGRE": 2, "INGRE": "2023-03-01",
        "DIAG_INI": "K359", "AFECPRIN": "K359",
    }
    return [{**row, **changes}] * copies


def load_rows(folder, rows_by_year):
    """`operated` no es columna de la DGIS: marca qué egresos llevan cirugía en Procedimientos."""
    for year, rows in rows_by_year.items():
        columns = [column for column in rows[0] if column != "operated"]
        lines, procedures = ["|".join(["ID", *columns])], ["ID|TIPO|QUIROF"]
        for number, row in enumerate(rows, 1):
            lines.append("|".join(map(str, [number, *(row[column] for column in columns)])))
            # Dos cirugías no deben duplicar el egreso.
            procedures += [f"{number}|Q|1"] * 2 if row.get("operated") else [f"{number}|T|2"]
        with zipfile.ZipFile(folder / f"ssa_egresos_{year}.zip", "w") as archive:
            archive.writestr("Registros/Egresos.txt", "\r\n".join(lines) + "\r\n")
            archive.writestr("Registros/Procedimientos.txt", "\r\n".join(procedures) + "\r\n")
    return discharges.load({**CONFIG, "years": list(rows_by_year)}, folder)


def test_cleaning(tmp_path):
    con = load_rows(tmp_path, {2023: [
        *discharge(DIAS_ESTA=7),
        *discharge(DIAS_ESTA=8),
        *discharge(DIAS_ESTA=365),
        *discharge(DIAS_ESTA=366),  # extrema: se quita
        *discharge(EDAD=11, CVEEDAD=4),  # 11 meses
        *discharge(EDAD=999, CVEEDAD=9),  # sin especificar
        *discharge(EDAD=17),
        *discharge(TIPSERV=2, DIAS_ESTA=0),
        *discharge(DIAG_INI="O800", SEXO=2),
        *discharge(DIAG_INI="Z302"),
        *discharge(DIAG_INI="D486", AFECPRIN="D500"),
    ]})
    rows = con.sql("SELECT * FROM discharges").df()
    assert len(rows) == 10
    assert rows["long_stay"].tolist()[:3] == [False, True, True]
    assert rows["age_years"].iloc[3] == 0
    assert rows["age_years"].isna().sum() == 1
    assert rows["admission_chapter"].iloc[-1] == "Cancer and other tumors"
    assert rows["main_chapter"].iloc[-1] == "Blood and immune system"
    # Solo adultos en hospitalización normal, sin O, P ni Z.
    assert con.sql("SELECT count(*) FROM adult_inpatients").fetchall() == [(4,)]


def test_case_mix_and_small_groups(tmp_path):
    # Las tasas por diagnóstico no cambian (apendicitis 0%, fractura 50%); solo la mezcla.
    def year_rows(appendicitis, fracture_pairs, state):
        clues = f"{state}SSA000001"
        fracture = {"DIAG_INI": "S720", "AFECPRIN": "S720", "CLUES": clues}
        return [
            *discharge(appendicitis, CLUES=clues),
            *discharge(fracture_pairs, **fracture),
            *discharge(fracture_pairs, **fracture, DIAS_ESTA=20),
            *discharge(19, DIAG_INI="H250", AFECPRIN="H250", CLUES="ZSSSA000001"),
        ]

    con = load_rows(tmp_path, {2023: year_rows(300, 50, "AS"), 2024: year_rows(100, 150, "BC")})
    result = stays.analyze(CONFIG, con)

    by_year = result["by_year"]
    assert by_year["long_stay_pct"].iloc[1] > 2 * by_year["long_stay_pct"].iloc[0]
    assert by_year["same_mix_pct"].iloc[1] == pytest.approx(by_year["same_mix_pct"].iloc[0])

    states = result["by_state"].set_index("state")
    assert states.loc["Baja California", "long_stay_pct"] > states.loc["Aguascalientes", "long_stay_pct"]
    assert states.loc["Baja California", "adjusted_pct"] == pytest.approx(
        states.loc["Aguascalientes", "adjusted_pct"]
    )
    assert "Eye" not in set(result["by_chapter"]["chapter"]), "19 egresos no se publican"


def test_bed_days(tmp_path):
    con = load_rows(tmp_path, {2023: [
        *discharge(80, DIAS_ESTA=1),
        *discharge(20, DIAS_ESTA=16, DIAG_INI="F200", AFECPRIN="F200"),
        *discharge(50, TIPSERV=2, DIAS_ESTA=0),  # corta estancia: no cuenta
    ]})
    result = stays.analyze(CONFIG, con)
    assert result["by_year"]["long_stay_days_pct"].iloc[0] == pytest.approx(80)
    chapters = result["by_chapter"].set_index("chapter")
    assert chapters.loc["Mental health", "stays_pct"] == pytest.approx(20)
    assert chapters.loc["Mental health", "bed_days_pct"] == pytest.approx(80)


def test_operated_fractures(tmp_path):
    def fractures(copies, state, days, dx="S720", **changes):
        return discharge(copies, CLUES=f"{state}SSA000001", DIAS_ESTA=days, DIAG_INI=dx,
                         AFECPRIN=dx, **{"operated": True, **changes})

    con = load_rows(tmp_path, {2023: [
        *fractures(60, "AS", 4),
        *fractures(60, "BC", 8),
        *fractures(60, "CS", 12),
        *fractures(30, "AS", 90, operated=False),
        *fractures(30, "AS", 90, MOTEGRE=5),  # defunción
        *fractures(30, "AS", 90, dx="S020"),  # cráneo
    ]})
    result = stays.analyze(CONFIG, con)
    states = result["fractures_by_state"].set_index("state")
    assert states["discharges"].tolist() == [60, 60, 60]
    assert states.loc["Aguascalientes", "adjusted_days"] == pytest.approx(4)
    assert states.loc["Chiapas", "adjusted_days"] == pytest.approx(12)
    # El hospital mediano tarda 8 días: solo sobran 4 días en cada caso de Chiapas.
    assert result["fracture_beds"]["avoidable_beds"].iloc[0] == pytest.approx(60 * 4 / 365)


def test_institutions(tmp_path):
    con = load_rows(tmp_path, {2023: [
        *discharge(50, CLUES="ASSSA000001"),
        *discharge(30, CLUES="ASIMB000001"),
        *discharge(20, CLUES="ASIMO000001"),
    ]})
    shares = stays.analyze(CONFIG, con)["by_institution"].set_index("institution")["share_pct"]
    assert shares["IMSS-Bienestar"] == pytest.approx(50)


# --- Modelo ---


def test_model_uses_only_admission_data():
    after_admission = {"stay_days", "long_stay", "main_chapter", "died", "transferred"}
    assert not after_admission & set(model.FEATURES)


def test_selection_never_reads_the_test_year(sample, monkeypatch):
    years, read_year = [], model.read_year

    def spy(con, year):
        years.append(year)
        return read_year(con, year)

    monkeypatch.setattr(model, "read_year", spy)
    model.select(CONFIG, sample)
    assert years == [FIRST, VALIDATION]


def test_model_recovers_known_effect(sample, chosen):
    # El generador hace más largas las estancias por F200 que por K359, y suben con la edad.
    test = model.read_year(sample, LAST)
    test["risk"] = chosen["model"].predict_proba(test[model.FEATURES])[:, 1]
    risk = test.groupby("diagnosis")["risk"].mean()
    assert risk["F20"] > risk["S72"] > risk["K35"]
    older, younger = test["age_years"] >= 75, test["age_years"] < 30
    assert test.loc[older, "risk"].mean() > test.loc[younger, "risk"].mean()

    result = model.evaluate(CONFIG, sample, chosen)
    assert result["test"]["roc_auc"].iloc[1] > 0.7
    gap = (result["calibration"]["predicted_pct"] - result["calibration"]["observed_pct"]).abs()
    assert gap.max() < 10


# --- Descarga ---


class FakeDownload:
    def __init__(self, body):
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *error):
        pass

    def raise_for_status(self):
        pass

    def iter_content(self, size):
        yield self.body


def test_download_rejects_bad_files_and_does_not_repeat(tmp_path, monkeypatch):
    monkeypatch.setattr(requests, "get", lambda *a, **k: FakeDownload(b"<html>error</html>"))
    with pytest.raises(RuntimeError, match="no es un zip"):
        dgis.download(2023, tmp_path)
    assert not list(tmp_path.glob("*.zip"))

    body = (main.SAMPLE / "ssa_egresos_2023.zip").read_bytes()
    calls = []
    monkeypatch.setattr(requests, "get", lambda *a, **k: calls.append(1) or FakeDownload(body))
    dgis.download(2023, tmp_path)
    dgis.download(2023, tmp_path)
    assert len(calls) == 1
    assert [path.name for path in tmp_path.iterdir()] == ["ssa_egresos_2023.zip"]
