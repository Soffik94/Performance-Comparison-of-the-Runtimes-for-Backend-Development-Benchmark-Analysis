#!/usr/bin/env Rscript

# Čtyři samostatné grafy pro kapitolu "Pokročilé měření přístupu do databáze".
# GET /items, POST /items, DB P99 a DB TTFB jsou uloženy do samostatných PNG
# a PDF. Body jsou jednotlivé ostré běhy, svislé úsečky jejich rozsah a
# spojnice medián.

if (.Platform$OS.type == "windows") {
  invisible(Sys.setlocale("LC_CTYPE", "English_United States.utf8"))
}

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
chapter_dir <- file.path(output_dir, "04_pokrocila_db_analyza")
dir.create(chapter_dir, recursive = TRUE, showWarnings = FALSE)

input_path <- file.path(data_dir, "h2_anova_measurement_only.csv")

if (!file.exists(input_path)) {
  stop(sprintf("Vstupní soubor nebyl nalezen: %s", input_path))
}

data <- read.csv(
  input_path,
  stringsAsFactors = FALSE,
  check.names = FALSE,
  fileEncoding = "UTF-8"
)

required_columns <- c(
  "runtime",
  "target_rps",
  "run",
  "operation",
  "db_p99_latency_ms",
  "db_ttfb_p99_ms"
)
missing_columns <- setdiff(required_columns, names(data))

if (length(missing_columns) > 0) {
  stop(sprintf("Ve vstupu chybí sloupce: %s", paste(missing_columns, collapse = ", ")))
}

runtime_order <- c("node", "deno", "bun")
operation_order <- c("read", "write")
target_order <- c(1000, 2000, 3000)

data$target_rps <- as.integer(data$target_rps)
data$db_p99_latency_ms <- as.numeric(data$db_p99_latency_ms)
data$db_ttfb_p99_ms <- as.numeric(data$db_ttfb_p99_ms)

data <- data[
  data$runtime %in% runtime_order &
    data$operation %in% operation_order &
    data$target_rps %in% target_order,
  required_columns
]

if (nrow(data) != 54) {
  stop(sprintf("Očekáváno bylo 54 ostrých běhů, nalezeno: %d.", nrow(data)))
}

if (anyNA(data[c("db_p99_latency_ms", "db_ttfb_p99_ms")])) {
  stop("V některé ze zobrazených databázových metrik chybí hodnota.")
}

group_counts <- aggregate(
  run ~ operation + target_rps + runtime,
  data = data,
  FUN = length
)

if (nrow(group_counts) != 18 || any(group_counts$run != 3)) {
  stop("Každá kombinace scénáře, zátěže a runtime musí obsahovat právě tři běhy.")
}

runtime_colors <- c(
  node = "#4C78A8",
  deno = "#59A14F",
  bun = "#F28E2B"
)
runtime_labels <- c(node = "Node.js", deno = "Deno", bun = "Bun")
operation_labels <- c(read = "GET /items", write = "POST /items")
metric_labels <- c(
  db_p99_latency_ms = "DB P99 latence",
  db_ttfb_p99_ms = "DB TTFB P99"
)

runtime_offsets <- c(node = -0.16, deno = 0, bun = 0.16)
run_offsets <- c(`1` = -0.035, `2` = 0, `3` = 0.035)
panel_scales <- list(
  read = list(limits = c(1, 20), ticks = c(1, 2, 5, 10, 20)),
  write = list(limits = c(1, 500), ticks = c(1, 2, 5, 10, 20, 50, 100, 200, 500))
)

open_png <- function(path, width = 1800, height = 1100, res = 220) {
  if (.Platform$OS.type == "windows") {
    png(
      filename = path,
      width = width,
      height = height,
      res = res,
      type = "windows",
      bg = "white"
    )
  } else if (capabilities("cairo")) {
    png(
      filename = path,
      width = width,
      height = height,
      res = res,
      type = "cairo-png",
      bg = "white"
    )
  } else {
    png(filename = path, width = width, height = height, res = res, bg = "white")
  }
}

open_pdf <- function(path, width = 9.2, height = 5.8) {
  if (capabilities("cairo")) {
    cairo_pdf(filename = path, width = width, height = height, family = "sans")
  } else {
    pdf(file = path, width = width, height = height)
  }
}

