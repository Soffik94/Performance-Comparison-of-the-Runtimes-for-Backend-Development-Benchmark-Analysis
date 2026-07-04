from __future__ import annotations

import argparse
import csv
import math
from collections import defaultdict
from itertools import combinations
from pathlib import Path
from statistics import mean, stdev


SCRIPT_DIR = Path(__file__).resolve().parent
ROOT = SCRIPT_DIR.parent
DATA_DIR = ROOT / "anova_podkladova_data"
OUT = ROOT / "anova_vysledky"

RUNTIMES = ["node", "deno", "bun"]


TEST_SPECS = [
    {
        "analysis": "H1_ping",
        "hypothesis": "H1",
        "file": "h1_anova_measurement_only.csv",
        "filter": {},
        "metrics": [
            ("rps_mean", "higher"),
            ("p99_latency_ms", "lower"),
            ("cpu_avg_pct_mean", "lower"),
            ("ram_usage_pct_mean", "lower"),
        ],
    },
    {
        "analysis": "H3_primary_ping",
        "hypothesis": "H3",
        "file": "h1_anova_measurement_only.csv",
        "filter": {},
        "metrics": [
            ("p99_latency_ms", "lower"),
            ("rps_mean", "higher"),
        ],
    },
    {
        "analysis": "H2_read",
        "hypothesis": "H2",
        "file": "h2_anova_measurement_only.csv",
        "filter": {"operation": "read"},
        "metrics": [
            ("db_p99_latency_ms", "lower"),
            ("db_ttfb_p99_ms", "lower"),
            ("average_io_rps", "higher"),
        ],
    },
    {
        "analysis": "H2_write",
        "hypothesis": "H2",
        "file": "h2_anova_measurement_only.csv",
        "filter": {"operation": "write"},
        "metrics": [
            ("db_p99_latency_ms", "lower"),
            ("db_ttfb_p99_ms", "lower"),
            ("average_io_rps", "higher"),
        ],
    },
    {
        "analysis": "H3_compute_supplement",
        "hypothesis": "H3",
        "file": "h3_compute_anova_measurement_only.csv",
        "filter": {},
        "metrics": [
            ("p99_latency_ms", "lower"),
            ("rps_mean", "higher"),
            ("cpu_usage_pct_mean", "lower"),
            ("ram_usage_pct_mean", "lower"),
            ("ram_used_mib_mean", "lower"),
        ],
    },
]


def regularized_beta(x: float, a: float, b: float) -> float:
    if x <= 0:
        return 0.0
    if x >= 1:
        return 1.0

    def betacf(a_: float, b_: float, x_: float) -> float:
        max_iter = 200
        eps = 3.0e-14
        fpmin = 1.0e-300

        qab = a_ + b_
        qap = a_ + 1.0
        qam = a_ - 1.0
        c = 1.0
        d = 1.0 - qab * x_ / qap
        if abs(d) < fpmin:
            d = fpmin
        d = 1.0 / d
        h = d

        for m in range(1, max_iter + 1):
            m2 = 2 * m
            aa = m * (b_ - m) * x_ / ((qam + m2) * (a_ + m2))
            d = 1.0 + aa * d
            if abs(d) < fpmin:
                d = fpmin
            c = 1.0 + aa / c
            if abs(c) < fpmin:
                c = fpmin
            d = 1.0 / d
            h *= d * c

            aa = -(a_ + m) * (qab + m) * x_ / ((a_ + m2) * (qap + m2))
            d = 1.0 + aa * d
            if abs(d) < fpmin:
                d = fpmin
            c = 1.0 + aa / c
            if abs(c) < fpmin:
                c = fpmin
            d = 1.0 / d
            delta = d * c
            h *= delta
            if abs(delta - 1.0) < eps:
                break

        return h

    log_bt = (
        math.lgamma(a + b)
        - math.lgamma(a)
        - math.lgamma(b)
        + a * math.log(x)
        + b * math.log(1.0 - x)
    )
    bt = math.exp(log_bt)

    if x < (a + 1.0) / (a + b + 2.0):
        return bt * betacf(a, b, x) / a
    return 1.0 - bt * betacf(b, a, 1.0 - x) / b


