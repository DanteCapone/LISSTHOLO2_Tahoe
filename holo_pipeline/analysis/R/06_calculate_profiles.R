# Step 06: read complete particle/frame CSVs and calculate depth profiles in R.
# All detected ROIs are retained. Size classes affect summaries, not row retention.

holo_group_columns <- c(
  "deployment_key", "deployment_label", "series_key", "series_label", "system",
  "site", "deployment_date", "deployment_id", "cast_id"
)

holo_require <- function(packages) {
  missing <- packages[!vapply(packages, requireNamespace, logical(1), quietly = TRUE)]
  if (length(missing)) stop("Install required R packages: ", paste(missing, collapse = ", "))
}

holo_slug <- function(value) {
  value <- gsub("[^a-z0-9_-]+", "_", tolower(as.character(value)))
  gsub("^_+|_+$", "", value)
}

holo_size_labels <- function(edges) {
  values <- vapply(edges, format, character(1), trim = TRUE, scientific = FALSE)
  c(paste0(head(values, -1), "-", tail(values, -1)), paste0(">", tail(values, 1)))
}

holo_options <- function(values = list()) {
  defaults <- list(size_edges_um = c(20, 50, 100, 200), depth_bin_m = 1,
    aggregate_cutoff_um = 500, show_aggregate_stars = TRUE, top_mosaic_n = 50L,
    top_depth_images_n = 10L, comparison_layout = "facet", hologram_volume_l = 0.001855)
  options <- utils::modifyList(defaults, values %||% list())
  options$size_edges_um <- as.numeric(unlist(options$size_edges_um))
  stopifnot(length(options$size_edges_um) >= 2L,
    all(is.finite(options$size_edges_um)), options$size_edges_um[1] >= 0,
    all(diff(options$size_edges_um) > 0), options$depth_bin_m > 0,
    options$hologram_volume_l > 0, options$aggregate_cutoff_um > 0,
    options$top_mosaic_n >= 1, options$top_mosaic_n <= 50,
    options$top_depth_images_n >= 1, options$top_depth_images_n <= 10)
  options
}

holo_resolve_path <- function(path, base) {
  if (!grepl("^(/|[A-Za-z]:[/\\\\]|\\\\\\\\)", path)) path <- file.path(base, path)
  normalizePath(path, winslash = "/", mustWork = FALSE)
}

holo_read_csv <- function(path) {
  header <- names(utils::read.csv(path, nrows = 0, check.names = FALSE))
  ids <- intersect(header, c(holo_group_columns, "frame", "raw_path", "mosaic_path", "stats_path"))
  classes <- rep(NA_character_, length(header)); names(classes) <- header
  classes[ids] <- "character"
  utils::read.csv(path, check.names = FALSE, stringsAsFactors = FALSE,
    colClasses = classes, na.strings = c("", "NA", "NaN", "nan"))
}

holo_load_config <- function(path) {
  holo_require(c("jsonlite", "dplyr", "tidyr"))
  path <- normalizePath(path, winslash = "/", mustWork = TRUE)
  config <- jsonlite::fromJSON(path, simplifyVector = FALSE)
  config$analysis <- holo_options(config$analysis)
  base <- dirname(path)
  config$processed_root <- holo_resolve_path(config$processed_root %||% "../processed_data", base)
  config$figure_root <- holo_resolve_path(config$figure_root %||% "../figures", base)
  config$config_path <- path
  for (index in seq_along(config$deployments)) {
    dep <- config$deployments[[index]]
    dep$system <- holo_slug(dep$system); dep$site <- holo_slug(dep$site)
    dep$date <- as.character(dep$date); dep$deployment_id <- as.character(dep$deployment_id)
    dep$key <- paste(dep$system, dep$site, dep$date, dep$deployment_id, sep = "__")
    dep$label <- dep$label %||% paste(toupper(dep$site), dep$date)
    dep$processed_dir <- file.path(config$processed_root, dep$system, dep$site, dep$date)
    dep$figure_dir <- file.path(config$figure_root, dep$system, dep$site, dep$date, "R")
    config$deployments[[index]] <- dep
  }
  config
}

