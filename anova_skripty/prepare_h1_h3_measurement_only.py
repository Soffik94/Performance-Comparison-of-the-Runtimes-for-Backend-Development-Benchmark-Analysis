from __future__ import annotations

import argparse
import csv
import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Iterable


SCRIPT_DIR = Path(__file__).resolve().parent
ROOT = SCRIPT_DIR.parent
OUT = ROOT / "anova_podkladova_data"
PLATEAU_POINTS = 8


@dataclass(frozen=True)
class SeriesFile:
    path: Path
    metric: str
    runtime: str
    target_rps: int
    run: int
    scenario: str
    source_kind: str = "csv"
    note: str = ""


H3_SPECIAL_MAP = {
    ("bun", 4000, 2, "4.csv"): ("App server RAM used", "mislabeled_csv"),
    ("bun", 4000, 3, "4.csv"): ("App server RAM used", "mislabeled_csv"),
    ("bun", 8000, 2, "4.csv"): ("App server CPU usage", "mislabeled_csv"),
    ("deno", 6000, 2, "4.csv"): ("HTTP error rate", "mislabeled_csv"),
}


def rel(path: Path) -> str:
    return path.relative_to(ROOT).as_posix()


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


def read_rows(path: Path) -> list[list[str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        return list(csv.reader(handle))


def read_series(path: Path) -> list[tuple[datetime, float, str]]:
    rows = read_rows(path)
    series: list[tuple[datetime, float, str]] = []

    for row in rows[1:]:
        if len(row) < 2:
            continue
        try:
            timestamp = datetime.strptime(row[0].strip(), "%Y-%m-%d %H:%M:%S")
        except ValueError:
            continue

        value, unit = parse_numeric(row[1])
        if value is not None:
            series.append((timestamp, value, unit))

    return series


def header_testid(path: Path) -> str:
    rows = read_rows(path)
    if not rows or len(rows[0]) < 2:
        return ""

    header = rows[0][1]
    match = re.search(r'testid="([^"]+)"', header)
    if match:
        return match.group(1)

    parts = [part.strip() for part in header.split("/")]
    return parts[2] if len(parts) >= 3 else ""


def metric_from_name(path: Path) -> str:
    return path.name.split("-data-")[0] if "-data-" in path.name else path.name


def find_h1_official_dir() -> Path:
    h1 = ROOT / "H1"
    for child in h1.iterdir():
        if child.is_dir() and child.name.lower().startswith("ostr"):
            return child
    raise FileNotFoundError("Could not find H1 official test directory")


def find_h3_compute_official_dir() -> Path:
    compute = ROOT / "H3" / "compute"
    for child in compute.iterdir():
        if child.is_dir() and child.name.lower().startswith("ostr"):
            return child
    raise FileNotFoundError("Could not find H3 compute official directory")


def collect_h1_files() -> list[SeriesFile]:
    official_dir = find_h1_official_dir()
    output: list[SeriesFile] = []

    for path in sorted(official_dir.rglob("*.csv")):
        parts = path.relative_to(official_dir).parts
        if len(parts) < 4:
            continue

        runtime = parts[0].lower()
        target_match = re.search(r"\d+", parts[1])
        run_match = re.search(r"\d+", parts[2])
        if not target_match or not run_match:
            continue

        output.append(
            SeriesFile(
                path=path,
                metric=metric_from_name(path),
                runtime=runtime,
                target_rps=int(target_match.group(0)),
                run=int(run_match.group(0)),
                scenario="ping",
            )
        )

    return output


def collect_h3_compute_files() -> list[SeriesFile]:
    official_dir = find_h3_compute_official_dir()
    output: list[SeriesFile] = []

    for path in sorted(official_dir.rglob("*.csv")):
        parts = path.relative_to(official_dir).parts
        if len(parts) < 4:
            continue

        runtime = parts[0].lower()
        target_match = re.search(r"\d+", parts[1])
        run_match = re.search(r"\d+", parts[2])
        if not target_match or not run_match:
            continue

        target_rps = int(target_match.group(0))
        run = int(run_match.group(0))
        metric = metric_from_name(path)
        source_kind = "csv"
        note = ""

        special = H3_SPECIAL_MAP.get((runtime, target_rps, run, path.name))
        if special:
            metric, source_kind = special
            note = "metric inferred from folder, unit, and missing counterpart"

        output.append(
            SeriesFile(
                path=path,
                metric=metric,
                runtime=runtime,
                target_rps=target_rps,
                run=run,
                scenario="compute",
                source_kind=source_kind,
                note=note,
            )
        )

    return output


def build_manifest(files: Iterable[SeriesFile]) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []

    for item in files:
        series = read_series(item.path)
        units: dict[str, int] = {}
        for _, _, unit in series:
            units[unit] = units.get(unit, 0) + 1

        rows.append(
            {
                "source_kind": item.source_kind,
                "source_file": rel(item.path),
                "runtime": item.runtime,
                "target_rps": item.target_rps,
                "run": item.run,
                "scenario": item.scenario,
                "testid": header_testid(item.path),
                "metric": item.metric,
                "row_count": len(series),
                "start_time": series[0][0].strftime("%Y-%m-%d %H:%M:%S") if series else "",
                "end_time": series[-1][0].strftime("%Y-%m-%d %H:%M:%S") if series else "",
                "observed_units": "|".join(f"{unit}:{count}" for unit, count in units.items()),
                "value_min": min((value for _, value, _ in series), default=""),
                "value_mean": (
                    sum(value for _, value, _ in series) / len(series) if series else ""
                ),
                "value_max": max((value for _, value, _ in series), default=""),
                "value_last": series[-1][1] if series else "",
                "note": item.note,
            }
        )

    return rows


def best_plateau_window(
    rps_series: list[tuple[datetime, float, str]]
) -> list[tuple[datetime, float, str]]:
    if len(rps_series) <= PLATEAU_POINTS:
        return rps_series

    best_index = 0
    best_mean = float("-inf")
    for index in range(0, len(rps_series) - PLATEAU_POINTS + 1):
        window = rps_series[index : index + PLATEAU_POINTS]
        mean_value = sum(value for _, value, _ in window) / len(window)
        if mean_value > best_mean:
            best_mean = mean_value
            best_index = index

    return rps_series[best_index : best_index + PLATEAU_POINTS]


def values_in_window(
    series: list[tuple[datetime, float, str]], start: datetime, end: datetime
) -> list[float]:
    return [value for timestamp, value, _ in series if start <= timestamp <= end]


def aggregate(values: list[float], mode: str) -> float | str:
    if not values:
        return ""
    if mode == "mean":
        return sum(values) / len(values)
    if mode == "max":
        return max(values)
    if mode == "sum":
        return sum(values)
    raise ValueError(mode)


def first_file(
    by_metric: dict[tuple[str, int, int, str], list[SeriesFile]],
    runtime: str,
    target_rps: int,
    run: int,
    metric: str,
) -> SeriesFile | None:
    matches = by_metric.get((runtime, target_rps, run, metric), [])
    return matches[0] if matches else None


def build_anova_table(
    files: list[SeriesFile],
    runtimes: list[str],
    targets: list[int],
    scenario: str,
) -> list[dict[str, object]]:
    by_metric: dict[tuple[str, int, int, str], list[SeriesFile]] = defaultdict(list)
    for item in files:
        by_metric[(item.runtime, item.target_rps, item.run, item.metric)].append(item)

    rows: list[dict[str, object]] = []

    for runtime in runtimes:
        for target_rps in targets:
            for run in [1, 2, 3]:
                rps_file = first_file(by_metric, runtime, target_rps, run, "RPS by runtime")
                row: dict[str, object] = {
                    "runtime": runtime,
                    "target_rps": target_rps,
                    "run": run,
                    "scenario": scenario,
                    "measurement_duration_s": 180,
                    "measurement_start_time": "",
                    "measurement_end_time": "",
                    "testid": "",
                    "rps_mean": "",
                    "rps_window_points": "",
                    "p99_latency_ms": "",
                    "p99_latency_ms_mean": "",
                    "http_error_rate_pct": "",
                    "http_error_rate_pct_mean": "",
                    "cpu_avg_pct_mean": "",
                    "cpu_max_pct": "",
                    "cpu_usage_pct_mean": "",
                    "ram_usage_pct_mean": "",
                    "ram_used_mib_mean": "",
                    "active_vus_mean": "",
                    "dropped_iterations_per_s_max": "",
                    "dropped_iterations_per_s_mean": "",
                    "value_rule": "",
                    "sources": "",
                    "notes": "",
                }
                notes: list[str] = []
                sources: list[str] = []

                if not rps_file:
                    row["value_rule"] = "missing RPS by runtime; cannot infer measurement window"
                    rows.append(row)
                    continue

                rps_series = read_series(rps_file.path)
                window = best_plateau_window(rps_series)
                if not window:
                    row["value_rule"] = "empty RPS by runtime"
                    rows.append(row)
                    continue

                start = window[0][0]
                end = window[-1][0]
                row["measurement_start_time"] = start.strftime("%Y-%m-%d %H:%M:%S")
                row["measurement_end_time"] = end.strftime("%Y-%m-%d %H:%M:%S")
                row["rps_mean"] = sum(value for _, value, _ in window) / len(window)
                row["rps_window_points"] = len(window)
                row["testid"] = header_testid(rps_file.path)
                row["value_rule"] = (
                    "measurement phase only: stable RPS plateau after warmup and before cooldown; "
                    f"{PLATEAU_POINTS} Grafana/Prometheus 15s points"
                )
                sources.append(rel(rps_file.path))

                metric_map = [
                    ("P99 latency", "p99_latency_ms", "max"),
                    ("P99 latency", "p99_latency_ms_mean", "mean"),
                    ("HTTP error rate", "http_error_rate_pct", "max"),
                    ("HTTP error rate", "http_error_rate_pct_mean", "mean"),
                    ("App server average CPU", "cpu_avg_pct_mean", "mean"),
                    ("App server max CPU", "cpu_max_pct", "max"),
                    ("App server CPU usage", "cpu_usage_pct_mean", "mean"),
                    ("App server RAM usage _", "ram_usage_pct_mean", "mean"),
                    ("App server RAM used", "ram_used_mib_mean", "mean"),
                    ("Active virtual users", "active_vus_mean", "mean"),
                    ("Dropped iterations_s", "dropped_iterations_per_s_max", "max"),
                    ("Dropped iterations_s", "dropped_iterations_per_s_mean", "mean"),
                ]

                for metric, column, mode in metric_map:
                    metric_file = first_file(by_metric, runtime, target_rps, run, metric)
                    if not metric_file:
                        continue
                    series = read_series(metric_file.path)
                    values = values_in_window(series, start, end)
                    if not values:
                        notes.append(f"{metric}: no samples inside inferred measurement window")
                        continue
                    row[column] = aggregate(values, mode)
                    sources.append(rel(metric_file.path))
                    if metric_file.note:
                        notes.append(metric_file.note)

                row["sources"] = "|".join(sorted(set(sources)))
                row["notes"] = "|".join(sorted(set(notes)))
                rows.append(row)

    return rows


def coverage_rows(rows: list[dict[str, object]]) -> list[dict[str, object]]:
    required = ["rps_mean", "p99_latency_ms", "http_error_rate_pct"]
    output: list[dict[str, object]] = []
    for row in rows:
        missing = [column for column in required if row.get(column, "") == ""]
        output.append(
            {
                "runtime": row["runtime"],
                "target_rps": row["target_rps"],
                "run": row["run"],
                "scenario": row["scenario"],
                "required_complete": "yes" if not missing else "no",
                "missing_required_metrics": "|".join(missing),
                "has_cpu": "yes"
                if row.get("cpu_avg_pct_mean") != "" or row.get("cpu_usage_pct_mean") != ""
                else "no",
                "has_ram": "yes"
                if row.get("ram_usage_pct_mean") != "" or row.get("ram_used_mib_mean") != ""
                else "no",
                "notes": row.get("notes", ""),
            }
        )
    return output


def write_csv(path: Path, rows: list[dict[str, object]], fields: list[str] | None = None) -> None:
    if fields is None:
        fields = list(rows[0].keys()) if rows else []
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Připraví measurement-only vstupy ANOVA pro H1 a H3."
    )
    parser.add_argument(
        "--project-root",
        type=Path,
        default=SCRIPT_DIR.parent,
        help="Kořen projektu obsahující původní složky H1 a H3.",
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

    h1_files = collect_h1_files()
    h3_files = collect_h3_compute_files()

    h1_manifest = build_manifest(h1_files)
    h3_manifest = build_manifest(h3_files)

    h1_anova = build_anova_table(
        h1_files, runtimes=["node", "deno", "bun"], targets=[4000, 5900, 9000], scenario="ping"
    )
    h3_anova = build_anova_table(
        h3_files, runtimes=["node", "deno", "bun"], targets=[4000, 6000, 8000], scenario="compute"
    )

    write_csv(OUT / "h1_manifest_zdroju.csv", h1_manifest)
    write_csv(OUT / "h1_anova_measurement_only.csv", h1_anova)
    write_csv(OUT / "h1_pokryti_behu.csv", coverage_rows(h1_anova))

    write_csv(OUT / "h3_compute_manifest_zdroju.csv", h3_manifest)
    write_csv(OUT / "h3_compute_anova_measurement_only.csv", h3_anova)
    write_csv(OUT / "h3_compute_pokryti_behu.csv", coverage_rows(h3_anova))

    h1_complete = sum(
        1 for row in coverage_rows(h1_anova) if row["required_complete"] == "yes"
    )
    h3_complete = sum(
        1 for row in coverage_rows(h3_anova) if row["required_complete"] == "yes"
    )

    print(f"H1 manifest rows: {len(h1_manifest)}")
    print(f"H1 runs complete for required metrics: {h1_complete}/{len(h1_anova)}")
    print(f"H3 compute manifest rows: {len(h3_manifest)}")
    print(f"H3 compute runs complete for required metrics: {h3_complete}/{len(h3_anova)}")
    print(f"Written: {OUT / 'h1_anova_measurement_only.csv'}")
    print(f"Written: {OUT / 'h3_compute_anova_measurement_only.csv'}")


if __name__ == "__main__":
    main()