def f_sf(f_value: float, df1: int, df2: int) -> float:
    if f_value < 0 or df1 <= 0 or df2 <= 0:
        return float("nan")
    x = (df1 * f_value) / (df1 * f_value + df2)
    return max(0.0, min(1.0, 1.0 - regularized_beta(x, df1 / 2.0, df2 / 2.0)))


def t_two_sided_p(t_value: float, df: int) -> float:
    if df <= 0:
        return float("nan")
    t_abs = abs(t_value)
    x = df / (df + t_abs * t_abs)
    return max(0.0, min(1.0, regularized_beta(x, df / 2.0, 0.5)))


def fmt(value: object, digits: int = 6) -> str:
    if value == "" or value is None:
        return ""
    if isinstance(value, float):
        if math.isnan(value):
            return ""
        return f"{value:.{digits}g}"
    return str(value)


def p_fmt(value: float) -> str:
    if math.isnan(value):
        return ""
    if value < 0.0001:
        return "<0.0001"
    return f"{value:.4f}"


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def to_float(value: str) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except ValueError:
        return None


def filter_rows(rows: list[dict[str, str]], criteria: dict[str, str]) -> list[dict[str, str]]:
    return [row for row in rows if all(row.get(key) == value for key, value in criteria.items())]


def get_targets(rows: list[dict[str, str]]) -> list[int]:
    return sorted({int(row["target_rps"]) for row in rows})


def cell_values(
    rows: list[dict[str, str]], metric: str
) -> dict[tuple[str, int], list[float]]:
    cells: dict[tuple[str, int], list[float]] = defaultdict(list)
    for row in rows:
        value = to_float(row.get(metric, ""))
        if value is None:
            continue
        cells[(row["runtime"], int(row["target_rps"]))].append(value)
    return cells


def descriptive_rows(
    analysis: str,
    hypothesis: str,
    rows: list[dict[str, str]],
    metric: str,
    direction: str,
) -> list[dict[str, object]]:
    output: list[dict[str, object]] = []
    cells = cell_values(rows, metric)
    for (runtime, target), values in sorted(cells.items(), key=lambda item: (item[0][1], item[0][0])):
        output.append(
            {
                "analysis": analysis,
                "hypothesis": hypothesis,
                "metric": metric,
                "direction": direction,
                "runtime": runtime,
                "target_rps": target,
                "n": len(values),
                "mean": mean(values),
                "sd": stdev(values) if len(values) > 1 else 0.0,
                "min": min(values),
                "max": max(values),
            }
        )
    return output


