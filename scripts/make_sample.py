"""Genera data/sample/export.zip: datos sintéticos con el formato del export de Apple Health.

No describe a ninguna persona. Incluye a propósito lo que complica un export real:
- El iPhone y el Watch cuentan los mismos pasos, así que sumarlos los duplica.
- El iPhone registra "en cama" encima de las fases de sueño del Watch.
- Hay registros duplicados, semanas sin Watch, tipos que no se usan y campos privados falsos.

Efectos conocidos, para comprobar que el análisis los recupera:
- Cada hora extra de sueño suma unos 700 pasos ese día.
- Cerca de 3% de los días son atípicos: pocos pasos, pulso alto y HRV baja.
"""

import random
import zipfile
from datetime import datetime, timedelta
from pathlib import Path
from xml.sax.saxutils import quoteattr

import yaml

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "data" / "sample"

START = datetime(2024, 1, 1)  # lunes
DAYS = 104 * 7
NO_WATCH_DAYS = range(300, 314)  # dos semanas sin Watch: solo quedan los pasos del iPhone

STEPS_PER_SLEEP_HOUR = 700
ATYPICAL_RATE = 0.03
DUPLICATE_RATE = 0.01

HOURS = range(7, 23)
HOUR_WEIGHTS = [3, 6, 5, 3, 3, 4, 6, 5, 3, 3, 5, 8, 7, 4, 2, 1]

WATCH = "Apple Watch de Persona de Muestra"
PHONE = "iPhone de Persona de Muestra"
SLEEP = "HKCategoryTypeIdentifierSleepAnalysis"
SLEEP_VALUE = "HKCategoryValueSleepAnalysis"
QUANTITY = "HKQuantityTypeIdentifier"

HEADER = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE HealthData [
<!ELEMENT HealthData (ExportDate,Me,Record*)>
<!ATTLIST HealthData locale CDATA #REQUIRED>
<!ELEMENT ExportDate EMPTY>
<!ATTLIST ExportDate value CDATA #REQUIRED>
<!ELEMENT Me EMPTY>
<!ELEMENT Record EMPTY>
]>
<HealthData locale="es_MX">
 <ExportDate value="2025-12-29 09:00:00 -0600"/>
 <Me HKCharacteristicTypeIdentifierDateOfBirth="1900-01-01" \
