from __future__ import annotations

import argparse
import csv
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Iterable


SCRIPT_DIR = Path(__file__).resolve().parent
ROOT = SCRIPT_DIR.parent
OUT = ROOT / "anova_podkladova_data"

CANONICAL_METRICS = {
    "Average I_O RPS": ("average_io_rps", "req/s"),
    "DB P99 latency": ("db_p99_latency_ms", "ms"),
    "DB TTFB P99": ("db_ttfb_p99_ms", "ms"),
    "HTTP error rate": ("http_error_rate_pct", "%"),
    "req": ("req_count", "count"),
    "Dropped iterations_s": ("dropped_iterations_per_s", "ops/s"),
}

REQUIRED_FOR_H2_ANOVA = [
    "average_io_rps",
    "db_p99_latency_ms",
    "db_ttfb_p99_ms",
    "http_error_rate_pct",
]


@dataclass(frozen=True)
class SourceKey:
    runtime: str
    target_rps: int
    run: int
    operation: str
    file_name: str


SPECIAL_METRIC_MAP = {
    # These are complete CSV-shaped files with unfinished browser-download names.
    SourceKey("node", 1000, 1, "read", "Nepotvrzeno 113885.crdownload"): (
        "req_count",
        "count",
        "crdownload_rescued",
        "metric inferred from header labels, count values, and measurement diary",
    ),
    SourceKey("node", 1000, 1, "read", "Nepotvrzeno 904456.crdownload"): (
        "average_io_rps",
        "req/s",
        "crdownload_rescued",
        "metric inferred from req/s unit and measurement diary",
    ),
    SourceKey("node", 1000, 1, "read", "Nepotvrzeno 860698.crdownload"): (
        "db_p99_latency_ms",
        "ms",
        "crdownload_rescued",
        "metric inferred from ms unit and diary DB P99 value 3.12",
    ),
    SourceKey("node", 1000, 1, "read", "Nepotvrzeno 334914.crdownload"): (
        "db_ttfb_p99_ms",
        "ms",
        "crdownload_rescued",
        "metric inferred from ms unit and diary DB TTFB P99 value 3.03",
    ),
    SourceKey("node", 1000, 1, "read", "Nepotvrzeno 605495.crdownload"): (
        "http_error_rate_pct",
        "%",
        "crdownload_rescued",
        "metric inferred from percent unit and measurement diary",
    ),
    # This file is named req, but it is a latency time series.
    SourceKey("node", 3000, 1, "write", "req-data-2026-05-14 10_50_01.csv"): (
        "db_p99_latency_ms",
        "ms",
        "mislabeled_csv",
        "file name says req, but values are ms and match diary DB P99 value 23.4",
    ),
}


DIARY_SUPPLEMENTS = [
    {
        "runtime": "bun",
        "target_rps": 3000,
        "run": 3,
        "operation": "read",
        "testid": "bun_read_3000_run3_after_write_3000_170526",
        "metric": "average_io_rps",
        "unit": "req/s",
        "value": 2998.06,
        "source_note": "measurement diary lines 1894-1903; CSV export absent",
    },
    {
        "runtime": "bun",
        "target_rps": 3000,
        "run": 3,
        "operation": "read",
        "testid": "bun_read_3000_run3_after_write_3000_170526",
        "metric": "db_p99_latency_ms",
        "unit": "ms",
        "value": 1.41,
        "source_note": "measurement diary lines 1894-1903; CSV export absent",
    },
    {
        "runtime": "bun",
        "target_rps": 3000,
        "run": 3,
        "operation": "read",
        "testid": "bun_read_3000_run3_after_write_3000_170526",
        "metric": "db_ttfb_p99_ms",
        "unit": "ms",
        "value": 1.33,
        "source_note": "measurement diary lines 1894-1903; CSV export absent",
    },
    {
        "runtime": "bun",
        "target_rps": 3000,
        "run": 3,
        "operation": "read",
        "testid": "bun_read_3000_run3_after_write_3000_170526",
        "metric": "http_error_rate_pct",
        "unit": "%",
        "value": 0.0,
        "source_note": "measurement diary lines 1894-1903; CSV export absent",
    },
    {
        "runtime": "bun",
        "target_rps": 3000,
        "run": 3,
        "operation": "read",
        "testid": "bun_read_3000_run3_after_write_3000_170526",
        "metric": "dropped_iterations_total",
        "unit": "count",
        "value": 0.0,
        "source_note": "measurement diary lines 1894-1903; CSV export absent",
    },
]


