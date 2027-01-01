#   python examples/csv_summary.py sales.csv
#   python examples/csv_summary.py --web
#   python examples/csv_summary.py --api

import csv
import statistics
from pathlib import Path
from typing import Annotated, Any

from anyface import anyface


@anyface
def summarize_csv(
    file: Annotated[Path, "A CSV file with a header row."],
    delimiter: Annotated[str, "Column separator."] = ",",
) -> dict[str, Any]:
    with file.open(newline="", encoding="utf-8-sig") as handle:
        rows = list(csv.DictReader(handle, delimiter=delimiter))

    columns = {}
    for column in rows[0].keys() if rows else []:
        parsed = [to_number(row[column]) for row in rows]
        numbers = [number for number in parsed if number is not None]
        if numbers and len(numbers) == len(rows):
            columns[column] = {
                "min": min(numbers),
                "max": max(numbers),
                "mean": round(statistics.fmean(numbers), 3),
            }
        else:
            columns[column] = {"distinct values": len({row[column] for row in rows})}

    return {"rows": len(rows), "columns": columns}


def to_number(text: str) -> float | None:
    try:
        return float(text)
    except ValueError:
        return None


if __name__ == "__main__":
    anyface.run()
