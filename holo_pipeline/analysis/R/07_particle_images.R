# Step 07: rank detected particles, crop focused mosaics, and make contact sheets.
# Crops inherit the existing reconstruction; this script does not refocus images.

holo_rank_particles <- function(particles, top_n = 50L) {
  if (!nrow(particles)) { particles$rank <- integer(); return(particles) }
  particles |>
    dplyr::arrange(.data$series_key, dplyr::desc(.data$equivalent_diameter_area),
      dplyr::desc(.data$solidity), .data$frame, .data$roi_index) |>
    dplyr::group_by(.data$series_key) |>
    dplyr::slice_head(n = as.integer(top_n)) |>
    dplyr::mutate(rank = dplyr::row_number()) |>
    dplyr::ungroup()
}

holo_contact_sheet <- function(rows, output, columns = 5L) {
  rows <- rows[rows$crop_status == "complete", , drop = FALSE]
  if (!nrow(rows)) return(invisible(NULL))
  nrows <- ceiling(nrow(rows) / columns)
  grDevices::png(output, width = columns * 220, height = nrows * 260)
  on.exit(grDevices::dev.off(), add = TRUE)
  graphics::par(mfrow = c(nrows, columns), mar = c(0, 0, 0, 0), xaxs = "i", yaxs = "i")
  for (index in seq_len(nrows * columns)) {
    graphics::plot.new(); graphics::plot.window(xlim = c(0, 1), ylim = c(0, 1))
    if (index > nrow(rows)) next
    row <- rows[index, ]
    image <- magick::image_scale(magick::image_read(row$crop_path), "210x210")
    info <- magick::image_info(image)
    width <- info$width / 220; height <- info$height / 260
    graphics::rasterImage(as.raster(image), (1-width)/2, .02, (1+width)/2, .02+height)
    graphics::text(.03, .97, sprintf("#%02d  %s r%d", row$rank, row$frame, row$roi_index), adj = c(0, 1), cex = .75)
    graphics::text(.03, .91, sprintf("%.0f um; depth %.1f m", row$equivalent_diameter_area, row$depth_m), adj = c(0, 1), cex = .75)
  }
  invisible(output)
}

holo_extract_particles <- function(particles, deployment, options, padding_px = 20L) {
  holo_require(c("dplyr", "magick"))
  # 07.1 Use the same deterministic per-series ranking as Python.
  selection <- holo_rank_particles(particles, options$top_mosaic_n)
  folder <- file.path(deployment$figure_dir, "particle_images")
  dir.create(folder, recursive = TRUE, showWarnings = FALSE)
  selection$crop_path <- rep(NA_character_, nrow(selection))
  selection$crop_status <- rep("mosaic_missing", nrow(selection))
  cache_path <- NULL; cache_image <- NULL
  # 07.2 Apply zero-based, bottom/right-exclusive bounding boxes with padding.
  for (index in seq_len(nrow(selection))) {
    row <- selection[index, ]
    if (!file.exists(row$mosaic_path)) next
    output <- file.path(folder, holo_slug(row$series_key), "rois",
      sprintf("largest_%03d_%s_r%04d.png", row$rank, row$frame, row$roi_index))
    dir.create(dirname(output), recursive = TRUE, showWarnings = FALSE)
    selection$crop_path[index] <- normalizePath(output, winslash = "/", mustWork = FALSE)
    selection$crop_status[index] <- tryCatch({
      if (!identical(cache_path, row$mosaic_path)) {
        cache_image <- magick::image_read(row$mosaic_path); cache_path <- row$mosaic_path
      }
      info <- magick::image_info(cache_image)
      top <- max(0L, as.integer(row[["bbox-0"]]) - padding_px)
      left <- max(0L, as.integer(row[["bbox-1"]]) - padding_px)
      bottom <- min(info$height, as.integer(row[["bbox-2"]]) + padding_px)
      right <- min(info$width, as.integer(row[["bbox-3"]]) + padding_px)
      if (bottom <= top || right <= left) stop("Invalid ROI bounds")
      geometry <- sprintf("%dx%d+%d+%d", right-left, bottom-top, left, top)
      image <- magick::image_crop(cache_image, geometry, repage = TRUE)
      image <- magick::image_convert(image, colorspace = "sRGB", type = "TrueColor", depth = 8)
      magick::image_write(image, output, format = "png")
      "complete"
    }, error = function(error) paste0("error: ", conditionMessage(error)))
  }
  # 07.3 Save outcomes for every selected ROI; missing mosaics do not remove data.
  utils::write.csv(selection, file.path(folder, "selection_manifest.csv"), row.names = FALSE, na = "")
  for (series in unique(selection$series_key)) {
    output <- file.path(folder, holo_slug(series), "mosaics", sprintf("largest_top_%d.png", options$top_mosaic_n))
    dir.create(dirname(output), recursive = TRUE, showWarnings = FALSE)
    holo_contact_sheet(selection[selection$series_key == series, ], output)
  }
  selection
}
