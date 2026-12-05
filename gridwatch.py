"""GridWatch India: audited WDI extract, transform, store and report."""
from __future__ import annotations
import argparse
import csv
import io
import json
import sqlite3
import sys
from datetime import date, datetime, timezone
from html import escape
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen

COUNTRY = "IND"
FIRST, LAST = 2000, 2023
SERIES = {
    "EG.ELC.ACCS.ZS": ("national", "National", "#818cf8"),
    "EG.ELC.ACCS.RU.ZS": ("rural", "Rural", "#2dd4bf"),
    "EG.ELC.ACCS.UR.ZS": ("urban", "Urban", "#fbbf24"),
}
ROOT = Path(__file__).resolve().parent
FIELDS = ["year", "national_pct", "rural_pct", "urban_pct", "urban_minus_rural_pp"]


def source_url(code):
    if code not in SERIES:
        raise ValueError("Unknown indicator")
    params = urlencode({"date": f"{FIRST}:{LAST}", "format": "json", "per_page": 100})
    return f"https://api.worldbank.org/v2/country/{COUNTRY}/indicator/{code}?{params}"


def normalize_payload(code, payload):
    """Reject pagination, duplicate years, and wrong geography/indicator."""
    if not isinstance(payload, list) or len(payload) != 2:
        raise ValueError(f"{code}: unexpected response envelope")
    metadata, records = payload
    if (
        not isinstance(metadata, dict)
        or metadata.get("pages") != 1
        or str(metadata.get("sourceid")) != "2"
        or not isinstance(records, list)
        or metadata.get("total") != len(records)
    ):
        raise ValueError(f"{code}: expected a complete single WDI page")
    values = {}
    for row in records:
        if (
            not isinstance(row, dict)
            or row.get("countryiso3code") != COUNTRY
            or not isinstance(row.get("indicator"), dict)
            or row["indicator"].get("id") != code
        ):
            raise ValueError(f"{code}: unexpected series or country")
        year = row.get("date")
        if year in values:
            raise ValueError(f"{code}: duplicate year {year}")
        if "value" not in row:
            raise ValueError(f"{code}: missing value field for {year}")
        values[year] = row["value"]
    return {"url": source_url(code), "last_updated": metadata.get("lastupdated"), "values": values}


def fetch_snapshot():
    normalized = {}
    for code in SERIES:
        # The requested 24 annual rows fit within the single-page bound.
        with urlopen(source_url(code), timeout=15) as response:
            normalized[code] = normalize_payload(code, json.load(response))
    return {
        "source": "World Bank World Development Indicators (source 2)",
        "retrieved_date_utc": datetime.now(timezone.utc).date().isoformat(),
        "country": COUNTRY,
        "series": normalized,
    }


def validate_snapshot(snapshot):
    if not isinstance(snapshot, dict) or snapshot.get("country") != COUNTRY:
        raise ValueError("Unexpected snapshot geography")
    try:
        date.fromisoformat(snapshot["retrieved_date_utc"])
    except (ValueError, KeyError, TypeError) as exc:
        raise ValueError("Invalid snapshot retrieval date") from exc
    series = snapshot.get("series")
    if not isinstance(series, dict) or set(series) != set(SERIES):
        raise ValueError("Unexpected series set")
    expected_years = {str(year) for year in range(FIRST, LAST + 1)}
    normalized, misses = {}, {}
    for code, (key, _, _) in SERIES.items():
        data = series[code]
        if not isinstance(data, dict) or data.get("url") != source_url(code):
            raise ValueError(f"{code}: source URL mismatch")
        try:
            date.fromisoformat(data["last_updated"])
        except (ValueError, KeyError, TypeError) as exc:
            raise ValueError(f"{code}: invalid upstream update date") from exc
        values = data.get("values")
        if not isinstance(values, dict) or set(values) != expected_years:
            raise ValueError(f"{code}: year coverage changed")
        normalized[key], misses[key] = {}, 0
        for year, value in values.items():
            if value is None:
                misses[key] += 1
            elif type(value) not in (int, float) or not 0 <= value <= 100:
                raise ValueError(f"{code}: invalid percent in {year}")
            normalized[key][int(year)] = value
        if misses[key] == len(expected_years):
            raise ValueError(f"{code}: entire series is missing")
    rows = []
    for year in range(FIRST, LAST + 1):
        n, r, u = (normalized[k][year] for k in ("national", "rural", "urban"))
        rows.append((year, n, r, u, None if r is None or u is None else round(u - r, 8)))
    return rows, misses


