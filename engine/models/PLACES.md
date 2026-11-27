# Offline place names

`places.tsv.gz` lists every populated place of 1,000 or more people with its first-level region and country. Stillroom uses it on this PC to name where a photo was taken. No location is sent anywhere.

Data: [GeoNames](https://www.geonames.org/) `cities1000`, `admin1CodesASCII` and `countryInfo`, licensed under [Creative Commons Attribution 4.0](https://creativecommons.org/licenses/by/4.0/). The extract was prepared on 27 November 2026 with `scripts/prepare-places.py`, which keeps the name, region, country, coordinates (rounded to four decimals) and population.
