# Run Steps 06-08 in R from complete Python processing products.
# Usage: Rscript run_analysis.R configs/deployment.json [configs/other.json ...]

holo_source_dir <- local({
  source_files <- vapply(sys.frames(), function(frame) if (is.null(frame$ofile)) "" else frame$ofile, character(1))
  if (any(nzchar(source_files))) dirname(normalizePath(tail(source_files[nzchar(source_files)], 1), winslash = "/"))
  else {
    file <- grep("^--file=", commandArgs(FALSE), value = TRUE)
    if (!length(file)) stop("Source run_analysis.R by its file path")
    dirname(normalizePath(sub("^--file=", "", file[1]), winslash = "/"))
  }
})
for (filename in c("06_calculate_profiles.R", "07_particle_images.R", "08_plot_results.R"))
  source(file.path(holo_source_dir, filename))

holo_run_analysis <- function(config_paths, only = NULL, make_images = TRUE, make_plots = TRUE, top_n = NULL) {
  configs <- lapply(config_paths, holo_load_config)
  if (!length(configs)) stop("Provide at least one workflow JSON configuration")
  signature <- function(options) jsonlite::toJSON(options[c("size_edges_um", "depth_bin_m", "hologram_volume_l", "aggregate_cutoff_um")], auto_unbox = TRUE, digits = NA)
  if (length(unique(vapply(configs, function(config) signature(config$analysis), character(1)))) > 1)
    stop("Combined reports require matching size classes, depth bins, sample volumes and aggregate thresholds")
  results <- list(); seen <- character()
  for (config in configs) for (deployment in config$deployments) {
    if (!is.null(only) && length(only) && !any(tolower(c(deployment$key, deployment$site, deployment$date)) %in% tolower(only))) next
    if (deployment$key %in% seen) next
    seen <- c(seen, deployment$key)
    options <- config$analysis
    if (!is.null(top_n)) { options$top_mosaic_n <- min(50L, as.integer(top_n)); options <- holo_options(options) }
    message("R analysis: ", deployment$label)
    inputs <- holo_read_inputs(config, deployment)
    profiles <- holo_build_profiles(inputs$particles, inputs$frames, options)
    tables <- holo_export_tables(inputs, profiles, deployment, options)
    selection <- if (make_images) holo_extract_particles(inputs$particles, deployment, options) else holo_rank_particles(inputs$particles, options$top_mosaic_n)
    plots <- file.path(deployment$figure_dir, "plots")
    if (make_plots) holo_plot_suite(profiles, inputs$particles,
      if (make_images) selection else data.frame(), options, plots, deployment$label)
    manifest <- list(deployment_key = deployment$key, label = deployment$label,
      n_particles = nrow(inputs$particles), n_processed_frames = nrow(inputs$frames),
      n_selected_frames = inputs$n_selected_frames,
      n_artifacts_removed = 0L, roi_retention_policy = "all_compiled_detections",
      size_edges_um = options$size_edges_um, depth_bin_m = options$depth_bin_m,
      hologram_volume_l = options$hologram_volume_l, aggregate_cutoff_um = options$aggregate_cutoff_um,
      particle_input = inputs$particle_path, frame_input = inputs$frame_path,
      input_md5 = as.list(tools::md5sum(c(inputs$particle_path, inputs$frame_path))),
      generated_at_utc = format(Sys.time(), tz = "UTC", usetz = TRUE),
      tables_dir = tables, plots_dir = plots, config_path = config$config_path,
      r_version = as.character(getRversion()), n_crop_failures = if (make_images) sum(selection$crop_status != "complete") else NA_integer_)
    jsonlite::write_json(manifest, file.path(deployment$processed_dir, "analysis_R", "analysis_run.json"),
      pretty = TRUE, auto_unbox = TRUE, na = "null", digits = NA)
    results[[deployment$key]] <- list(deployment = deployment, particles = inputs$particles,
      frames = inputs$frames, profiles = profiles, selection = selection, manifest = manifest,
      options = options, plots_dir = plots, tables_dir = tables)
  }
  if (!length(results)) stop("No deployments matched the requested selection")
  # Compare deployments using their complete per-deployment frame denominators.
  comparison_dir <- file.path(configs[[1]]$figure_root, "R", "comparisons")
  if (length(results) > 1L) {
    particles <- dplyr::bind_rows(lapply(results, `[[`, "particles"))
    frames <- dplyr::bind_rows(lapply(results, `[[`, "frames"))
    profiles <- holo_build_profiles(particles, frames, configs[[1]]$analysis)
    dir.create(comparison_dir, recursive = TRUE, showWarnings = FALSE)
    for (name in names(profiles)) utils::write.csv(profiles[[name]],
      file.path(comparison_dir, paste0("comparison_", name, ".csv")), row.names = FALSE, na = "")
    if (make_plots) holo_plot_suite(profiles, particles, data.frame(), configs[[1]]$analysis,
      comparison_dir, "HOLO deployment comparison", configs[[1]]$analysis$comparison_layout)
  }
  attr(results, "comparison_dir") <- comparison_dir
  message("R analysis complete: ", sum(vapply(results, function(result) nrow(result$particles), integer(1))), " ROIs retained")
  results
}

if (sys.nframe() == 0L) {
  args <- commandArgs(trailingOnly = TRUE)
  if (!length(args)) stop("Usage: Rscript run_analysis.R CONFIG.json [OTHER_CONFIG.json ...]")
  only <- character(); paths <- character(); index <- 1L
  while (index <= length(args)) {
    if (args[index] == "--only") {
      if (index == length(args)) stop("--only requires a deployment key, date or site")
      only <- c(only, args[index+1]); index <- index+2L
    } else { paths <- c(paths, args[index]); index <- index+1L }
  }
  invisible(holo_run_analysis(paths, only = if (length(only)) only else NULL))
}
