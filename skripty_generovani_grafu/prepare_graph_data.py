from __future__ import annotations

import argparse
import csv
import re
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from statistics import mean


SCRIPT_DIR = Path(__file__).resolve().parent
ROOT = SCRIPT_DIR.parent
DATA_DIR = ROOT / "podkladova_data_grafu"
PLATEAU_POINTS = 8
RUNTIME_ORDER = {"node": 0, "deno": 1, "bun": 2}


def parse_numeric(raw: str) -> float | None:
    text = raw.strip().replace("\u00a0", " ")
    if not text:
        return None

    compact = text.replace(" ", "").replace(",", ".")
    match = re.search(r"[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?", compact)
    if not match:
        return None

    value = float(match.group(0))
    unit_tail = compact[match.end() :].lower()
    if unit_tail.startswith("k"):
        value *= 1_000
    elif unit_tail == "m" or unit_tail.startswith("mreq"):
        value *= 1_000_000
    elif unit_tail == "g" or unit_tail.startswith("greq"):
        value *= 1_000_000_000
    return value


def read_series(path: Path) -> list[tuple[datetime, float]]:
    output: list[tuple[datetime, float]] = []
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.reader(handle)
        next(reader, None)
        for row in reader:
            if len(row) < 2:
                continue
            value = parse_numeric(row[1])
            if value is None:
                continue
            try:
                timestamp = datetime.fromisoformat(row[0].strip())
            except ValueError:
                continue
            output.append((timestamp, value))
    return sorted(output)


def best_plateau_window(
    series: list[tuple[datetime, float]],
) -> list[tuple[datetime, float]]:
    if len(series) <= PLATEAU_POINTS:
        return series

    windows = [
        series[index : index + PLATEAU_POINTS]
        for index in range(len(series) - PLATEAU_POINTS + 1)
    ]
    return max(windows, key=lambda window: mean(value for _, value in window))


def metric_file(directory: Path, prefixes: list[str]) -> Path | None:
    for prefix in prefixes:
        matches = sorted(directory.glob(f"{prefix}-data-*.csv"))
        if matches:
            # A few panels were exported twice. The later timestamp is the final export.
            return matches[-1]
    return None


def summarize_capacity_run(
    scenario: str,
    runtime: str,
    target_rps: int,
    directory: Path,
    rps_prefixes: list[str],
    p99_prefixes: list[str],
    run_label: str,
) -> dict[str, object] | None:
    rps_path = metric_file(directory, rps_prefixes)
    p99_path = metric_file(directory, p99_prefixes)
    if not rps_path or not p99_path:
        return None

    rps_series = read_series(rps_path)
    p99_series = read_series(p99_path)
    window = best_plateau_window(rps_series)
    if not window or not p99_series:
        return None

    start, end = window[0][0], window[-1][0]
    p99_values = [value for timestamp, value in p99_series if start <= timestamp <= end]
    if not p99_values:
        p99_values = [value for _, value in p99_series]

    return {
        "scenario": scenario,
        "runtime": runtime,
        "target_rps": target_rps,
        "run_label": run_label,
        "achieved_rps": mean(value for _, value in window),
        "p99_latency_ms": max(p99_values),
        "plateau_points": len(window),
        "window_start": start.strftime("%Y-%m-%d %H:%M:%S"),
        "window_end": end.strftime("%Y-%m-%d %H:%M:%S"),
        "rps_source": rps_path.relative_to(ROOT).as_posix(),
        "p99_source": p99_path.relative_to(ROOT).as_posix(),
        "value_rule": (
            "mean achieved RPS over highest 8-point plateau; maximum P99 inside "
            "the same window"
        ),
    }


def first_time_at_final_plateau(series: list[tuple[datetime, float]]) -> tuple[datetime, float]:
    final_value = series[-1][1]
    first_index = len(series) - 1
    for index in range(len(series) - 2, -1, -1):
        if abs(series[index][1] - final_value) < 1e-9:
            first_index = index
        else:
            break
    return series[first_index][0], final_value