HKCharacteristicTypeIdentifierBiologicalSex="HKBiologicalSexNotSet" \
HKCharacteristicTypeIdentifierBloodType="HKBloodTypeNotSet"/>
"""


def stamp(moment):
    return moment.strftime("%Y-%m-%d %H:%M:%S -0600")


def record(type, source, start, end, value, unit=None):
    fields = {
        "type": type,
        "sourceName": source,
        "sourceVersion": "11.0",
        "device": "<<HKDevice: 0x000000000>, name:dispositivo_de_muestra>",
        "unit": unit,
        "creationDate": stamp(end),
        "startDate": stamp(start),
        "endDate": stamp(end),
        "value": str(value),
    }
    attributes = " ".join(f"{k}={quoteattr(v)}" for k, v in fields.items() if v is not None)
    return f" <Record {attributes}/>\n"


def sleep_records(rng, wake_day, hours):
    """Noche que termina en la mañana de wake_day, en ciclos de fases separados por despertares."""
    weekend = wake_day.weekday() >= 5
    start = wake_day + timedelta(minutes=rng.gauss(30 if weekend else -45, 35))
    asleep = timedelta(hours=hours)
    clock = start
    rows = []
    while asleep > timedelta(0):
        for stage, mean in (("AsleepCore", 50), ("AsleepDeep", 20), ("AsleepREM", 22)):
            length = min(timedelta(minutes=rng.uniform(0.7, 1.3) * mean), asleep)
            if length > timedelta(0):
                rows.append(record(SLEEP, WATCH, clock, clock + length, SLEEP_VALUE + stage))
                clock += length
                asleep -= length
        awake = timedelta(minutes=rng.uniform(1, 6))
        rows.append(record(SLEEP, WATCH, clock, clock + awake, SLEEP_VALUE + "Awake"))
        clock += awake
    in_bed = start - timedelta(minutes=rng.uniform(5, 25))
    rows.append(record(SLEEP, PHONE, in_bed, clock, SLEEP_VALUE + "InBed"))
    return rows


def activity_records(rng, day, steps, watch):
    rows = []
    weights = [weight * rng.uniform(0.5, 1.5) for weight in HOUR_WEIGHTS]
    for hour, weight in zip(HOURS, weights):
        count = round(steps * weight / sum(weights))
        if count == 0:
            continue
        start = day + timedelta(hours=hour, minutes=rng.uniform(0, 20))
        end = start + timedelta(minutes=rng.uniform(10, 35))
        if watch:
            rows.append(record(QUANTITY + "StepCount", WATCH, start, end, count, "count"))
            energy = round(count * 0.045 + rng.uniform(2, 12), 2)
            rows.append(record(QUANTITY + "ActiveEnergyBurned", WATCH, start, end, energy, "kcal"))
        # El iPhone solo cuenta cuando se lleva encima, y no coincide exacto con el Watch.
        if rng.random() < 0.7:
            phone_count = max(1, round(count * rng.uniform(0.8, 1.0)))
            shift = timedelta(minutes=rng.uniform(-3, 3))
            rows.append(
                record(QUANTITY + "StepCount", PHONE, start + shift, end + shift, phone_count, "count")
            )
    return rows


def heart_records(rng, day, resting, hrv):
    noon = day + timedelta(hours=12)
    rows = [record(QUANTITY + "RestingHeartRate", WATCH, day, noon, round(resting), "count/min")]
    for hour in (3, 9, 15, 21):
        at = day + timedelta(hours=hour, minutes=rng.uniform(0, 59))
        value = round(max(10, rng.gauss(hrv, 6)), 1)
        end = at + timedelta(minutes=1)
        rows.append(record(QUANTITY + "HeartRateVariabilitySDNN", WATCH, at, end, value, "ms"))
    # Tipo que el análisis no usa.
    rows.append(record(QUANTITY + "HeartRate", WATCH, noon, noon, round(resting + 20), "count/min"))
    return rows


def make_days(rng):
    rows, atypical_days = [], 0
    for index in range(DAYS):
        day = START + timedelta(days=index)
        watch = index not in NO_WATCH_DAYS
        atypical = watch and rng.random() < ATYPICAL_RATE
        atypical_days += atypical

        sleep = min(10, max(4, rng.gauss(7.6 if day.weekday() >= 5 else 6.9, 0.9)))
        steps = 7500 + STEPS_PER_SLEEP_HOUR * (sleep - 7) + rng.gauss(0, 1500)
        resting, hrv = rng.gauss(60, 1.8), rng.gauss(48, 5)
        if atypical:
            steps, resting, hrv = steps * 0.25, resting + 12, hrv - 20
        steps = max(400, steps)

        if watch:
            rows += sleep_records(rng, day, sleep)
            rows += heart_records(rng, day, resting, hrv)
        rows += activity_records(rng, day, steps, watch)

    rows += rng.sample(rows, round(len(rows) * DUPLICATE_RATE))
    return rows, atypical_days


def main():
    config = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
    rows, atypical_days = make_days(random.Random(config["seed"]))

    SAMPLE.mkdir(parents=True, exist_ok=True)
    # Fecha fija para que el zip sea idéntico en cada corrida.
    info = zipfile.ZipInfo("apple_health_export/export.xml", date_time=(2026, 1, 1, 0, 0, 0))
    info.compress_type = zipfile.ZIP_DEFLATED
    with zipfile.ZipFile(SAMPLE / "export.zip", "w") as archive:
        archive.writestr(info, HEADER + "".join(rows) + "</HealthData>\n")
    print(f"Salud: {len(rows)} registros, {DAYS} días, {atypical_days} atípicos")


if __name__ == "__main__":
    main()