draw_panel <- function(operation, metric) {
  panel_data <- data[data$operation == operation, ]
  x_positions <- seq_along(target_order)
  scale <- panel_scales[[operation]]

  plot(
    NA,
    NA,
    xlim = c(0.63, 3.37),
    ylim = scale$limits,
    log = "y",
    axes = FALSE,
    xlab = "",
    ylab = "",
    main = sprintf("%s — %s", operation_labels[[operation]], metric_labels[[metric]]),
    cex.main = 1.22,
    font.main = 2
  )

  abline(h = scale$ticks, col = "#E3E3E3", lwd = 0.8)
  abline(v = x_positions, col = "#EEEEEE", lwd = 0.8)
  axis(1, at = x_positions, labels = target_order, cex.axis = 0.88)
  axis(2, at = scale$ticks, labels = scale$ticks, las = 1, cex.axis = 0.92)
  box(col = "#666666")

  for (runtime in runtime_order) {
    medians <- numeric(length(target_order))
    median_x <- x_positions + runtime_offsets[[runtime]]

    for (target_index in seq_along(target_order)) {
      target <- target_order[[target_index]]
      group <- panel_data[
        panel_data$runtime == runtime & panel_data$target_rps == target,
      ]
      group <- group[order(group$run), ]
      values <- group[[metric]]
      center_x <- median_x[[target_index]]
      medians[[target_index]] <- median(values)

      segments(
        center_x,
        min(values),
        center_x,
        max(values),
        col = adjustcolor(runtime_colors[[runtime]], alpha.f = 0.68),
        lwd = 4
      )

      point_x <- center_x + unname(run_offsets[as.character(group$run)])
      points(
        point_x,
        values,
        pch = 21,
        cex = 0.88,
        lwd = 1,
        col = runtime_colors[[runtime]],
        bg = adjustcolor(runtime_colors[[runtime]], alpha.f = 0.30)
      )
    }

    lines(
      median_x,
      medians,
      col = runtime_colors[[runtime]],
      lwd = 2.3
    )
    points(
      median_x,
      medians,
      pch = 23,
      cex = 1.05,
      lwd = 1.1,
      col = "white",
      bg = runtime_colors[[runtime]]
    )
  }

  if (operation == "write") {
    node_high <- panel_data[
      panel_data$runtime == "node" & panel_data$target_rps == 3000,
      metric
    ]
    maximum <- max(node_high)
    text(
      3 + runtime_offsets[["node"]],
      maximum,
      labels = sprintf("%.0f ms", maximum),
      pos = 3,
      offset = 0.35,
      cex = 0.72,
      col = runtime_colors[["node"]]
    )
  }

  legend(
    "topleft",
    inset = 0.025,
    legend = unname(runtime_labels[runtime_order]),
    col = unname(runtime_colors[runtime_order]),
    lwd = 2.5,
    pch = 23,
    pt.bg = unname(runtime_colors[runtime_order]),
    pt.cex = 1.05,
    bty = "n",
    cex = 0.92,
    title = "Runtime"
  )
}

draw_figure <- function(operation, metric) {
  old_par <- par(no.readonly = TRUE)
  on.exit(par(old_par), add = TRUE)

  par(
    mar = c(6.2, 6.2, 4.2, 1.5),
    oma = c(0.5, 0.5, 0.5, 0.5),
    mgp = c(2.5, 0.75, 0),
    tcl = -0.25,
    family = "sans"
  )

  draw_panel(operation, metric)
  mtext(
    "Cílová zátěž [RPS]",
    side = 1,
    line = 3.0,
    cex = 1.02
  )
  mtext(
    "Body = 3 ostré běhy; úsečka = min–max; kosočtverec a spojnice = medián. Osa Y je logaritmická.",
    side = 1,
    line = 4.7,
    cex = 0.78,
    col = "#444444"
  )
  mtext(
    "Latence [ms] — logaritmická osa",
    side = 2,
    line = 3.7,
    cex = 1.02
  )
}

output_specs <- data.frame(
  operation = c("read", "read", "write", "write"),
  metric = c(
    "db_p99_latency_ms",
    "db_ttfb_p99_ms",
    "db_p99_latency_ms",
    "db_ttfb_p99_ms"
  ),
  filename = c(
    "db_latence_get_items_p99",
    "db_latence_get_items_ttfb_p99",
    "db_latence_post_items_p99",
    "db_latence_post_items_ttfb_p99"
  ),
  stringsAsFactors = FALSE
)

for (index in seq_len(nrow(output_specs))) {
  operation <- output_specs$operation[[index]]
  metric <- output_specs$metric[[index]]
  output_stem <- file.path(chapter_dir, output_specs$filename[[index]])

  open_png(paste0(output_stem, ".png"))
  draw_figure(operation, metric)
  dev.off()

  open_pdf(paste0(output_stem, ".pdf"))
  draw_figure(operation, metric)
  dev.off()

  message(sprintf("Vytvořeno: %s.png", output_stem))
  message(sprintf("Vytvořeno: %s.pdf", output_stem))
}
