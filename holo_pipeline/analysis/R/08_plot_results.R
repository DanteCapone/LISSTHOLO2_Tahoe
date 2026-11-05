# Step 08: plot profiles, size distributions, and ranked particle images in R.

holo_size_palette <- c("#D55E00", "#CC79A7", "#0072B2", "#56B4E9", "#009E73", "#E69F00")

holo_save_plot <- function(plot, stem, width = 12, height = 7) {
  dir.create(dirname(stem), recursive = TRUE, showWarnings = FALSE)
  ggplot2::ggsave(paste0(stem, ".png"), plot, width = width, height = height, dpi = 300, bg = "white")
  ggplot2::ggsave(paste0(stem, ".pdf"), plot, width = width, height = height, device = grDevices::pdf)
}

holo_profile_plot <- function(profile, particles, concentration, options, metric, label, title, layout = "facet") {
  classes <- holo_size_labels(options$size_edges_um)
  profile$size_class <- factor(profile$size_class, levels = classes)
  profile <- dplyr::arrange(profile, .data$series_key, .data$size_class, .data$depth_bin_center_m)
  plot <- ggplot2::ggplot(profile,
      ggplot2::aes(x = .data$value, y = .data$depth_bin_center_m, color = .data$series_label, group = .data$series_key)) +
    ggplot2::geom_path(linewidth = .65, na.rm = TRUE) +
    ggplot2::geom_point(size = .8, na.rm = TRUE) +
    ggplot2::scale_y_reverse() + ggplot2::theme_bw(base_size = 11) +
    ggplot2::labs(x = label, y = "Depth (m)", color = "Deployment / cast", title = title)
  if (layout == "facet") plot <- plot + ggplot2::facet_grid(series_label ~ size_class, scales = "free_x")
  else plot <- plot + ggplot2::facet_wrap(~ size_class, nrow = 1, scales = "free_x")
  if (metric %in% c("mean_size", "mean_solidity")) {
    errors <- profile[is.finite(profile$se) & is.finite(profile$value), , drop = FALSE]
    plot <- plot + ggplot2::geom_segment(data = errors,
      ggplot2::aes(x = .data$value - .data$se, xend = .data$value + .data$se,
        yend = .data$depth_bin_center_m), alpha = .4, na.rm = TRUE)
  }
  if (metric == "mean_solidity") plot <- plot + ggplot2::coord_cartesian(xlim = c(0, 1))
  if (metric == "number_concentration" && isTRUE(options$show_aggregate_stars)) {
    stars <- particles[particles$equivalent_diameter_area > options$aggregate_cutoff_um & !is.na(particles$size_class), , drop = FALSE]
    stars$size_class <- as.character(stars$size_class)
    lookup <- unique(concentration[c("series_key", "size_class", "depth_bin_lower_m", "value")])
    stars <- dplyr::left_join(stars, lookup, by = c("series_key", "size_class", "depth_bin_lower_m"))
    stars$size_class <- factor(stars$size_class, levels = classes)
    if (nrow(stars)) plot <- plot + ggplot2::geom_point(data = stars,
      ggplot2::aes(x = .data$value, y = .data$depth_m), shape = 8, color = "#B2182B", size = 2, na.rm = TRUE)
  }
  plot
}

