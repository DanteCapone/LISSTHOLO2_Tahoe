# Synthetic regression checks for ROI retention, frame volumes, statistics and crops.
# Run: Rscript holo_pipeline/analysis/R/tests/test_analysis.R [--render]
file_arg <- grep("^--file=", commandArgs(FALSE), value = TRUE)
test_dir <- dirname(normalizePath(sub("^--file=", "", file_arg[1]), winslash = "/"))
source(file.path(test_dir, "../run_analysis.R"))
holo_require(c("jsonlite", "dplyr", "tidyr", "magick", "ggplot2"))
temporary <- tempfile("holo_r_test_"); dir.create(temporary)
group <- list(deployment_key = "test__site__20260101__001", deployment_label = "Test site",
  series_key = "test__site__20260101__001::071", series_label = "Test site",
  system = "test", site = "site", deployment_date = "20260101", deployment_id = "001", cast_id = "071")
frames <- as.data.frame(lapply(group, function(x) rep(x, 4)), stringsAsFactors = FALSE)
frames$frame <- sprintf("071-%04d", 1:4); frames$depth_m <- c(1.2, 1.8, 2.2, 2.8)
frames$artifact_frame_excluded <- c(FALSE, FALSE, TRUE, FALSE)
particles <- frames[c(1, 1, 2, 3, 3), , drop = FALSE]
particles$roi_index <- 0:4; particles$equivalent_diameter_area <- c(20, 50, 75, 250, 650)
particles$solidity <- c(.8, .6, NA, .5, .7)
particles$artifact_keep <- c(TRUE, FALSE, FALSE, TRUE, TRUE)
particles$`bbox-0` <- 10; particles$`bbox-1` <- 20; particles$`bbox-2` <- 30; particles$`bbox-3` <- 50
mosaic <- file.path(temporary, "mosaic.png")
magick::image_write(magick::image_blank(120, 100, color = "white"), mosaic)
particles$mosaic_path <- mosaic
folder <- file.path(temporary, "processed/test/site/20260101/summaries")
dir.create(folder, recursive = TRUE)
utils::write.csv(particles, file.path(folder, "particles_compiled_downcast_raw.csv"), row.names = FALSE, na = "")
utils::write.csv(frames, file.path(folder, "frames_processed_downcast.csv"), row.names = FALSE)
utils::write.csv(data.frame(frame = "071-0003", roi_index = 4, reason = "artifact"),
  file.path(folder, "manual_artifact_exclusions.csv"), row.names = FALSE)
configuration <- list(deployments = list(list(raw_dir = temporary, system = "test", site = "site",
    date = "20260101", deployment_id = "001", label = "Test site")),
  processed_root = file.path(temporary, "processed"), figure_root = file.path(temporary, "figures"),
  analysis = list(top_mosaic_n = 3, top_depth_images_n = 2, artifact_filter_enabled = TRUE))
config_path <- file.path(temporary, "config.json")
jsonlite::write_json(configuration, config_path, auto_unbox = TRUE, digits = NA)
config <- holo_load_config(config_path)
inputs <- holo_read_inputs(config, config$deployments[[1]])
stopifnot(nrow(inputs$particles) == 5, nrow(inputs$frames) == 4,
  !any(startsWith(names(inputs$particles), "artifact_")),
  identical(inputs$frames$cast_id, rep("071", 4)))
options <- config$analysis
profiles <- holo_build_profiles(inputs$particles, inputs$frames, options)
concentration <- profiles$number_concentration
stopifnot(nrow(concentration) == 8, all(concentration$n_holograms == 2),
  sum(concentration$n_particles) == 5,
  all(abs(concentration$sampled_volume_l - 2*.001855) < 1e-15))
first <- profiles$mean_size[profiles$mean_size$depth_bin_lower_m == 1 & profiles$mean_size$size_class == "20-50", ]
stopifnot(abs(first$value - 35) < 1e-12, abs(first$se - 15) < 1e-12)
first <- profiles$mean_solidity[profiles$mean_solidity$depth_bin_lower_m == 1 & profiles$mean_solidity$size_class == "20-50", ]
stopifnot(abs(first$value - .7) < 1e-12, abs(first$se - .1) < 1e-12)
missing <- profiles$mean_solidity[profiles$mean_solidity$depth_bin_lower_m == 1 & profiles$mean_solidity$size_class == "50-100", ]
stopifnot(missing$n_particles == 0, is.na(missing$value), is.na(missing$se))
stopifnot(profiles$aggregate$n_particles[profiles$aggregate$depth_bin_lower_m == 2] == 1)
boundaries <- cut(c(19.9, 20, 50, 50.0001, 100, 200, 200.1), c(options$size_edges_um, Inf),
  labels = holo_size_labels(options$size_edges_um), include.lowest = TRUE, right = TRUE)
stopifnot(identical(as.character(boundaries), c(NA, "20-50", "20-50", "50-100", "50-100", "100-200", ">200")))
empty <- holo_build_profiles(inputs$particles[FALSE, ], inputs$frames, options)
stopifnot(all(empty$number_concentration$n_particles == 0), all(empty$aggregate$n_particles == 0))
ranked <- holo_rank_particles(inputs$particles, 3)
stopifnot(identical(ranked$roi_index, c(4L, 3L, 2L)))
results <- holo_run_analysis(config_path)
stopifnot(results[[1]]$manifest$n_particles == 5, results[[1]]$manifest$n_processed_frames == 4,
  results[[1]]$manifest$n_artifacts_removed == 0, results[[1]]$manifest$n_crop_failures == 0)
info <- magick::image_info(magick::image_read(results[[1]]$selection$crop_path[1]))
stopifnot(info$width == 70, info$height == 50)
manifest <- jsonlite::read_json(file.path(config$deployments[[1]]$processed_dir, "analysis_R/analysis_run.json"), simplifyVector = TRUE)
stopifnot(manifest$hologram_volume_l == .001855)
stopifnot(length(list.files(results[[1]]$plots_dir, pattern = "\\.png$")) == 7)
if ("--render" %in% commandArgs(trailingOnly = TRUE)) {
  holo_require(c("rmarkdown", "knitr"))
  if (!rmarkdown::pandoc_available() && nzchar(Sys.which("quarto")))
    Sys.setenv(RSTUDIO_PANDOC = file.path(dirname(Sys.which("quarto")), "tools"))
  report <- rmarkdown::render(file.path(holo_source_dir, "analysis.Rmd"),
    params = list(configs = config_path, top_n = 3), output_file = "test_report.html",
    output_dir = temporary, knit_root_dir = holo_source_dir, intermediates_dir = temporary, quiet = TRUE,
    envir = new.env(parent = globalenv()))
  content <- paste(readLines(report, warn = FALSE), collapse = "\n")
  stopifnot(length(gregexpr('src="data:image/png;base64,', content, fixed = TRUE)[[1]]) >= 7,
    grepl("Test site", content, fixed = TRUE))
}
cat("PASS: R statistics, boundaries, missing values, empty frames, retention, crops and plots",
  if ("--render" %in% commandArgs(trailingOnly = TRUE)) "and rendered report" else "", "\n")