def summarize_h2_capacity_run(
    scenario: str,
    runtime: str,
    target_rps: int,
    directory: Path,
    run_label: str,
) -> dict[str, object] | None:
    req_path = metric_file(directory, ["req"])
    p99_path = metric_file(directory, ["DB P99 latency"])

    # Match the H2 sharp-run methodology whenever the cumulative request-count
    # export exists: actual RPS = final 180s request count / 180.
    if req_path and p99_path:
        req_series = read_series(req_path)
        p99_series = read_series(p99_path)
        if req_series and p99_series:
            measurement_end, request_count = first_time_at_final_plateau(req_series)
            candidates = [
                (timestamp, value)
                for timestamp, value in p99_series
                if timestamp <= measurement_end
            ]
            if candidates:
                p99_timestamp, p99_value = max(candidates, key=lambda item: item[0])
            else:
                p99_timestamp, p99_value = min(
                    p99_series, key=lambda item: abs(item[0] - measurement_end)
                )
            return {
                "scenario": scenario,
                "runtime": runtime,
                "target_rps": target_rps,
                "run_label": run_label,
                "achieved_rps": request_count / 180,
                "p99_latency_ms": p99_value,
                "plateau_points": "",
                "window_start": "",
                "window_end": measurement_end.strftime("%Y-%m-%d %H:%M:%S"),
                "rps_source": req_path.relative_to(ROOT).as_posix(),
                "p99_source": p99_path.relative_to(ROOT).as_posix(),
                "value_rule": (
                    "final 180s request-count plateau / 180; P99 sampled at or "
                    "immediately before the plateau timestamp"
                ),
            }

    # Some early discovery runs do not contain req_count. Keep them in the
    # exploratory curve using the stable Average I/O RPS plateau.
    return summarize_capacity_run(
        scenario,
        runtime,
        target_rps,
        directory,
        ["Average I_O RPS"],
        ["DB P99 latency"],
        run_label,
    )


def collect_capacity_runs() -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []

    h1_root = ROOT / "H1" / "kalibrace"
    for runtime_dir in sorted(path for path in h1_root.iterdir() if path.is_dir()):
        runtime = runtime_dir.name.lower()
        for target_dir in sorted(path for path in runtime_dir.iterdir() if path.is_dir()):
            match = re.match(r"^(\d+) Target RPS(?: ověření)?$", target_dir.name)
            if not match:
                continue
            row = summarize_capacity_run(
                "get_ping",
                runtime,
                int(match.group(1)),
                target_dir,
                ["RPS by runtime", "Peak RPS by runtime"],
                ["P99 latency"],
                target_dir.name,
            )
            if row:
                rows.append(row)

    # Bun nema v kalibracni slozce body pod hranici 9000 RPS. Dopln je ze
    # tri opakovani ostrych testu, aby jeho kapacitni krivka mela stejne
    # pokryti stabilni oblasti jako krivky Node a Deno.
    h1_bun_sharp_root = ROOT / "H1" / "ostrý test" / "bun"
    for target_rps in (4000, 5900):
        target_dir = h1_bun_sharp_root / f"{target_rps} Target RPS"
        for run_dir in sorted(path for path in target_dir.iterdir() if path.is_dir()):
            row = summarize_capacity_run(
                "get_ping",
                "bun",
                target_rps,
                run_dir,
                ["RPS by runtime", "Peak RPS by runtime"],
                ["P99 latency"],
                f"{target_dir.name}/{run_dir.name}",
            )
            if row:
                rows.append(row)

    h2_root = ROOT / "H2" / "kalibrace"
    for runtime_dir in sorted(path for path in h2_root.iterdir() if path.is_dir()):
        runtime = runtime_dir.name.lower()
        for target_dir in sorted(path for path in runtime_dir.iterdir() if path.is_dir()):
            match = re.match(r"^(\d+) Target RPS$", target_dir.name)
            if not match:
                continue
            target_rps = int(match.group(1))
            for operation, scenario in [("read", "get_items"), ("write", "post_items")]:
                operation_dir = target_dir / operation
                if not operation_dir.is_dir():
                    continue
                row = summarize_h2_capacity_run(
                    scenario,
                    runtime,
                    target_rps,
                    operation_dir,
                    f"{target_dir.name}/{operation}",
                )
                if row:
                    rows.append(row)

    h3_root = ROOT / "H3" / "compute" / "discovery"
    for runtime_dir in sorted(path for path in h3_root.iterdir() if path.is_dir()):
        runtime = runtime_dir.name.lower()
        for target_dir in sorted(path for path in runtime_dir.iterdir() if path.is_dir()):
            if not target_dir.name.isdigit():
                continue
            row = summarize_capacity_run(
                "get_compute",
                runtime,
                int(target_dir.name),
                target_dir,
                ["RPS by runtime"],
                ["P99 latency"],
                target_dir.name,
            )
            if row:
                rows.append(row)

    return rows