def two_way_anova(
    analysis: str,
    hypothesis: str,
    rows: list[dict[str, str]],
    metric: str,
) -> list[dict[str, object]]:
    cells = cell_values(rows, metric)
    targets = sorted({target for _, target in cells.keys()})
    runtimes = [runtime for runtime in RUNTIMES if any((runtime, target) in cells for target in targets)]

    if not runtimes or not targets:
        return []

    counts = {key: len(value) for key, value in cells.items()}
    if len(set(counts.values())) != 1:
        raise ValueError(f"Unbalanced cells for {analysis} {metric}: {counts}")
    n = next(iter(counts.values()))
    a = len(runtimes)
    b = len(targets)

    all_values = [value for values in cells.values() for value in values]
    grand = mean(all_values)

    mean_a = {
        runtime: mean(
            value for target in targets for value in cells[(runtime, target)]
        )
        for runtime in runtimes
    }
    mean_b = {
        target: mean(value for runtime in runtimes for value in cells[(runtime, target)])
        for target in targets
    }
    mean_ab = {
        (runtime, target): mean(cells[(runtime, target)])
        for runtime in runtimes
        for target in targets
    }

    ss_a = b * n * sum((mean_a[runtime] - grand) ** 2 for runtime in runtimes)
    ss_b = a * n * sum((mean_b[target] - grand) ** 2 for target in targets)
    ss_ab = n * sum(
        (
            mean_ab[(runtime, target)]
            - mean_a[runtime]
            - mean_b[target]
            + grand
        )
        ** 2
        for runtime in runtimes
        for target in targets
    )
    ss_error = sum(
        (value - mean_ab[(runtime, target)]) ** 2
        for runtime in runtimes
        for target in targets
        for value in cells[(runtime, target)]
    )
    ss_total = sum((value - grand) ** 2 for value in all_values)

    df_a = a - 1
    df_b = b - 1
    df_ab = df_a * df_b
    df_error = a * b * (n - 1)
    df_total = len(all_values) - 1

    rows_out: list[dict[str, object]] = []
    for effect, ss, df in [
        ("runtime", ss_a, df_a),
        ("target_rps", ss_b, df_b),
        ("runtime:target_rps", ss_ab, df_ab),
    ]:
        ms = ss / df if df else float("nan")
        mse = ss_error / df_error if df_error else float("nan")
        f_value = ms / mse if mse and not math.isnan(mse) else float("nan")
        rows_out.append(
            {
                "analysis": analysis,
                "hypothesis": hypothesis,
                "metric": metric,
                "effect": effect,
                "df": df,
                "sum_sq": ss,
                "mean_sq": ms,
                "F": f_value,
                "p_value": f_sf(f_value, df, df_error),
                "eta_sq": ss / ss_total if ss_total else float("nan"),
                "partial_eta_sq": ss / (ss + ss_error) if (ss + ss_error) else float("nan"),
                "df_error": df_error,
                "ss_error": ss_error,
                "ss_total": ss_total,
                "df_total": df_total,
            }
        )

    mse = ss_error / df_error if df_error else float("nan")
    rows_out.append(
        {
            "analysis": analysis,
            "hypothesis": hypothesis,
            "metric": metric,
            "effect": "residual",
            "df": df_error,
            "sum_sq": ss_error,
            "mean_sq": mse,
            "F": "",
            "p_value": "",
            "eta_sq": "",
            "partial_eta_sq": "",
            "df_error": "",
            "ss_error": ss_error,
            "ss_total": ss_total,
            "df_total": df_total,
        }
    )
    return rows_out


def one_way_by_target(
    analysis: str,
    hypothesis: str,
    rows: list[dict[str, str]],
    metric: str,
) -> list[dict[str, object]]:
    output: list[dict[str, object]] = []
    for target in get_targets(rows):
        groups: dict[str, list[float]] = defaultdict(list)
        for row in rows:
            if int(row["target_rps"]) != target:
                continue
            value = to_float(row.get(metric, ""))
            if value is not None:
                groups[row["runtime"]].append(value)

        group_values = [groups[runtime] for runtime in RUNTIMES if groups[runtime]]
        if len(group_values) < 2:
            continue
        all_values = [value for values in group_values for value in values]
        grand = mean(all_values)
        ss_between = sum(len(values) * (mean(values) - grand) ** 2 for values in group_values)
        ss_within = sum(
            sum((value - mean(values)) ** 2 for value in values)
            for values in group_values
        )
        df_between = len(group_values) - 1
        df_within = len(all_values) - len(group_values)
        ms_between = ss_between / df_between
        ms_within = ss_within / df_within if df_within else float("nan")
        f_value = ms_between / ms_within if ms_within else float("nan")
        p_value = f_sf(f_value, df_between, df_within)
        output.append(
            {
                "analysis": analysis,
                "hypothesis": hypothesis,
                "metric": metric,
                "target_rps": target,
                "df_between": df_between,
                "df_within": df_within,
                "ss_between": ss_between,
                "ss_within": ss_within,
                "F": f_value,
                "p_value": p_value,
                "eta_sq": ss_between / (ss_between + ss_within)
                if (ss_between + ss_within)
                else float("nan"),
            }
        )
    return output