def store_rows(db, rows):
    db.execute("""CREATE TABLE IF NOT EXISTS electricity (
        year INTEGER PRIMARY KEY,
        national_pct REAL CHECK(national_pct BETWEEN 0 AND 100),
        rural_pct REAL CHECK(rural_pct BETWEEN 0 AND 100),
        urban_pct REAL CHECK(urban_pct BETWEEN 0 AND 100),
        urban_minus_rural_pp REAL CHECK(urban_minus_rural_pp BETWEEN -100 AND 100)
    )""")
    with db:
        db.execute("DELETE FROM electricity")
        db.executemany("INSERT INTO electricity VALUES (?, ?, ?, ?, ?)", rows)
    return db.execute("SELECT * FROM electricity ORDER BY year").fetchall()


def csv_report(rows):
    out = io.StringIO(newline="")
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(FIELDS)
    writer.writerows(rows)
    return out.getvalue()


def chart(rows):
    def x(year):
        return 62 + (year - FIRST) * 710 / (LAST - FIRST)
    def y(pct):
        return 270 - pct * 2.34
    guides = []
    for pct in (0, 25, 50, 75, 100):
        p = y(pct)
        guides.append(f'<line x1="62" y1="{p}" x2="772" y2="{p}"/><text x="52" y="{p+4}" text-anchor="end">{pct}%</text>')
    for yr in (2000, 2005, 2010, 2015, 2020, 2023):
        guides.append(f'<text x="{x(yr):.1f}" y="299" text-anchor="middle">{yr}</text>')
    paths = []
    for index, (_, label, color) in enumerate(SERIES.values(), 1):
        commands, previous = [], False
        for row in rows:
            val = row[index]
            if val is None:
                previous = False
                continue
            commands.append(f'{"L" if previous else "M"}{x(row[0]):.1f},{y(val):.1f}')
            paths.append(f'<circle cx="{x(row[0]):.1f}" cy="{y(val):.1f}" r="2.6" fill="{color}"/>')
            previous = True
        paths.append(f'<path aria-label="{label}" fill="none" stroke="{color}" stroke-width="2.7" d="{" ".join(commands)}"/>')
    return (
        '<svg role="img" aria-label="National, rural and urban electricity access by year, from zero to one hundred percent" '
        'viewBox="0 0 815 310"><g class="guides">' + "".join(guides) + "</g>" + "".join(paths) + "</svg>"
    )