holo_distribution_plot <- function(particles, options, title) {
  sizes <- particles$equivalent_diameter_area
  if (!length(sizes)) return(ggplot2::ggplot() + ggplot2::labs(title = paste(title, "(no detections)")))
  lower <- max(1, min(sizes)); upper <- max(max(sizes), lower * 1.01)
  breaks <- exp(seq(log(lower), log(upper), length.out = 60))
  # Explicit counts avoid ggplot's scale transformation changing histogram bins.
  histograms <- lapply(unique(particles$series_key), function(series) {
    rows <- particles[particles$series_key == series, , drop = FALSE]
    values <- rows$equivalent_diameter_area
    values <- values[values >= lower & values <= upper]
    histogram <- graphics::hist(values, breaks = breaks, plot = FALSE, include.lowest = TRUE)
    data.frame(diameter_um = sqrt(head(breaks, -1) * tail(breaks, -1)),
      n_particles = histogram$counts, series_label = rows$series_label[1])
  })
  histogram <- dplyr::bind_rows(histograms)
  ggplot2::ggplot(histogram, ggplot2::aes(.data$diameter_um, .data$n_particles, color = .data$series_label)) +
    ggplot2::geom_step(linewidth = .75) + ggplot2::scale_x_log10() +
    ggplot2::geom_vline(xintercept = options$size_edges_um, linetype = "dashed", color = "gray60") +
    ggplot2::geom_vline(xintercept = options$aggregate_cutoff_um, linetype = "dotted", color = "#B2182B") +
    ggplot2::theme_bw(base_size = 11) + ggplot2::labs(x = "Equivalent spherical diameter (um)",
      y = "Particle count", color = "Deployment / cast", title = title)
}

holo_save_base <- function(draw, stem, width = 12.5, height = 8.5) {
  dir.create(dirname(stem), recursive = TRUE, showWarnings = FALSE)
  for (extension in c("png", "pdf")) {
    if (extension == "png") grDevices::png(paste0(stem, ".png"), width = width, height = height, units = "in", res = 180)
    else grDevices::pdf(paste0(stem, ".pdf"), width = width, height = height)
    tryCatch(draw(), finally = grDevices::dev.off())
  }
}

holo_place_thumbnails <- function(rows, anchors, width = .22, height = .15) {
  # Move colliding thumbnails in panel coordinates; leader lines keep true anchors.
  usr <- graphics::par("usr")
  points <- cbind((anchors[, 1]-usr[1])/diff(usr[1:2]), (anchors[, 2]-usr[3])/diff(usr[3:4]))
  offsets <- expand.grid(x = -6:6, y = -6:6)
  offsets <- offsets[order(offsets$x^2+offsets$y^2, abs(offsets$y), abs(offsets$x)), ]
  placed <- matrix(numeric(), ncol = 2)
  for (index in seq_len(nrow(rows))) {
    candidates <- cbind(pmin(1-width/2, pmax(width/2, points[index, 1]+offsets$x*width*.58)),
      pmin(1-height/2, pmax(height/2, points[index, 2]+offsets$y*height*.58)))
    penalty <- apply(candidates, 1, function(candidate) {
      overlap <- if (!nrow(placed)) 0 else sum(pmax(0, 1-abs(candidate[1]-placed[, 1])/width) * pmax(0, 1-abs(candidate[2]-placed[, 2])/height))
      overlap*1000 + sum(((candidate-points[index, ]) / c(width, height))^2)
    })
    center <- candidates[which.min(penalty), ]
    placed <- rbind(placed, center)
    x <- usr[1]+center[1]*diff(usr[1:2]); y <- usr[3]+center[2]*diff(usr[3:4])
    graphics::segments(anchors[index, 1], anchors[index, 2], x, y, col = "gray55")
    image <- magick::image_scale(magick::image_read(rows$crop_path[index]), "160x110")
    info <- magick::image_info(image); inches <- graphics::par("pin")
    physical_width <- min(width*inches[1], height*inches[2]*info$width/info$height)
    dx <- diff(usr[1:2])*physical_width/inches[1]
    dy <- diff(usr[3:4])*(physical_width*info$height/info$width)/inches[2]
    graphics::rasterImage(as.raster(image), x-dx/2, y-dy/2, x+dx/2, y+dy/2)
    graphics::rect(x-dx/2, y-dy/2, x+dx/2, y+dy/2, border = "gray40")
    graphics::text(x, y-dy*.46, sprintf("#%d  %.0f um", rows$rank[index], rows$equivalent_diameter_area[index]),
      cex = .68, col = "#B2182B", font = 2, adj = c(.5, 0))
  }
}