`%||%` <- function(value, default) if (is.null(value)) default else value

holo_read_inputs <- function(config, deployment) {
  # 06.1 Use complete processing products; never fall back to a filtered table.
  folder <- file.path(deployment$processed_dir, "summaries")
  first_existing <- function(names) {
    paths <- file.path(folder, names); found <- paths[file.exists(paths)]
    if (!length(found)) stop("Missing complete compiled tables in ", folder,
      ". Run lisst-holo CONFIG --stage compile first.")
    found[1]
  }
  particle_path <- first_existing(c("particles_compiled_downcast_raw.csv", "particles_compiled_downcast_all.csv"))
  frame_path <- first_existing(c("frames_processed_downcast.csv", "frames_in_analysis_downcast_all.csv"))
  particles <- holo_read_csv(particle_path); frames <- holo_read_csv(frame_path)
  required_frames <- c(holo_group_columns, "frame", "depth_m")
  required_particles <- c("frame", "roi_index", "equivalent_diameter_area", "solidity")
  missing <- c(setdiff(required_frames, names(frames)), setdiff(required_particles, names(particles)))
  if (length(missing)) stop("Missing compiled columns: ", paste(unique(missing), collapse = ", "))
  if (!nrow(frames)) stop("No processed frames in ", frame_path)
  if (anyDuplicated(frames$frame) || anyDuplicated(particles[c("frame", "roi_index")]))
    stop("Duplicate frame/ROI identities in compiled inputs")
  if (any(!particles$frame %in% frames$frame)) stop("Particles reference unprocessed frames")
  if (any(!is.finite(particles$equivalent_diameter_area) | particles$equivalent_diameter_area <= 0))
    stop("Compiled diameters must be finite and positive; rerun the Python compile stage")
  # Ignore historical artifact flags and use frame metadata as the authority.
  particles <- particles[, !startsWith(names(particles), "artifact_"), drop = FALSE]
  frames <- frames[, !startsWith(names(frames), "artifact_"), drop = FALSE]
  if (any(!is.finite(frames$depth_m))) stop("Processed frame depths must be finite")
  match_frame <- match(particles$frame, frames$frame)
  for (name in c(holo_group_columns, "depth_m")) particles[[name]] <- frames[[name]][match_frame]
  for (kind in c("particles", "frames")) {
    table <- get(kind)
    table$depth_bin_lower_m <- floor(table$depth_m / config$analysis$depth_bin_m) * config$analysis$depth_bin_m
    table$depth_bin_center_m <- table$depth_bin_lower_m + config$analysis$depth_bin_m / 2
    assign(kind, table)
  }
  particles$size_class <- cut(particles$equivalent_diameter_area,
    breaks = c(config$analysis$size_edges_um, Inf), labels = holo_size_labels(config$analysis$size_edges_um),
    right = TRUE, include.lowest = TRUE)
  metadata_path <- file.path(folder, "frame_metadata.csv")
  selected_count <- NA_integer_
  if (file.exists(metadata_path)) {
    metadata <- holo_read_csv(metadata_path)
    if ("selected_for_processing" %in% names(metadata))
      selected_count <- sum(tolower(as.character(metadata$selected_for_processing)) == "true", na.rm = TRUE)
  }
  list(particles = particles, frames = frames, particle_path = particle_path,
    frame_path = frame_path, n_selected_frames = selected_count)
}