def render(rows, snapshot, misses):
    complete = [r for r in rows if r[4] is not None]
    def number(n, suffix=""):
        return "Not reported" if n is None else f"{n:.1f}{suffix}"
    if complete:
        first, last = complete[0], complete[-1]
        delta = last[4] - first[4]
        note = (
            f"Urban minus rural access was {number(first[4], ' pp')} in {first[0]} "
            f"and {number(last[4], ' pp')} in {last[0]} ({delta:+.1f} percentage points)."
        )
    else:
        first = last = (None,) * 5
        note = "No year had both rural and urban observations."
    legend = "".join(f'<span><i style="background:{c}"></i>{label}</span>' for _, label, c in SERIES.values())
    table = "".join(
        f"<tr><th scope='row'>{row[0]}</th>" + "".join(f"<td>{number(n)}</td>" for n in row[1:]) + "</tr>"
        for row in reversed(rows)
    )
    provenance = "".join(
        f'<li><a href="{escape(d["url"], quote=True)}">{escape(SERIES[k][1])} series</a> · upstream update {escape(d["last_updated"])} · {misses[SERIES[k][0]]} missing observations</li>'
        for k, d in snapshot["series"].items()
    )
    return f"""<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>GridWatch India | Electricity access</title>
<style>
:root{{color-scheme:dark;font:16px/1.6 system-ui;color:#eef2ff;background:#0a1120}}*{{box-sizing:border-box}}
body{{margin:0;padding:clamp(16px,4vw,52px)}}main{{max-width:1040px;margin:auto}}header{{padding:25px 0}}
h1{{font-size:clamp(42px,8vw,84px);line-height:1;margin:.2em 0;letter-spacing:-.06em}}h2{{margin:0;letter-spacing:-.035em}}
small,.muted{{color:#b0bed8}}.eyebrow{{font-weight:750;letter-spacing:.11em;color:#5eead4;text-transform:uppercase}}
.hero{{max-width:700px;font-size:1.2rem}}.cards{{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px}}
article,section{{margin:14px 0;padding:clamp(14px,3vw,26px);background:#111c31;border:1px solid #273954;border-radius:15px}}
article strong{{display:block;font-size:clamp(20px,4vw,40px);line-height:1.35}}a{{color:#87f2e3;text-underline-offset:3px}}
svg{{display:block;width:100%;height:auto}}.guides line{{stroke:#364767;stroke-dasharray:4 4}}.guides text{{fill:#b0bed8;font-size:12px}}
.legend{{display:flex;flex-wrap:wrap;gap:18px;margin:10px 0}}i{{display:inline-block;width:.7em;height:.7em;border-radius:100%;margin-right:.35em}}
.scroll{{overflow:auto}}table{{border-collapse:collapse;width:100%;text-align:right}}td,th{{padding:8px;border-bottom:1px solid #273954}}
th:first-child{{text-align:left}}caption{{text-align:left;color:#b0bed8}}summary{{cursor:pointer;font-weight:700}}
footer{{color:#b0bed8;padding:10px 0}}li{{overflow-wrap:anywhere}}
</style>
<main><header><p class="eyebrow">World Development Indicators · India · {FIRST} to {LAST}</p><h1>GridWatch India</h1>
<p class="hero">How did the country's rural and urban electricity access change? An auditable snapshot of official annual estimates.</p></header>
<div class="cards"><article><small>Rural · {last[0] or 'n/a'}</small><strong>{number(last[2], '%')}</strong></article>
<article><small>Urban · {last[0] or 'n/a'}</small><strong>{number(last[3], '%')}</strong></article>
<article><small>Urban − rural gap</small><strong>{number(last[4], ' pp')}</strong></article></div>
<section><h2>Electricity access over time</h2><p class="muted">{note}</p><div class="legend">{legend}</div>{chart(rows)}
<p class="muted">Percent of the relevant population. The gap is a difference in percentage points. Missing points are not interpolated. These estimates measure access, not reliability or hours of service.</p></section>
<section><h2>Download and inspect the data</h2><p><a href="electricity.csv" download>Download processed CSV</a></p>
<details><summary>View all observations</summary><div class="scroll"><table><caption>All access values are percentages; the gap is in percentage points.</caption>
<thead><tr><th scope="col">Year</th><th scope="col">National</th><th scope="col">Rural</th><th scope="col">Urban</th><th scope="col">Gap</th></tr></thead>
<tbody>{table}</tbody></table></div></details></section>
<section><h2>Where the data came from</h2><p class="muted">World Bank WDI snapshot retrieved {escape(snapshot['retrieved_date_utc'])} UTC. Values are published estimates and may be revised.</p><ul>{provenance}</ul>
<p class="muted"><a href="https://www.worldbank.org/ext/en/legal/terms-conditions/datasets">World Bank dataset terms</a>. Independently assembled; no World Bank endorsement implied.</p></section>
<footer>GridWatch India · reproducible public-data engineering demo</footer></main></html>
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", type=Path, default=ROOT / "data" / "worldbank-india.json")
    parser.add_argument("--out", type=Path, default=ROOT / "build")
    parser.add_argument("--refresh", action="store_true", help="Query the World Bank instead of reading the committed snapshot")
    args = parser.parse_args()
    try:
        incoming = fetch_snapshot() if args.refresh else json.loads(args.snapshot.read_text(encoding="utf-8"))
        rows, counts = validate_snapshot(incoming)
        args.out.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(args.out / "electricity.sqlite") as db:
            exported = store_rows(db, rows)
        (args.out / "electricity.csv").write_text(csv_report(exported), encoding="utf-8")
        (args.out / "index.html").write_text(render(exported, incoming, counts), encoding="utf-8")
        if args.refresh:
            (args.out / "refreshed-snapshot.json").write_text(json.dumps(incoming, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print(json.dumps({"country": COUNTRY, "rows": len(exported), "missing": counts, "mode": "api" if args.refresh else "snapshot"}, sort_keys=True))
    except (OSError, ValueError, sqlite3.Error) as err:
        print(f"GridWatch: {err}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