def aggregate_capacity_runs(rows: list[dict[str, object]]) -> list[dict[str, object]]:
    grouped: dict[tuple[str, str, int], list[dict[str, object]]] = defaultdict(list)
    for row in rows:
        grouped[(str(row["scenario"]), str(row["runtime"]), int(row["target_rps"]))].append(row)

    output: list[dict[str, object]] = []
    for (scenario, runtime, target), items in grouped.items():
        output.append(
            {
                "scenario": scenario,
                "runtime": runtime,
                "target_rps": target,
                "achieved_rps": mean(float(item["achieved_rps"]) for item in items),
                "p99_latency_ms": mean(float(item["p99_latency_ms"]) for item in items),
                "calibration_runs": len(items),
                "rps_sources": "|".join(sorted(str(item["rps_source"]) for item in items)),
                "p99_sources": "|".join(sorted(str(item["p99_source"]) for item in items)),
                "aggregation_rule": "|".join(
                    sorted({str(item["value_rule"]) for item in items})
                )
                + ("; duplicate target calibrations averaged" if len(items) > 1 else ""),
            }
        )

    return sorted(
        output,
        key=lambda row: (
            str(row["scenario"]),
            RUNTIME_ORDER[str(row["runtime"])],
            int(row["target_rps"]),
        ),
    )


BOUNDARY_SPECS = {
    ("get_ping", "node"): (5900, "estimated_last_stable", "Poslední stabilní kalibrace před prudkou degradací."),
    ("get_ping", "deno"): (9000, "estimated_last_stable", "Poslední stabilní kalibrace před nedodržením targetu nad 9000 RPS."),
    ("get_ping", "bun"): (9000, "estimated_last_stable", "Poslední stabilní kalibrace před nedodržením targetu nad 9000 RPS."),
    ("get_items", "node"): (3000, "estimated_last_stable", "Poslední PASS read kalibrace; 4000 RPS selhalo."),
    ("get_items", "deno"): (5000, "estimated_knee", "Poslední bod před výrazným růstem P99 a dropped iterations při 6000 RPS."),
    ("get_items", "bun"): (5000, "estimated_knee", "Poslední bod před výrazným růstem P99 a dropped iterations při 6000 RPS."),
    ("post_items", "node"): (2500, "estimated_last_stable", "Poslední PASS write kalibrace před prudkou degradací při 3000 RPS."),
    ("post_items", "deno"): (5000, "estimated_knee", "Poslední bod před výrazným růstem P99 a dropped iterations při 6000 RPS."),
    ("post_items", "bun"): (5000, "estimated_knee", "Poslední bod před výrazným růstem P99 a dropped iterations při 6000 RPS."),
    ("get_compute", "node"): (7000, "estimated_last_stable", "Poslední bod před kalibrací 8000 RPS označenou FAIL."),
    ("get_compute", "deno"): (8000, "lower_bound_highest_tested", "Nejvyšší testovaný stabilní bod; přesná saturace leží nejméně na této hodnotě."),
    ("get_compute", "bun"): (8000, "lower_bound_highest_tested", "Nejvyšší testovaný stabilní bod; přesná saturace leží nejméně na této hodnotě."),
}


