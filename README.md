# local_PMJ

**local_PMJ** is a 100% offline macOS statistical data analysis application modeled on the clean-room reverse-engineered technical specification of JMP 16.0.0 (see [REVERSE_SPEC.md](REVERSE_SPEC.md)).

## Features

- **100% Offline & Zero External Dependencies**: Runs locally on `127.0.0.1` using Python 3 + `numpy` and a zero-CDN SVG/HTML5 UI, wrapped in a native macOS `WKWebView` app (`LocalPMJ.app`).
- **Data Table & Modeling Types**: Import/Export CSV, TSV, JSON, and `.pmj` project snapshots; toggle `Continuous`, `Ordinal`, and `Nominal` modeling types; manage row states (`Selected`, `Excluded`, `Hidden`); compute derived columns with a safe AST-based **Formula Editor**.
- **Tables Menu**: `Summary`, `Subset`, `Sort`, `Stack`, `Split`, `Transpose`, `Concatenate`, `Join` (`inner`/`left`/`outer`).
- **Analyze Platforms**:
  - **Distribution**: Summary stats, quantiles, Jarque-Bera normality test, histogram + outlier box plot, and **Process Capability** (`Cp`, `Cpk`, `Pp`, `Ppk`).
  - **Fit Y by X** (auto-routed by modeling types): **Bivariate** (OLS/polynomial, $R^2$, ANOVA, Pearson/Spearman, 95% CI band), **Oneway ANOVA** (pooled ANOVA + pairwise Student's *t*), **Contingency** (cross-tab, Pearson $\chi^2$, Likelihood Ratio $G^2$, mosaic plot), **Logistic Fit** (IRLS, Wald $\chi^2$, ROC AUC, S-curve).
  - **Fit Model**: Multiple Linear Regression with categorical dummy encoding, ANOVA, Parameter Estimates, VIF, Actual-by-Predicted & Residual plots.
  - **Multivariate & PCA**: Correlation/Covariance matrices, PCA via SVD, deterministic K-Means clustering.
  - **Control Charts (SPC)**: `I-MR` and `Xbar-R` with UCL/CL/LCL and Rule 1 & Rule 2 out-of-control diagnostics.
  - **Tabulate**: Interactive pivot summary tables.
- **Graph Builder & DOE**: Interactive Scatter/Bar SVG plots with SVG export; Full Factorial, Screening, and Central Composite (Response Surface) DOE generators.
- **Journal**: Pin any report with its reproducible command and export a standalone offline HTML report.

## Quick Start

### Option 1: Launch via Python (Browser UI)
```bash
python3 run_local_pmj.py
```

### Option 2: Build & Run Native macOS Desktop App (`LocalPMJ.app`)
```bash
chmod +x scripts/build_macos_app.sh
./scripts/build_macos_app.sh
open dist/LocalPMJ.app
```

## Run Tests
```bash
python3 -m unittest discover -s tests -v
```
