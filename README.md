# GridWatch India

**How did rural and urban electricity access change in India?** A reproducible data pipeline and small visual report for students, policymakers, and analysts who need a source-linked starting point. The focus is data quality and reproducibility, not a model or forecast.

- Extracts national, rural, and urban annual electricity-access estimates from the World Bank Indicators API.
- Validates source, country, measure, year coverage, percentages, duplicates, and missing values before writing reports.
- Materializes a SQLite table, CSV, and responsive HTML/SVG report. No dependencies beyond Python 3.11+.

![GridWatch India electricity access chart](docs/electricity-access.svg)

## Run locally

    python gridwatch.py
    python -m unittest -v
    python -m http.server 8000 --bind 127.0.0.1 --directory build

Open http://127.0.0.1:8000. The default run is offline and uses the snapshot committed with this repository. Outputs are build/index.html, build/electricity.csv and build/electricity.sqlite. The report is also included in this repository under docs/ for static hosting; this repository does not claim to deploy or host a live service.

To extract fresh estimates for the fixed 2000–2023 window without overwriting the committed snapshot:

    python gridwatch.py --refresh --out build/refreshed

The refresh contacts the World Bank read-only, validates the complete response, and writes build/refreshed/refreshed-snapshot.json alongside new outputs. Compare it to the committed snapshot before choosing to update; historical estimates can change.

## Architecture and methodology

1. World Bank Indicators API v2, country IND, WDI source 2 and three series, 2000–2023 inclusive.
2. Validate and align the input by calendar year. Preserve reported nulls. Reject incomplete year coverage, duplicate years and out-of-range percentages.
3. Calculate urban minus rural access in percentage points only when both inputs exist. Store and query the normalized series in SQLite.
4. Render a zero-to-100% chart, accessible data table, source metadata, and downloadable CSV. Tests check input validation, safe null handling, SQLite rollback/idempotence and report output.

In the committed snapshot the urban–rural gap is 40.2 percentage points in 2000 and 0.8 in 2023. These are source estimates of electricity access, not a measure of reliability, affordability, or daily availability. Country-level values hide local variation and are not evidence of policy causation.

## Data provenance and terms

Source: World Bank, [World Development Indicators](https://databank.worldbank.org/source/world-development-indicators), [national access](https://data.worldbank.org/indicator/EG.ELC.ACCS.ZS?locations=IN), [rural access](https://data.worldbank.org/indicator/EG.ELC.ACCS.RU.ZS?locations=IN), and [urban access](https://data.worldbank.org/indicator/EG.ELC.ACCS.UR.ZS?locations=IN). The three indicator pages attribute the observations to the World Bank's SDG 7.1.1 Electrification Dataset (ESMAP). The snapshot records exact request URLs, retrieval date and upstream update dates. India-only selection, year alignment, CSV/SQLite formatting and gap calculations are modifications by this project. See the [World Bank dataset terms](https://www.worldbank.org/ext/en/legal/terms-conditions/datasets): the default is [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) subject to the additional terms and dataset-specific exceptions. No endorsement implied. Source code was created with AI assistance and is separate from the data attribution.