def build_boundaries(capacity_rows: list[dict[str, object]]) -> list[dict[str, object]]:
    output: list[dict[str, object]] = []
    for (scenario, runtime), (target, status, note) in BOUNDARY_SPECS.items():
        candidates = [
            row
            for row in capacity_rows
            if row["scenario"] == scenario
            and row["runtime"] == runtime
            and int(row["target_rps"]) == target
        ]
        if not candidates:
            raise RuntimeError(f"Missing boundary point: {scenario} {runtime} {target}")
        point = candidates[0]
        output.append(
            {
                "scenario": scenario,
                "runtime": runtime,
                "boundary_target_rps": target,
                "boundary_achieved_rps": point["achieved_rps"],
                "boundary_status": status,
                "boundary_note": note,
            }
        )
    return sorted(
        output,
        key=lambda row: (str(row["scenario"]), RUNTIME_ORDER[str(row["runtime"])]),
    )


def read_dict_rows(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


BOXPLOT_SPECS = [
    ("get_ping_p99_latency_ms", "get_ping", "GET /ping", "p99_latency_ms", "P99 latence [ms]", "h1_anova_measurement_only.csv", None),
    ("get_ping_rps_mean", "get_ping", "GET /ping", "rps_mean", "Dosažené RPS", "h1_anova_measurement_only.csv", None),
    ("get_items_db_p99_latency_ms", "get_items", "GET /items", "db_p99_latency_ms", "DB P99 latence [ms]", "h2_anova_measurement_only.csv", "read"),
    ("get_items_db_ttfb_p99_ms", "get_items", "GET /items", "db_ttfb_p99_ms", "DB TTFB P99 [ms]", "h2_anova_measurement_only.csv", "read"),
    ("get_items_rps_mean", "get_items", "GET /items", "average_io_rps", "Dosažené RPS", "h2_anova_measurement_only.csv", "read"),
    ("post_items_db_p99_latency_ms", "post_items", "POST /items", "db_p99_latency_ms", "DB P99 latence [ms]", "h2_anova_measurement_only.csv", "write"),
    ("post_items_db_ttfb_p99_ms", "post_items", "POST /items", "db_ttfb_p99_ms", "DB TTFB P99 [ms]", "h2_anova_measurement_only.csv", "write"),
    ("post_items_rps_mean", "post_items", "POST /items", "average_io_rps", "Dosažené RPS", "h2_anova_measurement_only.csv", "write"),
    ("get_compute_p99_latency_ms", "get_compute", "GET /compute", "p99_latency_ms", "P99 latence [ms]", "h3_compute_anova_measurement_only.csv", None),
    ("get_compute_rps_mean", "get_compute", "GET /compute", "rps_mean", "Dosažené RPS", "h3_compute_anova_measurement_only.csv", None),
]


def build_boxplot_rows() -> list[dict[str, object]]:
    derived = ROOT / "odvozene_vystupy"
    cache: dict[str, list[dict[str, str]]] = {}
    output: list[dict[str, object]] = []
    for plot_id, scenario, scenario_label, metric, axis_label, filename, operation in BOXPLOT_SPECS:
        rows = cache.setdefault(filename, read_dict_rows(derived / filename))
        selected = [row for row in rows if operation is None or row.get("operation") == operation]
        for row in selected:
            raw_value = row.get(metric, "")
            if raw_value == "":
                continue
            output.append(
                {
                    "plot_id": plot_id,
                    "scenario": scenario,
                    "scenario_label": scenario_label,
                    "metric": metric,
                    "axis_label": axis_label,
                    "runtime": row["runtime"],
                    "target_rps": int(row["target_rps"]),
                    "run": int(row["run"]),
                    "value": float(raw_value),
                    "source_file": f"odvozene_vystupy/{filename}",
                }
            )
    return sorted(
        output,
        key=lambda row: (
            str(row["plot_id"]),
            int(row["target_rps"]),
            RUNTIME_ORDER[str(row["runtime"])],
            int(row["run"]),
        ),
    )


def build_resource_rows() -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    derived = ROOT / "odvozene_vystupy"
    configs = [
        {
            "scenario": "get_ping",
            "scenario_label": "GET /ping",
            "target": 9000,
            "file": "h1_anova_measurement_only.csv",
            "cpu": "cpu_avg_pct_mean",
            "ram": "ram_usage_pct_mean",
        },
        {
            "scenario": "get_compute",
            "scenario_label": "GET /compute",
            "target": 8000,
            "file": "h3_compute_anova_measurement_only.csv",
            "cpu": "cpu_usage_pct_mean",
            "ram": "ram_usage_pct_mean",
        },
    ]

    output: list[dict[str, object]] = []
    availability = [
        {"scenario": "get_ping", "scenario_label": "GET /ping", "target_rps": 9000, "status": "available", "note": "CPU a RAM jsou kompletní pro 3 runtime × 3 běhy."},
        {"scenario": "get_items", "scenario_label": "GET /items", "target_rps": 3000, "status": "missing", "note": "V H2 nebyly exportovány žádné CPU ani RAM soubory."},
        {"scenario": "post_items", "scenario_label": "POST /items", "target_rps": 3000, "status": "missing", "note": "V H2 nebyly exportovány žádné CPU ani RAM soubory."},
        {"scenario": "get_compute", "scenario_label": "GET /compute", "target_rps": 8000, "status": "available", "note": "CPU a RAM jsou kompletní pro 3 runtime × 3 běhy."},
    ]

    for config in configs:
        rows = read_dict_rows(derived / str(config["file"]))
        selected = [row for row in rows if int(row["target_rps"]) == int(config["target"])]
        for row in selected:
            for metric, column, label in [
                ("cpu_avg_pct", str(config["cpu"]), "Průměrné využití CPU [%]"),
                ("ram_avg_pct", str(config["ram"]), "Průměrné využití RAM [%]"),
            ]:
                raw_value = row.get(column, "")
                if raw_value == "":
                    continue
                output.append(
                    {
                        "scenario": config["scenario"],
                        "scenario_label": config["scenario_label"],
                        "target_rps": config["target"],
                        "runtime": row["runtime"],
                        "run": int(row["run"]),
                        "metric": metric,
                        "metric_label": label,
                        "value": float(raw_value),
                        "source_column": column,
                        "source_file": f"odvozene_vystupy/{config['file']}",
                    }
                )

    return output, availability


def write_csv(path: Path, rows: list[dict[str, object]]) -> None:
    if not rows:
        raise RuntimeError(f"Refusing to write empty table: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames: list[str] = []
    for row in rows:
        for key in row:
            if key not in fieldnames:
                fieldnames.append(key)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Připraví agregovaná CSV použitá generátory grafů."
    )
    parser.add_argument(
        "--project-root",
        type=Path,
        default=SCRIPT_DIR.parent,
        help="Kořen se složkami H1, H2, H3 a odvozene_vystupy.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=None,
        help="Cílová složka CSV; výchozí je <project-root>/podkladova_data_grafu.",
    )
    return parser.parse_args()


def main() -> None:
    global ROOT, DATA_DIR
    args = parse_args()
    ROOT = args.project_root.resolve()
    DATA_DIR = (
        args.output_dir.resolve()
        if args.output_dir is not None
        else ROOT / "podkladova_data_grafu"
    )

    capacity_runs = collect_capacity_runs()
    capacity_rows = aggregate_capacity_runs(capacity_runs)
    boundary_rows = build_boundaries(capacity_rows)
    boxplot_rows = build_boxplot_rows()
    resource_rows, availability_rows = build_resource_rows()

    write_csv(DATA_DIR / "capacity_runs_raw.csv", capacity_runs)
    write_csv(DATA_DIR / "capacity_curves.csv", capacity_rows)
    write_csv(DATA_DIR / "capacity_boundaries.csv", boundary_rows)
    write_csv(DATA_DIR / "boxplot_final_long.csv", boxplot_rows)
    write_csv(DATA_DIR / "resource_high_load.csv", resource_rows)
    write_csv(DATA_DIR / "resource_availability.csv", availability_rows)

    print(f"Capacity runs: {len(capacity_runs)}")
    print(f"Capacity curve points: {len(capacity_rows)}")
    print(f"Boundaries: {len(boundary_rows)}")
    print(f"Boxplot rows: {len(boxplot_rows)}")
    print(f"Resource rows: {len(resource_rows)}")


if __name__ == "__main__":
    main()
