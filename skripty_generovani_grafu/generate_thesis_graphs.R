# Force a UTF-8 native locale before opening paths or Czech text. Some Windows
# R installations incorrectly start in the plain "C" locale.
if (.Platform$OS.type == "windows") {
  invisible(Sys.setlocale("LC_CTYPE", "English_United States.utf8"))
}

# Paths are configurable so the script can be published and run from any clone.
script_arg <- grep("^--file=", commandArgs(trailingOnly = FALSE), value = TRUE)
if (length(script_arg) == 0) {
  stop("Skript nelze lokalizovat. Spusťte jej pomocí Rscript.")
}
script_dir <- dirname(normalizePath(
  sub("^--file=", "", script_arg[[1]]),
  winslash = "/",
  mustWork = TRUE
))

cli_args <- commandArgs(trailingOnly = TRUE)
option_value <- function(name, default) {
  prefix <- paste0("--", name, "=")
  match <- cli_args[startsWith(cli_args, prefix)]
  if (length(match) == 0) default else sub(prefix, "", match[[1]], fixed = TRUE)
}

data_dir <- normalizePath(
  option_value("data-dir", file.path(script_dir, "..", "podkladova_data_grafu")),
  winslash = "/",
  mustWork = TRUE
)
output_dir <- normalizePath(
  option_value("output-dir", file.path(script_dir, "..", "vygenerovane_grafy")),
  winslash = "/",
  mustWork = FALSE
)
only <- option_value("only", "all")
if (!only %in% c("all", "resource-split")) {
  stop("Parametr --only musí být 'all' nebo 'resource-split'.")
}

boxplot_dir <- file.path(output_dir, "01_horizontalni_boxploty")
capacity_dir <- file.path(output_dir, "02_kapacitni_grafy")
resource_dir <- file.path(output_dir, "03_cpu_ram_nejvyssi_zatez")

dir.create(boxplot_dir, recursive = TRUE, showWarnings = FALSE)
dir.create(capacity_dir, recursive = TRUE, showWarnings = FALSE)
dir.create(resource_dir, recursive = TRUE, showWarnings = FALSE)

runtime_order <- c("node", "deno", "bun")
runtime_colors <- c(node = "#4C78A8", deno = "#59A14F", bun = "#F28E2B")
runtime_labels <- c(node = "Node.js", deno = "Deno", bun = "Bun")

scenario_labels <- c(
  get_ping = "GET /ping",
  get_items = "GET /items",
  post_items = "POST /items",
  get_compute = "GET /compute"
)

open_png <- function(path, width, height, res = 180) {
  if (.Platform$OS.type == "windows") {
    png(filename = path, width = width, height = height, res = res, type = "windows", bg = "white")
  } else if (capabilities("cairo")) {
    png(filename = path, width = width, height = height, res = res, type = "cairo-png", bg = "white")
  } else {
    png(filename = path, width = width, height = height, res = res, bg = "white")
  }
}

open_pdf <- function(path, width, height) {
  if (capabilities("cairo")) {
    cairo_pdf(filename = path, width = width, height = height, family = "sans")
  } else {
    pdf(file = path, width = width, height = height)
  }
}

numeric_pad <- function(values, fraction = 0.12) {
  value_range <- range(values, na.rm = TRUE)
  padding <- diff(value_range) * fraction
  if (!is.finite(padding) || padding == 0) {
    padding <- max(abs(value_range), 1) * 0.08
  }
  c(value_range[1] - padding, value_range[2] + padding)
}

horizontal_values <- function(data, metric_column = "value") {
  # Reverse order so Node.js appears at the top of the horizontal chart.
  runtimes <- rev(runtime_order)
  values <- list()
  colors <- character()
  labels <- character()
  for (runtime in runtimes) {
    runtime_values <- as.numeric(data[data$runtime == runtime, metric_column])
    runtime_values <- runtime_values[is.finite(runtime_values)]
    if (length(runtime_values) == 0) next
    values[[runtime]] <- runtime_values
    colors <- c(colors, runtime_colors[[runtime]])
    labels <- c(labels, runtime_labels[[runtime]])
  }
  list(values = values, colors = colors, labels = labels)
}

draw_horizontal_boxplot <- function(data, title_text, axis_label, show_note = TRUE) {
  prepared <- horizontal_values(data)
  all_values <- unlist(prepared$values, use.names = FALSE)

  par(mar = c(6.0, 6.8, 4.2, 1.5), xpd = FALSE)
  boxplot(
    prepared$values,
    horizontal = TRUE,
    names = prepared$labels,
    col = prepared$colors,
    border = "#333333",
    las = 1,
    cex.axis = 0.92,
    main = title_text,
    xlab = axis_label,
    # In base R bxp(), the data-axis limit is supplied as ylim when the
    # orientation is horizontal; it is swapped internally to the x-axis.
    ylim = numeric_pad(all_values),
    outline = TRUE
  )
  grid(nx = NULL, ny = NA, col = "#E4E4E4")
  stripchart(
    prepared$values,
    vertical = FALSE,
    method = "jitter",
    jitter = 0.08,
    at = seq_along(prepared$values),
    pch = 16,
    cex = 0.95,
    col = "#222222AA",
    add = TRUE
  )
  if (show_note) {
    mtext(
      "Body představují tři nezávislé ostré běhy.",
      side = 1,
      line = 4.4,
      cex = 0.76
    )
  }
}