holo_build_profiles <- function(particles, frames, options) {
  holo_require(c("dplyr", "tidyr"))
  # 06.2 Count every processed frame, including empty frames, as sampled volume.
  depth_keys <- c(holo_group_columns, "depth_bin_lower_m", "depth_bin_center_m")
  count_keys <- c(depth_keys, "size_class")
  sampled <- dplyr::count(frames, dplyr::across(dplyr::all_of(depth_keys)), name = "n_holograms")
  sized <- particles[!is.na(particles$size_class), , drop = FALSE]
  sized$size_class <- as.character(sized$size_class)
  grid <- tidyr::crossing(sampled, size_class = holo_size_labels(options$size_edges_um))
  counts <- dplyr::count(sized, dplyr::across(dplyr::all_of(count_keys)), name = "n_particles")
  concentration <- dplyr::left_join(grid, counts, by = count_keys)
  concentration$n_particles[is.na(concentration$n_particles)] <- 0L
  concentration$sampled_volume_l <- concentration$n_holograms * options$hologram_volume_l
  concentration$value <- concentration$n_particles / concentration$sampled_volume_l
  concentration$sd <- NA_real_; concentration$se <- NA_real_
  # 06.3 Match Python's sample SD, missing-value counts, and standard errors.
  mean_or_na <- function(x) if (all(is.na(x))) NA_real_ else mean(x, na.rm = TRUE)
  mean_size <- sized |>
    dplyr::group_by(dplyr::across(dplyr::all_of(count_keys))) |>
    dplyr::summarise(value = mean_or_na(.data$equivalent_diameter_area),
      sd = stats::sd(.data$equivalent_diameter_area, na.rm = TRUE),
      n_particles = dplyr::n(), .groups = "drop")
  mean_solidity <- sized |>
    dplyr::group_by(dplyr::across(dplyr::all_of(count_keys))) |>
    dplyr::summarise(value = mean_or_na(.data$solidity),
      sd = stats::sd(.data$solidity, na.rm = TRUE),
      n_particles = sum(!is.na(.data$solidity)), .groups = "drop")
  mean_size$se <- mean_size$sd / sqrt(mean_size$n_particles)
  mean_solidity$se <- mean_solidity$sd / sqrt(mean_solidity$n_particles)
  mean_size <- dplyr::left_join(grid, mean_size, by = count_keys)
  mean_solidity <- dplyr::left_join(grid, mean_solidity, by = count_keys)
  # 06.4 Relative abundance uses only configured size classes; ROI rows stay intact.
  abundance <- counts |>
    dplyr::group_by(dplyr::across(dplyr::all_of(c(holo_group_columns, "depth_bin_lower_m")))) |>
    dplyr::mutate(value = 100 * .data$n_particles / sum(.data$n_particles)) |>
    dplyr::ungroup()
  large <- particles[particles$equivalent_diameter_area > options$aggregate_cutoff_um, , drop = FALSE]
  aggregate <- large |>
    dplyr::group_by(dplyr::across(dplyr::all_of(depth_keys))) |>
    dplyr::summarise(n_particles = dplyr::n(),
      mean_size_um = mean_or_na(.data$equivalent_diameter_area),
      max_size_um = if (dplyr::n()) max(.data$equivalent_diameter_area) else NA_real_,
      mean_solidity = mean_or_na(.data$solidity),
      .groups = "drop")
  aggregate <- dplyr::left_join(sampled, aggregate, by = depth_keys)
  aggregate$n_particles[is.na(aggregate$n_particles)] <- 0L
  aggregate$sampled_volume_l <- aggregate$n_holograms * options$hologram_volume_l
  aggregate$number_concentration_l <- aggregate$n_particles / aggregate$sampled_volume_l
  list(number_concentration = concentration, mean_size = mean_size,
    mean_solidity = mean_solidity, relative_abundance = abundance, aggregate = aggregate)
}

holo_export_tables <- function(inputs, profiles, deployment, options) {
  # 06.5 Keep R outputs separate so Python products and EcoTaxa IDs remain stable.
  folder <- file.path(deployment$processed_dir, "analysis_R", "tables")
  dir.create(folder, recursive = TRUE, showWarnings = FALSE)
  write_csv <- function(table, name) utils::write.csv(table, file.path(folder, name),
    row.names = FALSE, na = "", fileEncoding = "UTF-8")
  write_csv(inputs$particles, "particles_compiled_downcast.csv")
  write_csv(inputs$frames, "frames_in_analysis_downcast.csv")
  tag <- gsub("\\.", "p", format(options$depth_bin_m, trim = TRUE, scientific = FALSE))
  for (name in names(profiles)) write_csv(profiles[[name]], paste0(name, "_profiles_", tag, "m.csv"))
  folder
}