def posthoc_runtime_pairs(
    analysis: str,
    hypothesis: str,
    rows: list[dict[str, str]],
    metric: str,
    direction: str,
) -> list[dict[str, object]]:
    output: list[dict[str, object]] = []
    for target in get_targets(rows):
        groups: dict[str, list[float]] = defaultdict(list)
        for row in rows:
            if int(row["target_rps"]) != target:
                continue
            value = to_float(row.get(metric, ""))
            if value is not None:
                groups[row["runtime"]].append(value)

        valid_runtimes = [runtime for runtime in RUNTIMES if len(groups[runtime]) >= 2]
        if len(valid_runtimes) < 2:
            continue

        ss_within = sum(
            sum((value - mean(groups[runtime])) ** 2 for value in groups[runtime])
            for runtime in valid_runtimes
        )
        df_within = sum(len(groups[runtime]) for runtime in valid_runtimes) - len(valid_runtimes)
        mse = ss_within / df_within if df_within else float("nan")

        pair_count = math.comb(len(valid_runtimes), 2)
        for runtime_a, runtime_b in combinations(valid_runtimes, 2):
            mean_a = mean(groups[runtime_a])
            mean_b = mean(groups[runtime_b])
            se = math.sqrt(mse * (1 / len(groups[runtime_a]) + 1 / len(groups[runtime_b])))
            t_value = (mean_a - mean_b) / se if se else float("nan")
            p_raw = t_two_sided_p(t_value, df_within)
            p_adj = min(1.0, p_raw * pair_count)
            if direction == "higher":
                better = runtime_a if mean_a > mean_b else runtime_b
            else:
                better = runtime_a if mean_a < mean_b else runtime_b
            output.append(
                {
                    "analysis": analysis,
                    "hypothesis": hypothesis,
                    "metric": metric,
                    "direction": direction,
                    "target_rps": target,
                    "runtime_a": runtime_a,
                    "runtime_b": runtime_b,
                    "mean_a": mean_a,
                    "mean_b": mean_b,
                    "mean_diff_a_minus_b": mean_a - mean_b,
                    "t": t_value,
                    "df": df_within,
                    "p_raw": p_raw,
                    "p_bonferroni": p_adj,
                    "significant_0_05": "yes" if p_adj < 0.05 else "no",
                    "better_runtime_by_direction": better,
                }
            )
    return output


def write_csv(path: Path, rows: list[dict[str, object]], fieldnames: list[str] | None = None) -> None:
    if fieldnames is None:
        fieldnames = []
        for row in rows:
            for key in row:
                if key not in fieldnames:
                    fieldnames.append(key)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def top_anova_p(anova_rows: list[dict[str, object]], analysis: str, metric: str, effect: str) -> float | None:
    for row in anova_rows:
        if row["analysis"] == analysis and row["metric"] == metric and row["effect"] == effect:
            return float(row["p_value"])
    return None


def effect_eta(anova_rows: list[dict[str, object]], analysis: str, metric: str, effect: str) -> float | None:
    for row in anova_rows:
        if row["analysis"] == analysis and row["metric"] == metric and row["effect"] == effect:
            return float(row["partial_eta_sq"])
    return None


def best_runtime_lines(descriptives: list[dict[str, object]], analysis: str, metric: str, direction: str) -> list[str]:
    rows = [row for row in descriptives if row["analysis"] == analysis and row["metric"] == metric]
    by_target: dict[int, list[dict[str, object]]] = defaultdict(list)
    for row in rows:
        by_target[int(row["target_rps"])].append(row)
    lines: list[str] = []
    for target in sorted(by_target):
        target_rows = by_target[target]
        if direction == "higher":
            best = max(target_rows, key=lambda row: float(row["mean"]))
        else:
            best = min(target_rows, key=lambda row: float(row["mean"]))
        means = ", ".join(
            f"{row['runtime']}={fmt(float(row['mean']), 4)}" for row in sorted(target_rows, key=lambda r: str(r["runtime"]))
        )
        lines.append(f"- {target} RPS: best `{best['runtime']}`; means {means}")
    return lines