boxplot_data <- read.csv(
  file.path(data_dir, "boxplot_final_long.csv"),
  stringsAsFactors = FALSE,
  fileEncoding = "UTF-8"
)

used_boxplot_ids <- c(
  "get_ping_p99_latency_ms",
  "get_ping_rps_mean",
  "get_items_db_p99_latency_ms",
  "get_items_db_ttfb_p99_ms",
  "post_items_db_p99_latency_ms",
  "post_items_db_ttfb_p99_ms",
  "get_compute_p99_latency_ms",
  "get_compute_rps_mean"
)

set.seed(20260624)
if (only == "all") for (plot_id in unique(boxplot_data$plot_id)) {
  plot_rows <- boxplot_data[boxplot_data$plot_id == plot_id, ]
  targets <- sort(unique(plot_rows$target_rps))
  keep_output <- plot_id %in% used_boxplot_ids
  plot_output_dir <- if (keep_output) boxplot_dir else tempdir()
  for (target_index in seq_along(targets)) {
    target <- targets[target_index]
    target_rows <- plot_rows[plot_rows$target_rps == target, ]
    title_text <- paste0(target_rows$scenario_label[1], " — ", target, " cílových RPS")
    axis_label <- target_rows$axis_label[1]
    output_name <- sprintf("%s__%02d_%d_RPS", plot_id, target_index, target)

    png_path <- file.path(plot_output_dir, paste0(output_name, ".png"))
    pdf_path <- file.path(plot_output_dir, paste0(output_name, ".pdf"))

    open_png(png_path, 1600, 900)
    draw_horizontal_boxplot(target_rows, title_text, axis_label)
    dev.off()

    open_pdf(pdf_path, 9.2, 5.3)
    draw_horizontal_boxplot(target_rows, title_text, axis_label)
    dev.off()

    if (!keep_output) unlink(c(png_path, pdf_path))
  }
}

capacity_data <- read.csv(
  file.path(data_dir, "capacity_curves.csv"),
  stringsAsFactors = FALSE,
  fileEncoding = "UTF-8"
)
boundary_data <- read.csv(
  file.path(data_dir, "capacity_boundaries.csv"),
  stringsAsFactors = FALSE,
  fileEncoding = "UTF-8"
)

draw_capacity_plot <- function(scenario, runtime) {
  scenario_rows <- capacity_data[capacity_data$scenario == scenario, ]
  scenario_boundaries <- boundary_data[boundary_data$scenario == scenario, ]
  rows <- scenario_rows[scenario_rows$runtime == runtime, ]
  rows <- rows[order(rows$achieved_rps), ]
  boundary <- scenario_boundaries[scenario_boundaries$runtime == runtime, ][1, ]
  max_x <- max(scenario_rows$achieved_rps, na.rm = TRUE) * 1.06
  y_values <- scenario_rows$p99_latency_ms
  y_limits <- range(y_values[y_values > 0], na.rm = TRUE)
  y_limits <- c(y_limits[1] / 1.18, y_limits[2] * 1.18)
  lower_bound <- boundary$boundary_status == "lower_bound_highest_tested"
  boundary_symbol <- if (lower_bound) "≥" else "≈"
  boundary_label <- sprintf(
    "Kapacitní hranice %s %.0f dosažených RPS",
    boundary_symbol,
    boundary$boundary_achieved_rps
  )

  old_par <- par(no.readonly = TRUE)
  on.exit(par(old_par))
  par(mar = c(6.2, 6.3, 5.2, 1.6), oma = c(1.8, 0, 0, 0))

  plot(
    rows$achieved_rps,
    rows$p99_latency_ms,
    type = "n",
    xlim = c(0, max_x),
    ylim = y_limits,
    log = "y",
    xlab = "Skutečně dosažené RPS",
    ylab = "P99 latence [ms] — logaritmická osa",
    main = paste0(
      scenario_labels[[scenario]], " — ", runtime_labels[[runtime]],
      "\n", boundary_label
    ),
    las = 1,
    cex.axis = 1.1,
    cex.lab = 1.15,
    cex.main = 1.25
  )
  grid(nx = NULL, ny = NULL, col = "#E4E4E4")
  lines(
    rows$achieved_rps,
    rows$p99_latency_ms,
    type = "o",
    pch = 16,
    lwd = 2.4,
    cex = 1.05,
    col = runtime_colors[[runtime]]
  )
  abline(
    v = boundary$boundary_achieved_rps,
    lty = 2,
    lwd = 2.2,
    col = runtime_colors[[runtime]]
  )
  mtext(
    "Měřené body; přerušovaná čára označuje kapacitní hranici.",
    outer = TRUE,
    side = 1,
    line = 0.25,
    cex = 0.82
  )
}

