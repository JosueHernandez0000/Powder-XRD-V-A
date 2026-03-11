# Code Changes — XRD_Analysis_v2.5.py

**Date:** 2026-03-11 ~16:00 UTC
**File modified:** `XRD_Analysis_v2.5.py`
**Files created:** `requirements.txt`, `data/output/.gitkeep`

---

## Critical

### Fix 1 — Deleted hardcoded material variable assignments (was lines 352-358)

Removed the six lines that unconditionally indexed `df_dict` by hardcoded sheet names (`CsBr`, `SnBr2`, `SnBr4`, `CsSnBr3`, `Cs2SnBr6`, `CsSn2Br6`). These caused a `KeyError` crash for any user whose `reference_patterns.xlsx` did not contain those exact sheet names. The variables were dead code in v2.5 -- none were referenced downstream. Pure deletion, no logic changes.

---

## Major

### Fix 2 — Added timestamp + sample name to output directory paths

- Added `from pathlib import Path` and `from datetime import datetime` to imports.
- After `select_file()`, constructed `session_id` (e.g. `CsSnBr3_6h_PBM_20260311_160032`) and `output_dir = Path("plots") / session_id`.
- Added a `save_dir` parameter (default `"plots"`) to seven functions: `detect_and_subtract_background`, `plot_XY_data_w_peak_detection`, `plot_XY_data_with_selected_references_OG`, `plot_XY_data_with_selected_references`, `plot_XY_data_with_selected_references_mini`, `plot_individual_peaks`, `fit_peaks_pseudo_voigt`.
- Updated all call sites to pass `save_dir=str(output_dir)`.
- Inside each function, changed the local `save_dir = os.path.join("plots", "XRD_plots")` patterns to `xrd_save_dir = os.path.join(save_dir, "XRD_plots")` (and similarly for `peak_plots`, `deconvolution_plots`).
- Each run now creates a unique output directory under `plots/`, preventing silent overwrites.

**Non-obvious decision:** The reference pattern plotting loop (line ~286-340) runs before `select_file()`, so `output_dir` does not exist yet. This loop saves to `plots/reference_plots/` as before. Reference plots are sample-independent (they come from the Excel file, not the `.xy` data), so a fixed path is appropriate. If session-scoped reference plots are desired, `select_file()` would need to be moved before the reference plotting loop.

**Non-obvious decision:** `save_dir` was added as a keyword argument with default `"plots"` (the original base path) so that any existing or future callers that don't pass it get the old behavior. The `str(output_dir)` conversion is used at call sites because the existing code uses `os.path.join()` internally, which works with strings.

### Fix 3 — Added iteration cap to noise-reduction while loop

Added `max_sensitivity_iterations = 50` guard with a counter and `break` + warning message. On pathological data where `adaptive_peak_detection` perpetually returns more than `max_n_peaks`, the loop now exits after 50 iterations instead of running indefinitely.

### Fix 4 — Pinned dependencies in requirements.txt

Created `requirements.txt` with minimum version pins for the 8 required packages (including `openpyxl` which is required by pandas for `.xlsx` reading). Versions are based on when the features used in the script were introduced, not a `pip freeze` snapshot.

---

## Minor

### Fix 5 — Export df_all_fits as CSV

After the deconvolution loop and post-processing (intensity filter), `df_all_fits` is saved to `data/output/{session_id}_fit_results.csv`. The directory is created at runtime with `mkdir(parents=True, exist_ok=True)`. A `.gitkeep` file was added to `data/output/` so the directory structure is preserved in version control.


