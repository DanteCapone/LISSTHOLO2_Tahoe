# Render the parameterized R Markdown report from any working directory.
# Usage: Rscript render_analysis.R CONFIG.json [OTHER_CONFIG.json ...] [--output report.html]

file_arg <- grep("^--file=", commandArgs(FALSE), value = TRUE)
if (!length(file_arg)) stop("Run this file with Rscript")
script_dir <- dirname(normalizePath(sub("^--file=", "", file_arg[1]), winslash = "/"))
source(file.path(script_dir, "run_analysis.R"))
holo_require(c("rmarkdown", "knitr"))

# RStudio supplies Pandoc automatically; Quarto's bundled copy is also supported.
if (!rmarkdown::pandoc_available()) {
  quarto <- Sys.which("quarto")
  if (nzchar(quarto)) {
    folder <- file.path(dirname(quarto), "tools")
    if (file.exists(file.path(folder, if (.Platform$OS.type == "windows") "pandoc.exe" else "pandoc")))
      Sys.setenv(RSTUDIO_PANDOC = folder)
  }
}
if (!rmarkdown::pandoc_available()) stop("Pandoc is required. Render in RStudio or install Quarto/Pandoc and add it to PATH.")
args <- commandArgs(trailingOnly = TRUE)
output <- NULL
position <- match("--output", args)
if (!is.na(position)) {
  if (position == length(args)) stop("--output requires a file path")
  output <- holo_resolve_path(args[position+1], getwd())
  args <- args[-c(position, position+1)]
}
configs <- if (length(args)) vapply(args, normalizePath, character(1), winslash = "/", mustWork = TRUE) else
  vapply(c("ltp_1782_058_0p5mm_resume.json", "ltp_1784_1785_0p5mm.json", "20261021_ltp_1788.json"),
    function(name) normalizePath(file.path(script_dir, "../../../configs", name), winslash = "/", mustWork = TRUE), character(1))
if (is.null(output)) output <- file.path(holo_load_config(configs[1])$figure_root, "R", "reports", "holo_particle_analysis.html")
dir.create(dirname(output), recursive = TRUE, showWarnings = FALSE)
rendered <- rmarkdown::render(file.path(script_dir, "analysis.Rmd"),
  params = list(configs = unname(configs)), output_file = basename(output), output_dir = dirname(output),
  knit_root_dir = script_dir, intermediates_dir = tempdir(),
  envir = new.env(parent = globalenv()), quiet = TRUE)
cat("Rendered report:", rendered, "\n")
