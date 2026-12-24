"""Builds reachpilot/postcodes.txt.gz from the open postal code files of GeoNames (www.geonames.org, CC BY 4.0).

    .venv/bin/python scripts/make_postcodes.py

One line per postal code: country;code;lat;lon;names. It tells how far away a company is without asking any server."""

import csv
import gzip
import io
import zipfile
from pathlib import Path

import httpx

TARGET = Path(__file__).resolve().parents[1] / "reachpilot" / "postcodes.txt.gz"


def rows(country: str) -> list[list[str]]:
    data = httpx.get(f"https://download.geonames.org/export/zip/{country}.zip", timeout=60).raise_for_status().content
    text = zipfile.ZipFile(io.BytesIO(data)).read(f"{country}.txt").decode("utf-8")
    return list(csv.reader(io.StringIO(text), delimiter="\t", quoting=csv.QUOTE_NONE))


def main() -> None:
    codes: dict[tuple[str, str], tuple[list[float], list[float], list[str]]] = {}
    for country in ("DE", "AT", "CH"):
        for r in rows(country):
            lat, lon, names = codes.setdefault((country, r[1]), ([], [], []))
            lat.append(float(r[9]))
            lon.append(float(r[10]))
            if r[2] not in names and not r[2][-1:].isdigit():  # "Aarau 1" is a post office
                names.append(r[2].replace(";", ",").replace("|", " "))
    lines = ["# postal codes with positions: www.geonames.org, CC BY 4.0"]
    for (country, code), (lat, lon, names) in sorted(codes.items()):
        lines.append(f"{country};{code};{sum(lat) / len(lat):.3f};{sum(lon) / len(lon):.3f};{'|'.join(names)}")
    with gzip.GzipFile(TARGET, "wb", mtime=0) as f:  # the same data gives the same file
        f.write("\n".join(lines).encode("utf-8"))
    print(f"{len(codes)} postal codes, {TARGET.stat().st_size / 1000:.0f} kB")


if __name__ == "__main__":
    main()
