-- Variables que define src/discharges.py: discharges_glob, procedures_glob,
-- max_stay_days, long_stay_days.
-- Solo se leen las columnas que usa el análisis.

CREATE TEMP TABLE raw AS
SELECT
    parse_filename(filename, true)::INTEGER AS year,
    ID AS id,
    CLUES AS hospital,
    left(CLUES, 2) AS state_code,
    DIAS_ESTA::INTEGER AS stay_days,
    CVEEDAD AS age_unit,
    EDAD::INTEGER AS age,
    SEXO AS sex_code,
    TIPSERV AS service_code,
    PROCED AS origin_code,
    VEZ AS visit_code,
    DERHAB AS insurance_code,
    MOTEGRE AS outcome_code,
    month(INGRE::DATE) AS admission_month,
    isodow(INGRE::DATE) AS admission_weekday,
    upper(trim(DIAG_INI)) AS admission_dx,
    upper(trim(AFECPRIN)) AS main_dx
FROM read_csv(
    getvariable('discharges_glob'),
    delim = '|', header = true, all_varchar = true, quote = '', nullstr = 'NULL', filename = true
);

-- Egresos con al menos una cirugía en quirófano. El archivo no trae la fecha de la cirugía.
CREATE TEMP TABLE operated AS
SELECT DISTINCT parse_filename(filename, true)::INTEGER AS year, ID AS id
FROM read_csv(
    getvariable('procedures_glob'),
    delim = '|', header = true, all_varchar = true, quote = '', nullstr = 'NULL', filename = true
)
WHERE TIPO = 'Q' AND QUIROF = '1';

-- Capítulos de la CIE-10.
CREATE MACRO icd_chapter(code) AS CASE
    WHEN code[1] IN ('A', 'B') THEN 'Infectious diseases'
    WHEN code[1] = 'C' OR code[1:3] BETWEEN 'D00' AND 'D48' THEN 'Cancer and other tumors'
    WHEN code[1] = 'D' THEN 'Blood and immune system'
    WHEN code[1] = 'E' THEN 'Endocrine and metabolic'
    WHEN code[1] = 'F' THEN 'Mental health'
    WHEN code[1] = 'G' THEN 'Nervous system'
    WHEN code[1:3] BETWEEN 'H00' AND 'H59' THEN 'Eye'
    WHEN code[1] = 'H' THEN 'Ear'
    WHEN code[1] = 'I' THEN 'Circulatory system'
    WHEN code[1] = 'J' THEN 'Respiratory system'
    WHEN code[1] = 'K' THEN 'Digestive system'
    WHEN code[1] = 'L' THEN 'Skin'
    WHEN code[1] = 'M' THEN 'Musculoskeletal'
    WHEN code[1] = 'N' THEN 'Kidney, urinary and genital'
    WHEN code[1] = 'O' THEN 'Pregnancy and childbirth'
    WHEN code[1] = 'P' THEN 'Newborn conditions'
    WHEN code[1] = 'Q' THEN 'Congenital conditions'
    WHEN code[1] = 'R' THEN 'Symptoms and abnormal findings'
    WHEN code[1] IN ('S', 'T') THEN 'Injuries and poisoning'
    WHEN code[1] IN ('V', 'W', 'X', 'Y') THEN 'External causes'
    WHEN code[1] = 'Z' THEN 'Health services and checkups'
    WHEN code[1] = 'U' THEN 'Special codes (includes COVID-19)'
END;

CREATE TABLE discharges AS
SELECT
    year,
    hospital,  -- solo para comparar; nunca se publica
    state_code,
    -- Quién administra el hospital, según la clave de institución dentro de la CLUES.
    CASE
        WHEN hospital[3:5] IN ('IMB', 'IMO') THEN 'IMSS-Bienestar'
        WHEN hospital[3:5] = 'SSA' THEN 'Ministry of Health (federal and state)'
        ELSE 'Other state and municipal'
    END AS institution,
    stay_days,
    stay_days > getvariable('long_stay_days') AS long_stay,
    -- Las edades en horas, días o meses son menores de un año.
    CASE WHEN age_unit = '5' THEN age WHEN age_unit IN ('2', '3', '4') THEN 0 END AS age_years,
    CASE sex_code WHEN '1' THEN 'Men' WHEN '2' THEN 'Women' END AS sex,
    service_code = '2' AS short_stay_service,
    origin_code,
    visit_code,
    insurance_code,
    outcome_code = '5' AS died,
    outcome_code = '4' AS transferred,
    admission_month,
    admission_weekday,
    admission_dx,
    icd_chapter(admission_dx) AS admission_chapter,
    main_dx[1:3] AS main_dx3,
    icd_chapter(main_dx) AS main_chapter,
    operated.id IS NOT NULL AS operated
FROM raw
LEFT JOIN operated USING (year, id)
WHERE stay_days BETWEEN 0 AND getvariable('max_stay_days')
-- Orden fijo: el JOIN no lo conserva, y el modelo depende de él para desempatar.
ORDER BY year, id::INTEGER;

-- Población del modelo: adultos en hospitalización normal, sin embarazo o parto,
-- condiciones de recién nacido ni ingresos administrativos.
CREATE VIEW adult_inpatients AS
SELECT *
FROM discharges
WHERE NOT short_stay_service
  AND age_years >= 18
  AND admission_dx[1] NOT IN ('O', 'P', 'Z');

CREATE VIEW quality AS
WITH source AS (
    SELECT
        year,
        count(*) AS raw_rows,
        count(*) FILTER (stay_days NOT BETWEEN 0 AND getvariable('max_stay_days')) AS extreme_stays
    FROM raw
    GROUP BY year
),
clean AS (
    SELECT
        year,
        count(*) AS discharges,
        100 * avg((age_years IS NULL)::INTEGER) AS missing_age_pct,
        100 * avg((sex IS NULL)::INTEGER) AS missing_sex_pct,
        count(*) FILTER (main_chapter IS NULL) AS unknown_chapter,
        100 * avg((admission_dx[1] = 'O')::INTEGER) AS pregnancy_pct,
        100 * avg(short_stay_service::INTEGER) AS short_service_pct
    FROM discharges
    GROUP BY year
),
adults AS (
    SELECT year, count(*) AS model_rows, 100 * avg(long_stay::INTEGER) AS long_stay_pct
    FROM adult_inpatients
    GROUP BY year
)
SELECT * FROM source JOIN clean USING (year) JOIN adults USING (year);