if (only == "all") for (scenario in names(scenario_labels)) {
  scenario_dir <- file.path(capacity_dir, scenario)
  dir.create(scenario_dir, recursive = TRUE, showWarnings = FALSE)

  for (runtime in runtime_order) {
    output_name <- paste0("kapacita_", scenario, "_", runtime, "_rps_vs_p99")

    open_png(file.path(scenario_dir, paste0(output_name, ".png")), 1800, 1200)
    draw_capacity_plot(scenario, runtime)
    dev.off()

    open_pdf(file.path(scenario_dir, paste0(output_name, ".pdf")), 10, 6.67)
    draw_capacity_plot(scenario, runtime)
    dev.off()
  }
}

resource_data <- read.csv(
  file.path(data_dir, "resource_high_load.csv"),
  stringsAsFactors = FALSE,
  fileEncoding = "UTF-8"
)

draw_resource_plot <- function(scenario) {
  scenario_rows <- resource_data[resource_data$scenario == scenario, ]
  target <- unique(scenario_rows$target_rps)[1]
  scenario_label <- unique(scenario_rows$scenario_label)[1]

  old_par <- par(no.readonly = TRUE)
  on.exit(par(old_par))
  par(mfrow = c(1, 2), mar = c(5.8, 6.5, 4.2, 1.1), oma = c(2.0, 0, 3.3, 0))

  for (metric in c("cpu_avg_pct", "ram_avg_pct")) {
    metric_rows <- scenario_rows[scenario_rows$metric == metric, ]
    metric_title <- if (metric == "cpu_avg_pct") "CPU" else "RAM"
    draw_horizontal_boxplot(
      metric_rows,
      metric_title,
      metric_rows$metric_label[1],
      show_note = FALSE
    )
  }

  mtext(
    paste0(scenario_label, " — nejvyšší ostrá zátěž (", target, " cílových RPS)"),
    outer = TRUE,
    side = 3,
    line = 1.2,
    cex = 1.2,
    font = 2
  )
  mtext(
    "CPU i RAM jsou průměry v 180s měřicí fázi; každý bod představuje jeden běh.",
    outer = TRUE,
    side = 1,
    line = 0.3,
    cex = 0.72
  )
}

draw_single_resource_plot <- function(scenario, metric) {
  scenario_rows <- resource_data[
    resource_data$scenario == scenario & resource_data$metric == metric,
  ]
  target <- unique(scenario_rows$target_rps)[1]
  scenario_label <- unique(scenario_rows$scenario_label)[1]
  metric_title <- if (metric == "cpu_avg_pct") "CPU" else "RAM"

  old_par <- par(no.readonly = TRUE)
  on.exit(par(old_par))
  par(mar = c(6.4, 6.8, 5.1, 1.5), oma = c(1.6, 0, 0, 0))
  draw_horizontal_boxplot(
    scenario_rows,
    paste0(
      scenario_label, " — ", metric_title,
      " při nejvyšší zátěži (", target, " cílových RPS)"
    ),
    scenario_rows$metric_label[1],
    show_note = FALSE
  )
  mtext(
    "Průměr v 180s měřicí fázi; každý bod představuje jeden ostrý běh.",
    outer = TRUE,
    side = 1,
    line = 0.25,
    cex = 0.78
  )
}

if (only == "all") {
  for (scenario in unique(resource_data$scenario)) {
    output_name <- paste0("cpu_ram_", scenario, "_nejvyssi_zatez")

    open_png(file.path(resource_dir, paste0(output_name, ".png")), 2100, 920)
    draw_resource_plot(scenario)
    dev.off()

    open_pdf(file.path(resource_dir, paste0(output_name, ".pdf")), 11.8, 5.4)
    draw_resource_plot(scenario)
    dev.off()
  }
}

for (scenario in unique(resource_data$scenario)) {
  for (metric in c("cpu_avg_pct", "ram_avg_pct")) {
    metric_name <- if (metric == "cpu_avg_pct") "cpu" else "ram"
    output_name <- paste0(metric_name, "_", scenario, "_nejvyssi_zatez.png")
    # A per-figure seed makes the split PNG byte-reproducible in both modes.
    split_seed <- 20260704 + match(scenario, unique(resource_data$scenario)) * 10 +
      match(metric, c("cpu_avg_pct", "ram_avg_pct"))
    set.seed(split_seed)
    open_png(file.path(resource_dir, output_name), 1600, 1000)
    draw_single_resource_plot(scenario, metric)
    dev.off()
  }
}

cat("Final graphs generated in:\n")
cat(output_dir)
cat("\n")