holo_particle_image_plots <- function(particles, selection, options, output_dir) {
  if (!nrow(selection)) return(invisible(NULL))
  holo_require("magick")
  for (series in unique(selection$series_key)) {
    top <- selection[selection$series_key == series & selection$crop_status == "complete" &
      selection$rank <= options$top_depth_images_n, , drop = FALSE]
    if (!nrow(top)) next
    data <- particles[particles$series_key == series, , drop = FALSE]
    for (metric in c("depth_m", "solidity")) {
      show <- top[is.finite(top[[metric]]), , drop = FALSE]
      valid <- data[is.finite(data[[metric]]), , drop = FALSE]
      if (!nrow(show) || !nrow(valid)) next
      stem <- if (metric == "depth_m") "largest_particle_images_by_depth_" else "particle_size_vs_solidity_"
      draw <- local({
        shown <- show; values <- valid; ymetric <- metric
        function() {
          graphics::layout(matrix(1:2, nrow = 1), widths = c(1.1, 1.9))
          graphics::par(mar = c(4, 4, 3, 1))
          limits <- if (ymetric == "solidity") c(0, 1) else {
            bounds <- range(values$depth_m); pad <- max(.5, diff(bounds)*.08)
            c(bounds[2]+pad, bounds[1]-pad)
          }
          graphics::plot(values$equivalent_diameter_area, values[[ymetric]], log = "x", ylim = limits,
            pch = 16, cex = .4, col = grDevices::adjustcolor("gray40", alpha.f = .18),
            xlab = "Equivalent spherical diameter (um)",
            ylab = if (ymetric == "depth_m") "Depth (m)" else "Solidity")
          if (isTRUE(options$show_aggregate_stars)) {
            aggregate <- values[values$equivalent_diameter_area > options$aggregate_cutoff_um, ]
            graphics::points(aggregate$equivalent_diameter_area, aggregate[[ymetric]], pch = 8, col = "#B2182B", cex = .8)
          }
          graphics::points(shown$equivalent_diameter_area, shown[[ymetric]], pch = 8, col = "#E69F00", cex = 1.3)
          graphics::grid(col = "gray90")
          columns <- min(4, nrow(shown)); x <- (seq_len(nrow(shown))-1) %% columns
          graphics::plot(x, shown[[ymetric]], xlim = c(-.6, columns-.4), ylim = limits,
            xaxt = "n", pch = 16, cex = .5, xlab = "Top 10 largest particles", ylab = "")
          graphics::grid(nx = NA, col = "gray90")
          holo_place_thumbnails(shown, cbind(x, shown[[ymetric]]))
          graphics::mtext(paste(shown$series_label[1], if (ymetric == "depth_m") "- largest particles by depth" else "- size and solidity"),
            side = 3, line = 1, cex = .95, font = 2)
        }
      })
      holo_save_base(draw, file.path(output_dir, paste0(stem, holo_slug(series))))
    }
  }
}

holo_plot_suite <- function(profiles, particles, selection, options, output_dir, title, layout = "facet") {
  holo_require("ggplot2")
  labels <- c(number_concentration = "Number concentration (particles/L)", mean_size = "Mean diameter (um)",
    mean_solidity = "Mean solidity", relative_abundance = "Relative abundance (%)")
  series_count <- max(1, length(unique(particles$series_key)))
  for (metric in names(labels)) {
    plot <- holo_profile_plot(profiles[[metric]], particles, profiles$number_concentration,
      options, metric, labels[[metric]], paste(title, gsub("_", " ", metric)), layout)
    holo_save_plot(plot, file.path(output_dir, paste0(metric, "_profiles_by_size_", layout)),
      width = 13, height = if (layout == "facet") max(4, series_count*3) else 6)
  }
  holo_save_plot(holo_distribution_plot(particles, options, paste(title, "particle size distribution")),
    file.path(output_dir, "particle_size_distribution"), 10, 6)
  holo_particle_image_plots(particles, selection, options, output_dir)
  invisible(output_dir)
}
