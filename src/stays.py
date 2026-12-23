"""Análisis descriptivo: de qué se hospitaliza la gente y cuánto se queda."""

from src.discharges import SQL

# La clave de cada hospital (CLUES) empieza con estas dos letras.
STATES = {
    "AS": "Aguascalientes", "BC": "Baja California", "BS": "Baja California Sur", "CC": "Campeche",
    "CL": "Coahuila", "CM": "Colima", "CS": "Chiapas", "CH": "Chihuahua", "DF": "Ciudad de México",
    "DG": "Durango", "GT": "Guanajuato", "GR": "Guerrero", "HG": "Hidalgo", "JC": "Jalisco",
    "MC": "Estado de México", "MN": "Michoacán", "MS": "Morelos", "NT": "Nayarit",
    "NL": "Nuevo León", "OC": "Oaxaca", "PL": "Puebla", "QT": "Querétaro", "QR": "Quintana Roo",
    "SP": "San Luis Potosí", "SL": "Sinaloa", "SR": "Sonora", "TC": "Tabasco", "TS": "Tamaulipas",
    "TL": "Tlaxcala", "VZ": "Veracruz", "YN": "Yucatán", "ZS": "Zacatecas",
}


def analyze(config, con):
    for name in ("min_group", "min_hospital_cases"):
        con.execute(f"SET VARIABLE {name} = ?", [config[name]])
    con.execute((SQL / "stays.sql").read_text(encoding="utf-8"))
    result = {
        name: con.sql(f"SELECT * FROM {name}").df()
        for name in (
            "by_year", "by_chapter", "by_age_sex", "by_state", "by_institution", "by_length",
            "by_patient_group", "fractures_by_state", "fracture_beds",
        )
    }
    for name in ("by_state", "fractures_by_state"):
        result[name].insert(0, "state", result[name].pop("state_code").map(STATES))
    return result


def print_summary(result):
    last_year = result["by_year"]["year"].max()
    chapters, ages = result["by_chapter"], result["by_age_sex"]
    tables = [
        result["by_year"],
        chapters[chapters["year"] == last_year],
        ages[ages["year"] == last_year].pivot(index="age_group", columns="sex", values="long_stay_pct")
        .reindex(ages["age_group"].unique()).reset_index(),
        result["by_state"],
        result["by_institution"],
        *(result[name][result[name]["year"] == last_year] for name in ("by_length", "by_patient_group")),
        result["fractures_by_state"],
        result["fracture_beds"],
    ]
    for table in tables:
        print("\n" + table.round(1).to_string(index=False))
