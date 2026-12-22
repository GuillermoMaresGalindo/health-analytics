"""Genera data/sample/ssa_egresos_<año>.zip: egresos sintéticos con el formato de la DGIS.

Ninguna fila sale de los datos reales. Incluye a propósito lo que hay que limpiar o excluir:
corta estancia, embarazo y parto, menores, edades sin especificar y estancias imposibles.

Efecto conocido, para comprobar que el modelo lo recupera: la probabilidad de pasar de
7 días depende del capítulo del diagnóstico y sube con la edad.
"""

import math
import random
import zipfile
from datetime import date, timedelta
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "data" / "sample"
ROWS_PER_YEAR = 5000

COLUMNS = (
    "ID CLUES EGRESO INGRE DIAS_ESTA TUHPSIQ SERVHC SERVHP CVEEDAD EDAD NACIOEN SEXO PESO TALLA "
    "DERHAB ENTIDAD MUNIC LOC INDIGENA HABLA_LENGUA LENGUA_INDIGENA TIPSERV SERVICIOINGRE "
    "SERVICIO02 SERVICIO03 SERVICIOEGRE PROCED CLUESPROCED MOTEGRE CLUESREFERIDO DIAG_INI "
    "AFECPRIN VEZ INFEC CAUSAEXT MES_ESTADISTICO ESTADO_CONYUGAL_KEY MP GESTAS PARTOS ABORTOS "
    "HAYPROD TIPATEN GESTAC PRODUCTO TIPNACI PLANFAM CESAREAS TOTAL_PRODUCTOS"
).split()

# Diagnóstico: (peso, log-odds de una estancia larga).
DIAGNOSES = {
    "K359": (20, -2.6), "K802": (18, -2.4), "N390": (12, -2.0), "C509": (10, -1.8),
    "I219": (8, -1.2), "E119": (10, -1.1), "J189": (9, -0.8), "S720": (8, -0.4), "F200": (3, 0.6),
}
OBSTETRIC = ["O800", "O829", "O342"]
STATES = {"AS": "01", "CS": "07", "DF": "09", "JC": "14", "MC": "15", "VZ": "30"}


def long_stay_probability(diagnosis, age):
    return 1 / (1 + math.exp(-(DIAGNOSES[diagnosis][1] + 0.02 * (age - 50))))


def make_row(rng, year, number):
    state = rng.choice(list(STATES))
    age, age_unit, sex = rng.randint(18, 90), 5, rng.choice([1, 2])
    service, reason, days = 1, rng.choices([2, 3, 4, 5], weights=[90, 3, 2, 5])[0], 0

    kind = rng.choices(["adult", "obstetric", "short", "child"], weights=[45, 30, 17, 8])[0]
    if kind == "obstetric":
        diagnosis, age, sex, days = rng.choice(OBSTETRIC), rng.randint(15, 42), 2, rng.randint(1, 3)
    else:
        weights = [weight for weight, _ in DIAGNOSES.values()]
        diagnosis = rng.choices(list(DIAGNOSES), weights=weights)[0]
        if kind == "short":
            service = 2
        else:
            if kind == "child":
                age, age_unit = rng.choice([(rng.randint(1, 17), 5), (rng.randint(1, 11), 4)])
            is_long = rng.random() < long_stay_probability(diagnosis, age if age_unit == 5 else 0)
            days = 8 + int(rng.expovariate(1 / 6)) if is_long else rng.randint(1, 7)

    dirt = rng.random()
    if dirt < 0.002:
        age, age_unit = 999, 9
    elif dirt < 0.003 and service == 1:
        days = 15_000

    discharge = date(year, 1, 1) + timedelta(days=rng.randrange(365))
    # En hospitalización normal, entrar y salir el mismo día cuenta como 1 día.
    nights = 0 if days == 1 and rng.random() < 0.5 else days
    row = dict.fromkeys(COLUMNS, "-1")
    row.update(
        ID=number,
        CLUES=f"{state}SSA00000{rng.randint(1, 5)}",
        EGRESO=discharge,
        INGRE=discharge - timedelta(days=nights),
        DIAS_ESTA=days,
        CVEEDAD=age_unit,
        EDAD=age,
        SEXO=sex,
        DERHAB=rng.choice([0, 1, 2, 10, 14]),
        ENTIDAD=STATES[state],
        TIPSERV=service,
        PROCED=rng.choices([1, 2, 3], weights=[23, 73, 4])[0],
        MOTEGRE=reason,
        CLUESPROCED="NULL",
        CLUESREFERIDO="NULL",
        DIAG_INI=diagnosis,
        AFECPRIN=diagnosis,
        VEZ=rng.choices([1, 2], weights=[80, 20])[0],
        MES_ESTADISTICO=discharge.month,
        TIPATEN=2 if kind == "obstetric" else 8,
    )
    return "|".join(str(row[column]) for column in COLUMNS)


def main():
    config = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
    rng = random.Random(config["seed"])
    SAMPLE.mkdir(parents=True, exist_ok=True)
    for year in config["years"]:
        rows = [make_row(rng, year, number) for number in range(1, ROWS_PER_YEAR + 1)]
        text = "\r\n".join(["|".join(COLUMNS), *rows]) + "\r\n"
        # Fecha fija para que el zip sea idéntico en cada corrida.
        info = zipfile.ZipInfo("Registros/Egresos.txt", date_time=(2026, 1, 1, 0, 0, 0))
        info.compress_type = zipfile.ZIP_DEFLATED
        with zipfile.ZipFile(SAMPLE / f"ssa_egresos_{year}.zip", "w") as archive:
            archive.writestr(info, text.encode("utf-8-sig"))
        print(f"{year}: {len(rows)} egresos sintéticos")


if __name__ == "__main__":
    main()