def make_markdown_summary(
    anova_rows: list[dict[str, object]],
    descriptives: list[dict[str, object]],
    posthoc_rows: list[dict[str, object]],
) -> str:
    lines: list[str] = []
    lines.append("# ANOVA vysledky pro overeni hypotez")
    lines.append("")
    lines.append("Vstupem jsou measurement-only tabulky. Jeden radek odpovida jednomu ostremu behu.")
    lines.append("Pouzity model: dvoufaktorova ANOVA `runtime * target_rps`.")
    lines.append("Post-hoc porovnani runtime jsou parove t-testy v ramci kazde hladiny zateze s Bonferroni korekci.")
    lines.append("")
    lines.append("## H1 / ping")
    for metric, direction in [("rps_mean", "higher"), ("p99_latency_ms", "lower")]:
        p_runtime = top_anova_p(anova_rows, "H1_ping", metric, "runtime")
        p_interaction = top_anova_p(anova_rows, "H1_ping", metric, "runtime:target_rps")
        eta_runtime = effect_eta(anova_rows, "H1_ping", metric, "runtime")
        lines.append("")
        lines.append(f"### {metric}")
        p_runtime_display = p_runtime if p_runtime is not None else float("nan")
        p_interaction_display = p_interaction if p_interaction is not None else float("nan")
        lines.append(
            f"- runtime effect: p={p_fmt(p_runtime_display)}, partial eta^2={fmt(eta_runtime, 4)}"
        )
        lines.append(f"- interaction runtime*target_rps: p={p_fmt(p_interaction_display)}")
        lines.extend(best_runtime_lines(descriptives, "H1_ping", metric, direction))
    lines.append("")
    lines.append("## H2 / databaze")
    for analysis in ["H2_read", "H2_write"]:
        label = "read" if analysis.endswith("read") else "write"
        lines.append("")
        lines.append(f"### {label}")
        for metric, direction in [
            ("db_p99_latency_ms", "lower"),
            ("db_ttfb_p99_ms", "lower"),
            ("average_io_rps", "higher"),
        ]:
            p_runtime = top_anova_p(anova_rows, analysis, metric, "runtime")
            p_interaction = top_anova_p(anova_rows, analysis, metric, "runtime:target_rps")
            eta_runtime = effect_eta(anova_rows, analysis, metric, "runtime")
            p_runtime_display = p_runtime if p_runtime is not None else float("nan")
            p_interaction_display = p_interaction if p_interaction is not None else float("nan")
            lines.append(
                f"- {metric}: runtime p={p_fmt(p_runtime_display)}, "
                f"partial eta^2={fmt(eta_runtime, 4)}, interaction p={p_fmt(p_interaction_display)}"
            )
            lines.extend(best_runtime_lines(descriptives, analysis, metric, direction))
    lines.append("")
    lines.append("## H3")
    lines.append("")
    lines.append("Primarni H3 pouziva `/ping`, tedy stejne vstupy jako H1, hlavne `p99_latency_ms`.")
    for analysis, heading in [
        ("H3_primary_ping", "primary ping"),
        ("H3_compute_supplement", "compute supplement"),
    ]:
        lines.append("")
        lines.append(f"### {heading}")
        for metric, direction in [("p99_latency_ms", "lower"), ("rps_mean", "higher")]:
            p_runtime = top_anova_p(anova_rows, analysis, metric, "runtime")
            p_interaction = top_anova_p(anova_rows, analysis, metric, "runtime:target_rps")
            eta_runtime = effect_eta(anova_rows, analysis, metric, "runtime")
            p_runtime_display = p_runtime if p_runtime is not None else float("nan")
            p_interaction_display = p_interaction if p_interaction is not None else float("nan")
            lines.append(
                f"- {metric}: runtime p={p_fmt(p_runtime_display)}, "
                f"partial eta^2={fmt(eta_runtime, 4)}, interaction p={p_fmt(p_interaction_display)}"
            )
            lines.extend(best_runtime_lines(descriptives, analysis, metric, direction))
    lines.append("")
    lines.append("## Poznamky k interpretaci")
    lines.append("")
    lines.append("- Pocet opakovani je n=3 na bunku, proto je vhodne interpretovat hlavne velke efekty a konzistentni smer rozdilu.")
    lines.append("- Pokud je interakce `runtime*target_rps` signifikantni, je dulezite cist rozdily hlavne po jednotlivych hladinach zateze.")
    lines.append("- `anova_posthoc_runtime_pairs.csv` ukazuje, ktere runtime dvojice se lisi v ramci konkretni zateze.")
    return "\n".join(lines) + "\n"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Provede ANOVA nad measurement-only tabulkami bakalářské práce."
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=ROOT / "anova_podkladova_data",
        help="Složka se vstupy h1, h2 a h3_compute.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=ROOT / "anova_vysledky",
        help="Složka pro nově vypočtené výsledky.",
    )
    return parser.parse_args()


