"""Tkinter desktop front end for configuring and running the HOLO workflow."""

from __future__ import annotations

import os
import queue
import re
import subprocess
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from .config import (
    PROJECT_ROOT,
    AnalysisConfig,
    DeploymentConfig,
    FilterConfig,
    ProcessingConfig,
    WorkflowConfig,
    load_config,
    parse_size_edges,
    save_config,
)


APP_ROOT = Path(__file__).resolve().parents[1]
FOLDER_PATTERN = re.compile(
    r"^(?P<date>\d{8})_(?P<site>[A-Za-z0-9-]+)_(?P<deployment>[^_]+)_HOLO$",
    re.IGNORECASE,
)


class HoloWorkflowGUI(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("LISST-Holo2 Processing Workflow")
        self.geometry("1180x860")
        self.minsize(980, 720)
        self.deployments: list[DeploymentConfig] = []
        self.log_queue: queue.Queue[str | None] = queue.Queue()
        self.process: subprocess.Popen[str] | None = None
        self._variables()
        self._build()
        self.after(100, self._drain_log)

    def _variables(self) -> None:
        self.raw_dir = tk.StringVar()
        self.system = tk.StringVar(value="tahoe")
        self.site = tk.StringVar(value="LTP")
        self.date = tk.StringVar()
        self.deployment_id = tk.StringVar(value="cast")
        self.label = tk.StringVar()
        self.processed_root = tk.StringVar(value=str(PROJECT_ROOT / "processed_data"))
        self.figure_root = tk.StringVar(value=str(PROJECT_ROOT / "figures"))
        self.surface_m = tk.StringVar(value="1.0")
        self.smoothing_frames = tk.StringVar(value="5")
        self.depth_spike_limit = tk.StringVar(value="")
        self.depth_spike_window = tk.StringVar(value="11")
        self.size_edges = tk.StringVar(value="20, 50, 100, 200")
        self.depth_bin = tk.StringVar(value="1.0")
        self.aggregate_cutoff = tk.StringVar(value="500")
        self.aggregate_stars = tk.BooleanVar(value=True)
        self.artifact_filter = tk.BooleanVar(value=True)
        self.ecotaxa_export = tk.BooleanVar(value=True)
        self.ecotaxa_padding = tk.StringVar(value="10")
        self.ecotaxa_zip = tk.BooleanVar(value=True)
        self.top_mosaic = tk.StringVar(value="50")
        self.top_images = tk.StringVar(value="10")
        self.comparison_layout = tk.StringVar(value="facet")
        self.min_z = tk.StringVar(value="0")
        self.max_z = tk.StringVar(value="50")
        self.step_z = tk.StringVar(value="0.5")
        self.fft_workers = tk.StringVar(value="2")
        self.max_frames = tk.StringVar(value="")
        self.overwrite = tk.BooleanVar(value=False)
        self.allow_metadata_errors = tk.BooleanVar(value=False)
        self.status_text = tk.StringVar(value="Ready")

    @staticmethod
    def _entry(parent: tk.Widget, text: str, variable: tk.Variable, row: int, column: int) -> ttk.Entry:
        ttk.Label(parent, text=text).grid(row=row, column=column, sticky="w", padx=5, pady=3)
        entry = ttk.Entry(parent, textvariable=variable)
        entry.grid(row=row, column=column + 1, sticky="ew", padx=5, pady=3)
        return entry

    def _build(self) -> None:
        self.columnconfigure(0, weight=1)
        self.rowconfigure(2, weight=1)
        deploy = ttk.LabelFrame(self, text="1. Deployments: raw PGM folder + known site/date")
        deploy.grid(row=0, column=0, sticky="nsew", padx=10, pady=(10, 5))
        for column in (1, 3, 5):
            deploy.columnconfigure(column, weight=1)
        self._entry(deploy, "Raw folder", self.raw_dir, 0, 0)
        ttk.Button(deploy, text="Browse...", command=self._browse_raw).grid(row=0, column=2, padx=5)
        self._entry(deploy, "System", self.system, 0, 3)
        self._entry(deploy, "Site", self.site, 1, 0)
        self._entry(deploy, "Date (YYYYMMDD)", self.date, 1, 2)
        self._entry(deploy, "Deployment ID", self.deployment_id, 1, 4)
        self._entry(deploy, "Plot label (optional)", self.label, 2, 0)
        ttk.Button(deploy, text="Add deployment", command=self._add_deployment).grid(
            row=2, column=2, padx=5, pady=4
        )
        ttk.Button(deploy, text="Remove selected", command=self._remove_deployment).grid(
            row=2, column=3, padx=5, pady=4
        )
        self.deployment_tree = ttk.Treeview(
            deploy,
            columns=("label", "system", "site", "date", "raw"),
            show="headings",
            height=4,
        )
        widths = {"label": 170, "system": 90, "site": 90, "date": 95, "raw": 570}
        for column in widths:
            self.deployment_tree.heading(column, text=column.title())
            self.deployment_tree.column(column, width=widths[column], anchor="w")
        self.deployment_tree.grid(row=3, column=0, columnspan=6, sticky="nsew", padx=5, pady=5)

        settings = ttk.Frame(self)
        settings.grid(row=1, column=0, sticky="ew", padx=10, pady=5)
        settings.columnconfigure(0, weight=1)
        settings.columnconfigure(1, weight=1)
        filt = ttk.LabelFrame(settings, text="2. Cast filtering and analysis")
        filt.grid(row=0, column=0, sticky="nsew", padx=(0, 5))
        filt.columnconfigure(1, weight=1)
        filt.columnconfigure(3, weight=1)
        self._entry(filt, "Exclude depth <= (m)", self.surface_m, 0, 0)
        self._entry(filt, "Turnaround median window", self.smoothing_frames, 0, 2)
        self._entry(filt, "Size edges (um)", self.size_edges, 1, 0)
        self._entry(filt, "Depth bin (m)", self.depth_bin, 1, 2)
        self._entry(filt, "Aggregate threshold (um)", self.aggregate_cutoff, 2, 0)
        ttk.Checkbutton(filt, text="Show aggregates as stars", variable=self.aggregate_stars).grid(
            row=2, column=2, columnspan=2, sticky="w", padx=5
        )
        self._entry(filt, "Largest mosaic N (<=50)", self.top_mosaic, 3, 0)
        self._entry(filt, "Depth-image N (<=10)", self.top_images, 3, 2)
        ttk.Label(filt, text="Comparison layout").grid(row=4, column=0, sticky="w", padx=5, pady=3)
        ttk.Combobox(
            filt,
            textvariable=self.comparison_layout,
            values=("facet", "overlay"),
            state="readonly",
        ).grid(row=4, column=1, sticky="ew", padx=5, pady=3)
        ttk.Checkbutton(
            filt,
            text="Filter edge/reconstruction artifacts",
            variable=self.artifact_filter,
        ).grid(row=4, column=2, columnspan=2, sticky="w", padx=5)
        ttk.Checkbutton(
            filt,
            text="Export every ROI for EcoTaxa",
            variable=self.ecotaxa_export,
        ).grid(row=5, column=0, columnspan=2, sticky="w", padx=5)
        self._entry(filt, "EcoTaxa crop padding (px)", self.ecotaxa_padding, 5, 2)
        ttk.Checkbutton(
            filt,
            text="Create EcoTaxa ZIP per cast",
            variable=self.ecotaxa_zip,
        ).grid(row=6, column=0, columnspan=2, sticky="w", padx=5)
        self._entry(filt, "Depth-spike limit (m; blank=off)", self.depth_spike_limit, 7, 0)
        self._entry(filt, "Depth-spike median window", self.depth_spike_window, 7, 2)

        proc = ttk.LabelFrame(settings, text="3. HoloView processing")
        proc.grid(row=0, column=1, sticky="nsew", padx=(5, 0))
        proc.columnconfigure(1, weight=1)
        proc.columnconfigure(3, weight=1)
        self._entry(proc, "Minimum z (mm)", self.min_z, 0, 0)
        self._entry(proc, "Maximum z (mm)", self.max_z, 0, 2)
        self._entry(proc, "z step (mm)", self.step_z, 1, 0)
        self._entry(proc, "FFT workers", self.fft_workers, 1, 2)
        self._entry(proc, "Max frames (blank = all)", self.max_frames, 2, 0)
        ttk.Checkbutton(proc, text="Overwrite processed frames", variable=self.overwrite).grid(
            row=2, column=2, sticky="w", padx=5
        )
        ttk.Checkbutton(
            proc,
            text="Allow intentional partial cast",
            variable=self.allow_metadata_errors,
        ).grid(row=2, column=3, sticky="e", padx=5)
        self._entry(proc, "Processed-data root", self.processed_root, 3, 0)
        ttk.Button(proc, text="Browse...", command=lambda: self._browse_root(self.processed_root)).grid(
            row=3, column=2, padx=5
        )
        self._entry(proc, "Figure root", self.figure_root, 4, 0)
        ttk.Button(proc, text="Browse...", command=lambda: self._browse_root(self.figure_root)).grid(
            row=4, column=2, padx=5
        )

        run = ttk.LabelFrame(self, text="4. Run")
        run.grid(row=2, column=0, sticky="nsew", padx=10, pady=(5, 10))
        run.columnconfigure(0, weight=1)
        run.rowconfigure(1, weight=1)
        toolbar = ttk.Frame(run)
        toolbar.grid(row=0, column=0, sticky="ew", padx=5, pady=5)
        buttons = [
            ("Load config", self._load_config_dialog),
            ("Save config", self._save_config_dialog),
            ("01 Index PGMs", lambda: self._run("index")),
            ("02-04 Process + compile", lambda: self._run("process")),
            ("05-08 Analyze + plot", lambda: self._run("analyze")),
            ("10 Export EcoTaxa", lambda: self._run("ecotaxa")),
            ("Run all", lambda: self._run("all")),
            ("Cancel", self._cancel),
            ("Open figures", self._open_figures),
            ("Open notebook", self._open_notebook),
        ]
        self.run_buttons: list[ttk.Button] = []
        for index, (text, command) in enumerate(buttons):
            button = ttk.Button(toolbar, text=text, command=command)
            button.grid(row=0, column=index, padx=3)
            self.run_buttons.append(button)
        self.log = tk.Text(run, height=18, wrap="word", background="#111827", foreground="#E5E7EB")
        self.log.grid(row=1, column=0, sticky="nsew", padx=5, pady=5)
        scrollbar = ttk.Scrollbar(run, orient="vertical", command=self.log.yview)
        scrollbar.grid(row=1, column=1, sticky="ns")
        self.log.configure(yscrollcommand=scrollbar.set)
        ttk.Label(run, textvariable=self.status_text).grid(row=2, column=0, sticky="w", padx=5, pady=3)

    def _browse_raw(self) -> None:
        path = filedialog.askdirectory(initialdir=self.raw_dir.get() or str(PROJECT_ROOT / "data"))
        if not path:
            return
        self.raw_dir.set(path)
        match = FOLDER_PATTERN.fullmatch(Path(path).name)
        if match:
            self.date.set(match["date"])
            self.site.set(match["site"])
            self.deployment_id.set(match["deployment"])

    @staticmethod
    def _browse_root(variable: tk.StringVar) -> None:
        path = filedialog.askdirectory(initialdir=variable.get() or str(PROJECT_ROOT))
        if path:
            variable.set(path)

    def _add_deployment(self) -> None:
        try:
            deployment = DeploymentConfig(
                raw_dir=Path(self.raw_dir.get()),
                system=self.system.get().strip(),
                site=self.site.get().strip(),
                date=self.date.get().strip(),
                deployment_id=self.deployment_id.get().strip() or "cast",
                label=self.label.get().strip() or None,
            )
            deployment.validate()
        except Exception as exc:
            messagebox.showerror("Invalid deployment", str(exc))
            return
        self.deployments.append(deployment)
        self._refresh_tree()
        self.raw_dir.set("")
        self.label.set("")

    def _remove_deployment(self) -> None:
        selected = sorted((int(item) for item in self.deployment_tree.selection()), reverse=True)
        for index in selected:
            self.deployments.pop(index)
        self._refresh_tree()

    def _refresh_tree(self) -> None:
        self.deployment_tree.delete(*self.deployment_tree.get_children())
        for index, item in enumerate(self.deployments):
            self.deployment_tree.insert(
                "",
                "end",
                iid=str(index),
                values=(item.display_label, item.system, item.site, item.date, item.raw_dir),
            )

    def _config(self) -> WorkflowConfig:
        max_frames = self.max_frames.get().strip()
        depth_spike_limit = self.depth_spike_limit.get().strip()
        config = WorkflowConfig(
            deployments=list(self.deployments),
            filters=FilterConfig(
                surface_exclusion_m=float(self.surface_m.get()),
                turnaround_smoothing_frames=int(self.smoothing_frames.get()),
                depth_spike_threshold_m=float(depth_spike_limit) if depth_spike_limit else None,
                depth_spike_window_frames=int(self.depth_spike_window.get()),
            ),
            processing=ProcessingConfig(
                min_z_mm=float(self.min_z.get()),
                max_z_mm=float(self.max_z.get()),
                step_z_mm=float(self.step_z.get()),
                fft_workers=int(self.fft_workers.get()),
                max_frames=int(max_frames) if max_frames else None,
                overwrite=self.overwrite.get(),
                allow_metadata_errors=self.allow_metadata_errors.get(),
            ),
            analysis=AnalysisConfig(
                size_edges_um=parse_size_edges(self.size_edges.get()),
                depth_bin_m=float(self.depth_bin.get()),
                aggregate_cutoff_um=float(self.aggregate_cutoff.get()),
                show_aggregate_stars=self.aggregate_stars.get(),
                top_mosaic_n=int(self.top_mosaic.get()),
                top_depth_images_n=int(self.top_images.get()),
                comparison_layout=self.comparison_layout.get(),
                artifact_filter_enabled=self.artifact_filter.get(),
                ecotaxa_export_enabled=self.ecotaxa_export.get(),
                ecotaxa_crop_padding_px=int(self.ecotaxa_padding.get()),
                ecotaxa_make_zip=self.ecotaxa_zip.get(),
            ),
            processed_root=Path(self.processed_root.get()),
            figure_root=Path(self.figure_root.get()),
        )
        config.validate()
        return config

    def _apply_config(self, config: WorkflowConfig) -> None:
        self.deployments = list(config.deployments)
        self._refresh_tree()
        self.processed_root.set(str(config.processed_root))
        self.figure_root.set(str(config.figure_root))
        self.surface_m.set(str(config.filters.surface_exclusion_m))
        self.smoothing_frames.set(str(config.filters.turnaround_smoothing_frames))
        self.depth_spike_limit.set(
            "" if config.filters.depth_spike_threshold_m is None
            else str(config.filters.depth_spike_threshold_m)
        )
        self.depth_spike_window.set(str(config.filters.depth_spike_window_frames))
        self.size_edges.set(", ".join(f"{x:g}" for x in config.analysis.size_edges_um))
        self.depth_bin.set(str(config.analysis.depth_bin_m))
        self.aggregate_cutoff.set(str(config.analysis.aggregate_cutoff_um))
        self.aggregate_stars.set(config.analysis.show_aggregate_stars)
        self.top_mosaic.set(str(config.analysis.top_mosaic_n))
        self.top_images.set(str(config.analysis.top_depth_images_n))
        self.comparison_layout.set(config.analysis.comparison_layout)
        self.artifact_filter.set(config.analysis.artifact_filter_enabled)
        self.ecotaxa_export.set(config.analysis.ecotaxa_export_enabled)
        self.ecotaxa_padding.set(str(config.analysis.ecotaxa_crop_padding_px))
        self.ecotaxa_zip.set(config.analysis.ecotaxa_make_zip)
        self.min_z.set(str(config.processing.min_z_mm))
        self.max_z.set(str(config.processing.max_z_mm))
        self.step_z.set(str(config.processing.step_z_mm))
        self.fft_workers.set(str(config.processing.fft_workers))
        self.max_frames.set("" if config.processing.max_frames is None else str(config.processing.max_frames))
        self.overwrite.set(config.processing.overwrite)
        self.allow_metadata_errors.set(config.processing.allow_metadata_errors)

    def _load_config_dialog(self) -> None:
        path = filedialog.askopenfilename(
            initialdir=str(APP_ROOT / "configs"), filetypes=[("JSON", "*.json")]
        )
        if not path:
            return
        try:
            self._apply_config(load_config(path))
        except Exception as exc:
            messagebox.showerror("Could not load config", str(exc))

    def _save_config_dialog(self) -> None:
        path = filedialog.asksaveasfilename(
            initialdir=str(APP_ROOT / "configs"),
            defaultextension=".json",
            filetypes=[("JSON", "*.json")],
        )
        if not path:
            return
        try:
            save_config(self._config(), path)
            self.status_text.set(f"Saved {path}")
        except Exception as exc:
            messagebox.showerror("Could not save config", str(exc))

    def _run(self, stage: str) -> None:
        if self.process is not None:
            messagebox.showinfo("Workflow running", "Wait for the current stage or click Cancel.")
            return
        try:
            config_path = save_config(self._config(), APP_ROOT / "workspace" / "gui_last_run.json")
        except Exception as exc:
            messagebox.showerror("Invalid settings", str(exc))
            return
        command = [sys.executable, "-m", "holo_pipeline.workflow", str(config_path), "--stage", stage]
        self.log.insert("end", f"\n$ {' '.join(command)}\n")
        self.log.see("end")
        self.status_text.set(f"Running {stage}...")
        for button in self.run_buttons[2:6]:
            button.configure(state="disabled")

        def worker() -> None:
            try:
                self.process = subprocess.Popen(
                    command,
                    cwd=APP_ROOT,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    bufsize=1,
                )
                assert self.process.stdout is not None
                for line in self.process.stdout:
                    self.log_queue.put(line)
                code = self.process.wait()
                self.log_queue.put(f"\nWorkflow exited with code {code}.\n")
            except Exception as exc:
                self.log_queue.put(f"\nFailed to launch workflow: {exc}\n")
            finally:
                self.process = None
                self.log_queue.put(None)

        threading.Thread(target=worker, daemon=True).start()

    def _drain_log(self) -> None:
        try:
            while True:
                item = self.log_queue.get_nowait()
                if item is None:
                    self.status_text.set("Ready")
                    for button in self.run_buttons[2:6]:
                        button.configure(state="normal")
                    continue
                self.log.insert("end", item)
                self.log.see("end")
        except queue.Empty:
            pass
        self.after(100, self._drain_log)

    def _cancel(self) -> None:
        if self.process is not None:
            self.process.terminate()
            self.status_text.set("Cancellation requested...")

    def _open_figures(self) -> None:
        path = Path(self.figure_root.get())
        path.mkdir(parents=True, exist_ok=True)
        if hasattr(os, "startfile"):
            os.startfile(path)  # type: ignore[attr-defined]

    def _open_notebook(self) -> None:
        notebook = APP_ROOT / "notebooks" / "HOLO_pipeline_workflow.ipynb"
        try:
            subprocess.Popen(
                [sys.executable, "-m", "jupyter", "notebook", str(notebook)],
                cwd=APP_ROOT,
            )
        except OSError as exc:
            messagebox.showerror("Could not open Jupyter", str(exc))


def main() -> int:
    app = HoloWorkflowGUI()
    app.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
