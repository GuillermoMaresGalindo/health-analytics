-- Resúmenes descriptivos a partir de `discharges` y `adult_inpatients` (sql/clean.sql).
-- La variable min_group quita los grupos demasiado chicos para publicarse.
-- La estancia se mide solo en hospitalización normal: en corta estancia siempre es de 0 días.

CREATE MACRO age_group(age) AS CASE
    WHEN age < 1 THEN 'Under 1'
    WHEN age < 18 THEN '1-17'
    WHEN age < 30 THEN '18-29'
    WHEN age < 45 THEN '30-44'
    WHEN age < 60 THEN '45-59'
    WHEN age < 75 THEN '60-74'
    WHEN age >= 75 THEN '75+'
END;

-- same_mix_pct es la tasa de estancias largas si cada año tuviera la mezcla de diagnósticos del
-- primero. Sin ella, tener menos partos parece un aumento de las estancias.
CREATE VIEW by_year AS
WITH chapter_rates AS (
    SELECT
        year,
        main_chapter,
        avg(long_stay::INTEGER) AS rate,
        first_value(count(*)) OVER (PARTITION BY main_chapter ORDER BY year) AS first_year_rows
    FROM discharges
    WHERE NOT short_stay_service
    GROUP BY year, main_chapter
),
same_mix AS (
    SELECT year, 100 * sum(rate * first_year_rows) / sum(first_year_rows) AS same_mix_pct
    FROM chapter_rates
    GROUP BY year
)
SELECT
    year,
    count(*) AS discharges,
    100 * avg(short_stay_service::INTEGER) AS short_service_pct,
    median(stay_days) FILTER (NOT short_stay_service) AS median_days,
    avg(stay_days) FILTER (NOT short_stay_service) AS mean_days,
    100 * avg(long_stay::INTEGER) FILTER (NOT short_stay_service) AS long_stay_pct,
    any_value(same_mix_pct) AS same_mix_pct,
    100 * sum(stay_days) FILTER (long_stay AND NOT short_stay_service)
        / sum(stay_days) FILTER (NOT short_stay_service) AS long_stay_days_pct,
    100 * avg(died::INTEGER) AS died_pct
FROM discharges
JOIN same_mix USING (year)
GROUP BY year
ORDER BY year;

-- stays_pct y bed_days_pct comparan quién ingresa con quién ocupa las camas. Solo cuentan la
-- hospitalización normal, así que stays_pct no es igual a share_pct (todos los egresos).
CREATE VIEW by_chapter AS
SELECT
    year,
    main_chapter AS chapter,
    count(*) AS discharges,
    100 * count(*) / sum(count(*)) OVER (PARTITION BY year) AS share_pct,
    median(stay_days) FILTER (NOT short_stay_service) AS median_days,
    avg(stay_days) FILTER (NOT short_stay_service) AS mean_days,
    100 * avg(long_stay::INTEGER) FILTER (NOT short_stay_service) AS long_stay_pct,
    100 * count(*) FILTER (NOT short_stay_service)
        / sum(count(*) FILTER (NOT short_stay_service)) OVER (PARTITION BY year) AS stays_pct,
    100 * sum(stay_days) FILTER (NOT short_stay_service)
        / sum(sum(stay_days) FILTER (NOT short_stay_service)) OVER (PARTITION BY year) AS bed_days_pct
FROM discharges
GROUP BY year, main_chapter
HAVING count(*) FILTER (NOT short_stay_service) >= getvariable('min_group')
ORDER BY year, discharges DESC, chapter;

-- Sin embarazo ni parto, para que hombres y mujeres sean comparables.
CREATE VIEW by_age_sex AS
SELECT
    year,
    age_group(age_years) AS age_group,
    sex,
    count(*) AS discharges,
    100 * avg(long_stay::INTEGER) AS long_stay_pct
FROM discharges
WHERE NOT short_stay_service
  AND age_years IS NOT NULL
  AND sex IS NOT NULL
  AND main_chapter <> 'Pregnancy and childbirth'
GROUP BY year, age_group(age_years), sex
HAVING count(*) >= getvariable('min_group')
ORDER BY year, min(age_years), sex;

-- Estandarización indirecta: cada egreso aporta la tasa nacional de su grupo (año, capítulo,
-- edad y sexo). Si un estado tiene más estancias largas que esa suma, no se explica por el
-- tipo de pacientes que registra. El valor ajustado es observado / esperado por la tasa nacional.
CREATE VIEW by_state AS
WITH expected AS (
    SELECT
        state_code,
        long_stay::INTEGER AS is_long,
        avg(long_stay::INTEGER) OVER (
            PARTITION BY year, admission_chapter, age_group(age_years), sex
        ) AS expected,
        avg(long_stay::INTEGER) OVER () AS national
    FROM adult_inpatients
)
SELECT
    state_code,
    count(*) AS discharges,
    100 * avg(is_long) AS long_stay_pct,
    100 * sum(is_long) / sum(expected) * any_value(national) AS adjusted_pct
FROM expected
GROUP BY state_code
HAVING count(*) >= getvariable('min_group')
ORDER BY adjusted_pct DESC, state_code;