def main() -> None:
    global DATA_DIR, OUT
    args = parse_args()
    DATA_DIR = args.data_dir if args.data_dir.is_absolute() else Path.cwd() / args.data_dir
    OUT = args.output_dir if args.output_dir.is_absolute() else Path.cwd() / args.output_dir
    OUT.mkdir(parents=True, exist_ok=True)

    anova_rows: list[dict[str, object]] = []
    one_way_rows: list[dict[str, object]] = []
    posthoc_rows: list[dict[str, object]] = []
    descriptive: list[dict[str, object]] = []
    warnings: list[dict[str, object]] = []

    for spec in TEST_SPECS:
        input_path = DATA_DIR / str(spec["file"])
        if not input_path.is_file():
            raise FileNotFoundError(f"Chybí vstupní soubor: {input_path}")
        rows = filter_rows(read_csv(input_path), spec["filter"])
        for metric, direction in spec["metrics"]:
            if not all(metric in row for row in rows):
                continue
            metric_rows = [row for row in rows if to_float(row.get(metric, "")) is not None]
            if not metric_rows:
                continue
            descriptive.extend(
                descriptive_rows(spec["analysis"], spec["hypothesis"], metric_rows, metric, direction)
            )
            try:
                anova_rows.extend(
                    two_way_anova(spec["analysis"], spec["hypothesis"], metric_rows, metric)
                )
            except ValueError as exc:
                warnings.append(
                    {
                        "analysis": spec["analysis"],
                        "hypothesis": spec["hypothesis"],
                        "metric": metric,
                        "warning": str(exc),
                    }
                )
            one_way_rows.extend(
                one_way_by_target(spec["analysis"], spec["hypothesis"], metric_rows, metric)
            )
            posthoc_rows.extend(
                posthoc_runtime_pairs(
                    spec["analysis"], spec["hypothesis"], metric_rows, metric, direction
                )
            )

    write_csv(OUT / "anova_descriptives.csv", descriptive)
    write_csv(OUT / "anova_two_way.csv", anova_rows)
    write_csv(OUT / "anova_one_way_by_target.csv", one_way_rows)
    write_csv(OUT / "anova_posthoc_runtime_pairs.csv", posthoc_rows)
    write_csv(OUT / "anova_warnings.csv", warnings)

    summary = make_markdown_summary(anova_rows, descriptive, posthoc_rows)
    if warnings:
        warning_lines = ["", "## Varovani", ""]
        for warning in warnings:
            warning_lines.append(
                f"- {warning['analysis']} / {warning['metric']}: {warning['warning']}"
            )
        summary += "\n".join(warning_lines) + "\n"
    (OUT / "anova_souhrn.md").write_text(summary, encoding="utf-8")

    for name in [
        "anova_descriptives.csv",
        "anova_two_way.csv",
        "anova_one_way_by_target.csv",
        "anova_posthoc_runtime_pairs.csv",
        "anova_warnings.csv",
        "anova_souhrn.md",
    ]:
        print(f"Written: {OUT / name}")


if __name__ == "__main__":
    main()
