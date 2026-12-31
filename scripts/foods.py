"""Builds app/foods.csv.gz from the official German nutrient database (BLS 4.0, CC BY 4.0).

Download the archive from https://blsdb.de/download, unpack it, then:
  uv run --with openpyxl scripts/foods.py path/to/BLS_4_0_Daten_2025_DE.xlsx
"""

from __future__ import annotations

import csv
import gzip
import io
import sys
from pathlib import Path

from openpyxl import load_workbook

# Our key: BLS code and factor to our unit (the BLS lists vitamin B6 in micrograms)
SOURCE = {
    "kcal": ("ENERCC", 1),
    "protein": ("PROT625", 1),
    "carbs": ("CHO", 1),
    "sugar": ("SUGAR", 1),
    "fat": ("FAT", 1),
    "sat_fat": ("FASAT", 1),
    "fiber": ("FIBT", 1),
    "salt": ("NACL", 1),
    "omega3": ("FAPUN3", 1),
    "vit_a": ("VITAA", 1),
    "vit_b1": ("THIA", 1),
    "vit_b2": ("RIBF", 1),
    "vit_b6": ("VITB6", 0.001),
    "vit_b12": ("VITB12", 1),
    "vit_c": ("VITC", 1),
    "vit_d": ("VITD", 1),
    "vit_e": ("VITE", 1),
    "vit_k": ("VITK", 1),
    "folate": ("FOL", 1),
    "calcium": ("CA", 1),
    "iron": ("FE", 1),
    "magnesium": ("MG", 1),
    "potassium": ("K", 1),
    "zinc": ("ZN", 1),
    "iodine": ("ID", 1),
}
TARGET = Path(__file__).resolve().parent.parent / "app" / "foods.csv.gz"


def main(path: str) -> None:
    rows = load_workbook(path, read_only=True).worksheets[0].iter_rows(values_only=True)
    head = [str(h) for h in next(rows)]
    column = {}
    for key, (code, factor) in SOURCE.items():
        [index] = [i for i, h in enumerate(head) if h.startswith(code + " ") and "/100g]" in h]
        print(f"{key:10} {head[index]} x {factor}")
        column[key] = index, factor
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(["code", "name", *SOURCE])
    count = 0
    for row in rows:
        if not row[0] or not row[1]:
            continue
        values = []
        for index, factor in column.values():
            value = row[index]
            # Empty: not known. That is different from zero, the app keeps the estimate then.
            values.append(f"{value * factor:.4g}" if isinstance(value, int | float) else "")
        writer.writerow([row[0], " ".join(str(row[1]).split()), *values])
        count += 1
    # mtime=0: the same input gives the same file
    TARGET.write_bytes(gzip.compress(out.getvalue().encode(), 9, mtime=0))
    print(count, "foods,", TARGET.stat().st_size // 1024, "kB")


if __name__ == "__main__":
    main(sys.argv[1])
