"""Build engine/models/places.tsv.gz, Stillroom's offline place-name gazetteer.

Source: GeoNames (https://www.geonames.org), licensed CC BY 4.0. The output keeps
every populated place of 1,000+ people (except districts within a town) with its region and country name:

    name <TAB> region <TAB> country <TAB> country code <TAB> lat <TAB> lon <TAB> population

Usage: python scripts/prepare-places.py [download-cache-folder]
"""

import csv
import gzip
import io
import sys
import urllib.request
import zipfile
from pathlib import Path

BASE = "https://download.geonames.org/export/dump/"
project = Path(__file__).resolve().parents[1]
cache = Path(sys.argv[1]) if len(sys.argv) > 1 else project / ".build" / "geonames"
cache.mkdir(parents=True, exist_ok=True)


def fetch(name):
    target = cache / name
    if not target.exists():
        request = urllib.request.Request(BASE + name, headers={"User-Agent": "stillroom-build"})
        with urllib.request.urlopen(request, timeout=120) as response:
            target.write_bytes(response.read())
    return target


countries = {}
for line in fetch("countryInfo.txt").read_text(encoding="utf8").splitlines():
    if line and not line.startswith("#"):
        cols = line.split("\t")
        countries[cols[0]] = cols[4]

regions = {}
for line in fetch("admin1CodesASCII.txt").read_text(encoding="utf8").splitlines():
    code, name, *_ = line.split("\t")
    regions[code] = name

rows = []
with zipfile.ZipFile(fetch("cities1000.zip")) as archive:
    with archive.open("cities1000.txt") as raw:
        for line in io.TextIOWrapper(raw, encoding="utf8"):
            cols = line.rstrip("\n").split("\t")
            name, lat, lon, country, admin1, population = (
                cols[1],
                cols[4],
                cols[5],
                cols[8],
                cols[10],
                cols[14],
            )
            # Skip districts within a town (PPLX), so a photo in central Lisbon is labelled Lisbon.
            if cols[7] in ("PPLX", "PPLH", "PPLQ", "PPLW"):
                continue
            rows.append(
                (
                    name,
                    regions.get(f"{country}.{admin1}", ""),
                    countries.get(country, country),
                    country,
                    f"{float(lat):.4f}",
                    f"{float(lon):.4f}",
                    population or "0",
                )
            )

rows.sort(key=lambda row: (row[3], row[0]))
output = project / "engine" / "models" / "places.tsv.gz"
with gzip.open(output, "wt", encoding="utf8", newline="", compresslevel=9) as stream:
    writer = csv.writer(
        stream, delimiter="\t", lineterminator="\n", quoting=csv.QUOTE_NONE, escapechar="\\"
    )
    writer.writerows(rows)
print(f"{len(rows)} places -> {output} ({output.stat().st_size / 1e6:.1f} MB)")