def find_h2_official_dir() -> Path:
    h2 = ROOT / "H2"
    for child in h2.iterdir():
        if child.is_dir() and child.name.lower().startswith("ostr"):
            return child
    raise FileNotFoundError("Could not find H2 official test directory")


def rel(path: Path) -> str:
    return path.relative_to(ROOT).as_posix()


def parse_time(value: str) -> str:
    value = value.strip()
    datetime.strptime(value, "%Y-%m-%d %H:%M:%S")
    return value


def parse_numeric(raw: str) -> tuple[float | None, str]:
    text = raw.strip()
    match = re.match(
        r"^(-?\d+(?:[.,]\d+)?)(?:\s*([KMG]))?\s*(req/s|ops/s|ms|%|MiB)?$",
        text,
        re.IGNORECASE,
    )
    if not match:
        return None, "unparsed"

    value = float(match.group(1).replace(",", "."))
    suffix = (match.group(2) or "").upper()
    unit = match.group(3) or "count"

    if unit in {"req/s", "count"}:
        value *= {"K": 1_000, "M": 1_000_000, "G": 1_000_000_000}.get(suffix, 1)

    return value, unit


def read_csv_rows(path: Path) -> list[list[str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        return list(csv.reader(handle))


def read_series(path: Path) -> list[tuple[datetime, float, str]]:
    rows = read_csv_rows(path)
    series: list[tuple[datetime, float, str]] = []

    for row in rows[1:]:
        if len(row) < 2:
            continue
        try:
            timestamp = datetime.strptime(row[0].strip(), "%Y-%m-%d %H:%M:%S")
        except ValueError:
            continue
        value, unit = parse_numeric(row[1])
        if value is None:
            continue
        series.append((timestamp, value, unit))

    return series


def parse_testid(header_value: str) -> str:
    label_match = re.search(r'testid="([^"]+)"', header_value)
    if label_match:
        return label_match.group(1)

    parts = [part.strip() for part in header_value.split("/")]
    if len(parts) >= 3:
        return parts[2]

    return ""


def parse_file_metadata(path: Path, official_dir: Path) -> dict[str, object] | None:
    parts = path.relative_to(official_dir).parts
    if len(parts) < 5:
        return None

    runtime = parts[0].lower()
    target_match = re.search(r"\d+", parts[1])
    run_match = re.search(r"\d+", parts[2])
    operation = parts[3].lower()

    if not target_match or not run_match or operation not in {"read", "write"}:
        return None

    return {
        "runtime": runtime,
        "target_rps": int(target_match.group(0)),
        "run": int(run_match.group(0)),
        "operation": operation,
    }


def metric_from_file_name(path: Path, key: SourceKey) -> tuple[str, str, str, str]:
    if key in SPECIAL_METRIC_MAP:
        return SPECIAL_METRIC_MAP[key]

    original = path.name.split("-data-")[0] if "-data-" in path.name else path.name
    canonical = CANONICAL_METRICS.get(original)
    if canonical:
        return canonical[0], canonical[1], "csv", "metric from file name"

    return original, "", "unknown", "metric could not be mapped"


def summarize_values(rows: list[list[str]]) -> dict[str, object]:
    timestamps: list[str] = []
    values: list[float] = []
    units = Counter()
    bad_rows = 0

    for row in rows[1:]:
        if len(row) < 2:
            if row:
                bad_rows += 1
            continue

        try:
            timestamps.append(parse_time(row[0]))
        except ValueError:
            bad_rows += 1

        value, unit = parse_numeric(row[1])
        if value is None:
            bad_rows += 1
        else:
            values.append(value)
            units[unit] += 1

    return {
        "row_count": len(values),
        "bad_row_count": bad_rows,
        "start_time": min(timestamps) if timestamps else "",
        "end_time": max(timestamps) if timestamps else "",
        "observed_units": "|".join(f"{unit}:{count}" for unit, count in units.most_common()),
        "value_mean": sum(values) / len(values) if values else "",
        "value_min": min(values) if values else "",
        "value_max": max(values) if values else "",
        "value_last": values[-1] if values else "",
    }


def build_manifest() -> list[dict[str, object]]:
    official_dir = find_h2_official_dir()
    manifest: list[dict[str, object]] = []

    paths: Iterable[Path] = list(official_dir.rglob("*.csv")) + list(
        official_dir.rglob("*.crdownload")
    )

    for path in sorted(paths):
        metadata = parse_file_metadata(path, official_dir)
        if not metadata:
            continue

        rows = read_csv_rows(path)
        header_value = rows[0][1] if rows and len(rows[0]) > 1 else ""
        key = SourceKey(
            metadata["runtime"],
            metadata["target_rps"],
            metadata["run"],
            metadata["operation"],
            path.name,
        )
        metric, expected_unit, source_kind, note = metric_from_file_name(path, key)
        summary = summarize_values(rows)

        manifest.append(
            {
                "source_kind": source_kind,
                "source_file": rel(path),
                "runtime": metadata["runtime"],
                "target_rps": metadata["target_rps"],
                "run": metadata["run"],
                "operation": metadata["operation"],
                "testid": parse_testid(header_value),
                "metric": metric,
                "expected_unit": expected_unit,
                "header_series": header_value,
                "row_count": summary["row_count"],
                "bad_row_count": summary["bad_row_count"],
                "start_time": summary["start_time"],
                "end_time": summary["end_time"],
                "observed_units": summary["observed_units"],
                "value_mean": summary["value_mean"],
                "value_min": summary["value_min"],
                "value_max": summary["value_max"],
                "value_last": summary["value_last"],
                "note": note,
            }
        )

    for item in DIARY_SUPPLEMENTS:
        manifest.append(
            {
                "source_kind": "measurement_diary",
                "source_file": "merici_denik_bakalarska_prace.docx",
                "runtime": item["runtime"],
                "target_rps": item["target_rps"],
                "run": item["run"],
                "operation": item["operation"],
                "testid": item["testid"],
                "metric": item["metric"],
                "expected_unit": item["unit"],
                "header_series": "",
                "row_count": 1,
                "bad_row_count": 0,
                "start_time": "",
                "end_time": "",
                "observed_units": f'{item["unit"]}:1',
                "value_mean": item["value"],
                "value_min": item["value"],
                "value_max": item["value"],
                "value_last": item["value"],
                "note": item["source_note"],
            }
        )

    return manifest


def build_coverage(manifest: list[dict[str, object]]) -> list[dict[str, object]]:
    by_run_metric: dict[tuple[str, int, int, str, str], list[dict[str, object]]] = defaultdict(list)

    for row in manifest:
        by_run_metric[
            (
                str(row["runtime"]),
                int(row["target_rps"]),
                int(row["run"]),
                str(row["operation"]),
                str(row["metric"]),
            )
        ].append(row)

    coverage: list[dict[str, object]] = []
    for runtime in ["node", "deno", "bun"]:
        for target_rps in [1000, 2000, 3000]:
            for run in [1, 2, 3]:
                for operation in ["read", "write"]:
                    output: dict[str, object] = {
                        "runtime": runtime,
                        "target_rps": target_rps,
                        "run": run,
                        "operation": operation,
                    }
                    missing: list[str] = []
                    for metric in REQUIRED_FOR_H2_ANOVA:
                        matches = by_run_metric[(runtime, target_rps, run, operation, metric)]
                        if not matches:
                            output[f"{metric}_status"] = "missing"
                            output[f"{metric}_source"] = ""
                            missing.append(metric)
                        elif len(matches) == 1:
                            output[f"{metric}_status"] = "ok"
                            output[f"{metric}_source"] = matches[0]["source_kind"]
                        else:
                            output[f"{metric}_status"] = f"duplicate:{len(matches)}"
                            output[f"{metric}_source"] = "|".join(
                                str(match["source_kind"]) for match in matches
                            )
                    output["anova_required_complete"] = "yes" if not missing else "no"
                    output["missing_required_metrics"] = "|".join(missing)
                    coverage.append(output)

    return coverage


def build_run_metric_table(manifest: list[dict[str, object]]) -> list[dict[str, object]]:
    rows = [
        row
        for row in manifest
        if row["metric"] in REQUIRED_FOR_H2_ANOVA
        or row["metric"] == "dropped_iterations_total"
    ]
    rows.sort(
        key=lambda row: (
            str(row["runtime"]),
            int(row["target_rps"]),
            int(row["run"]),
            str(row["operation"]),
            str(row["metric"]),
            str(row["source_kind"]),
        )
    )
    return rows


def first_time_at_final_plateau(
    series: list[tuple[datetime, float, str]]
) -> tuple[datetime, float]:
    """Return the first timestamp of the final stable value.

    The exported `req` panel is a range/increase query over the 180s measurement
    window. It may briefly overshoot before settling on the final measurement
    count, so the final plateau is safer than the maximum value.
    """

    final_value = series[-1][1]
    first_plateau_index = len(series) - 1

    for index in range(len(series) - 2, -1, -1):
        if abs(series[index][1] - final_value) < 1e-9:
            first_plateau_index = index
        else:
            break

    return series[first_plateau_index][0], final_value


def value_at_or_before(
    series: list[tuple[datetime, float, str]], timestamp: datetime
) -> tuple[datetime, float] | None:
    candidates = [(time_value, value) for time_value, value, _ in series if time_value <= timestamp]
    if candidates:
        return max(candidates, key=lambda item: item[0])

    if series:
        nearest = min(series, key=lambda item: abs(item[0] - timestamp))
        return nearest[0], nearest[1]

    return None


def build_measurement_anova_table(manifest: list[dict[str, object]]) -> list[dict[str, object]]:
    by_run_metric: dict[
        tuple[str, int, int, str, str], list[dict[str, object]]
    ] = defaultdict(list)

    for row in manifest:
        by_run_metric[
            (
                str(row["runtime"]),
                int(row["target_rps"]),
                int(row["run"]),
                str(row["operation"]),
                str(row["metric"]),
            )
        ].append(row)

    output_rows: list[dict[str, object]] = []

    for runtime in ["node", "deno", "bun"]:
        for target_rps in [1000, 2000, 3000]:
            for run in [1, 2, 3]:
                for operation in ["read", "write"]:
                    row_key = (runtime, target_rps, run, operation)
                    output: dict[str, object] = {
                        "runtime": runtime,
                        "target_rps": target_rps,
                        "run": run,
                        "operation": operation,
                        "measurement_duration_s": 180,
                        "measurement_start_time": "",
                        "measurement_end_time": "",
                        "testid": "",
                        "average_io_rps": "",
                        "db_p99_latency_ms": "",
                        "db_ttfb_p99_ms": "",
                        "http_error_rate_pct": "",
                        "req_count_total": "",
                        "value_rule": "",
                        "sources": "",
                        "notes": "",
                    }

                    req_rows = by_run_metric[(*row_key, "req_count")]
                    diary_rows = [
                        metric_row
                        for metric in REQUIRED_FOR_H2_ANOVA
                        for metric_row in by_run_metric[(*row_key, metric)]
                        if metric_row["source_kind"] == "measurement_diary"
                    ]

                    notes: list[str] = []
                    sources: list[str] = []

                    if diary_rows and not req_rows:
                        output["value_rule"] = "measurement_diary_final_values"
                        for metric in REQUIRED_FOR_H2_ANOVA:
                            matches = by_run_metric[(*row_key, metric)]
                            if matches:
                                match = matches[0]
                                output[metric] = match["value_last"]
                                output["testid"] = output["testid"] or match["testid"]
                                sources.append(str(match["source_file"]))
                                notes.append(str(match["note"]))

                        dropped = by_run_metric[(*row_key, "dropped_iterations_total")]
                        if dropped:
                            sources.append(str(dropped[0]["source_file"]))
                            notes.append(str(dropped[0]["note"]))

                        output["sources"] = "|".join(sorted(set(sources)))
                        output["notes"] = "|".join(sorted(set(notes)))
                        output_rows.append(output)
                        continue

                    if not req_rows:
                        output["value_rule"] = "missing_req_count_cannot_locate_measurement_window"
                        output_rows.append(output)
                        continue

                    req_source = req_rows[0]
                    req_series = read_series(ROOT / str(req_source["source_file"]))
                    measurement_end, req_count_total = first_time_at_final_plateau(
                        req_series
                    )
                    measurement_start = measurement_end - timedelta(seconds=180)

                    output["measurement_start_time"] = measurement_start.strftime(
                        "%Y-%m-%d %H:%M:%S"
                    )
                    output["measurement_end_time"] = measurement_end.strftime(
                        "%Y-%m-%d %H:%M:%S"
                    )
                    output["req_count_total"] = req_count_total
                    output["average_io_rps"] = req_count_total / 180
                    output["value_rule"] = (
                        "measurement phase only: final req_count plateau / 180s; "
                        "latency/error sampled at first final req_count plateau timestamp"
                    )
                    output["testid"] = req_source["testid"]
                    sources.append(str(req_source["source_file"]))

                    for metric in [
                        "db_p99_latency_ms",
                        "db_ttfb_p99_ms",
                        "http_error_rate_pct",
                    ]:
                        matches = by_run_metric[(*row_key, metric)]
                        if not matches:
                            notes.append(f"missing {metric}")
                            continue

                        metric_source = matches[0]
                        sources.append(str(metric_source["source_file"]))
                        metric_series = read_series(ROOT / str(metric_source["source_file"]))
                        selected = value_at_or_before(metric_series, measurement_end)
                        if selected:
                            selected_time, selected_value = selected
                            output[metric] = selected_value
                            if selected_time != measurement_end:
                                notes.append(
                                    f"{metric} sampled at {selected_time:%Y-%m-%d %H:%M:%S}"
                                )

                    output["sources"] = "|".join(sorted(set(sources)))
                    output["notes"] = "|".join(sorted(set(notes)))
                    output_rows.append(output)

    return output_rows


def write_csv(path: Path, rows: list[dict[str, object]], fieldnames: list[str] | None = None) -> None:
    if not fieldnames:
        fieldnames = list(rows[0].keys()) if rows else []

    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Normalizuje exporty H2 do measurement-only vstupu ANOVA."
    )
    parser.add_argument(
        "--project-root",
        type=Path,
        default=SCRIPT_DIR.parent,
        help="Kořen projektu obsahující původní složku H2.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=None,
        help="Cílová složka; výchozí je <project-root>/anova_podkladova_data.",
    )
    return parser.parse_args()


def main() -> None:
    global ROOT, OUT
    args = parse_args()
    ROOT = (
        args.project_root
        if args.project_root.is_absolute()
        else Path.cwd() / args.project_root
    )
    OUT = (
        args.output_dir
        if args.output_dir is not None
        else ROOT / "anova_podkladova_data"
    )
    if not OUT.is_absolute():
        OUT = Path.cwd() / OUT
    OUT.mkdir(parents=True, exist_ok=True)
    manifest = build_manifest()
    coverage = build_coverage(manifest)
    run_metric_table = build_run_metric_table(manifest)
    measurement_anova_table = build_measurement_anova_table(manifest)

    manifest_fields = [
        "source_kind",
        "source_file",
        "runtime",
        "target_rps",
        "run",
        "operation",
        "testid",
        "metric",
        "expected_unit",
        "header_series",
        "row_count",
        "bad_row_count",
        "start_time",
        "end_time",
        "observed_units",
        "value_mean",
        "value_min",
        "value_max",
        "value_last",
        "note",
    ]
    write_csv(OUT / "h2_manifest_zdroju.csv", manifest, manifest_fields)
    write_csv(OUT / "h2_pokryti_behu.csv", coverage)
    write_csv(OUT / "h2_behy_metriky_kandidati.csv", run_metric_table, manifest_fields)
    write_csv(OUT / "h2_anova_measurement_only.csv", measurement_anova_table)

    complete = sum(1 for row in coverage if row["anova_required_complete"] == "yes")
    print(f"Manifest rows: {len(manifest)}")
    print(f"H2 runs complete for required ANOVA metrics: {complete}/{len(coverage)}")
    print(f"Written: {OUT / 'h2_manifest_zdroju.csv'}")
    print(f"Written: {OUT / 'h2_pokryti_behu.csv'}")
    print(f"Written: {OUT / 'h2_behy_metriky_kandidati.csv'}")
    print(f"Written: {OUT / 'h2_anova_measurement_only.csv'}")


if __name__ == "__main__":
    main()
