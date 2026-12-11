# REVERSE_SPEC.md — Clean-Room Technical Specification of JMP 16.0.0 (macOS)

> **Purpose**: This document is a clean-room functional and architectural specification derived from static inspection of `/Applications/JMP.app` using REA (`rea@6.10.1`) and standard macOS inspection tools (`plutil`, `otool`, `lipo`, `strings`). It contains **no** proprietary source code, binary disassembly, or licensing/DRM internals, and serves as the blueprint for **`local_PMJ`**, an offline macOS statistical data analysis application.

---

## 1. Target Artifact & REA Binary Evidence

| Property | Observed Value |
|---|---|
| **Application Bundle** | `/Applications/JMP.app` |
| **Bundle Name / Identifier** | `JMP` / `com.sas.jmp` |
| **Version / Build** | `16.0.0` (`CFBundleVersion: 512340`) |
| **Minimum macOS Version** | `10.14` (`LSMinimumSystemVersion`) |
| **Main Executable** | `/Applications/JMP.app/Contents/MacOS/JMP` |
| **Binary Format** | Universal Mach-O (`x86_64` + `arm64`), `171,455,808` bytes |
| **SHA-256** | `ae7977ecd1c39c11f4c1d1f575eec8b28acd0500a28ec7b91cf1e472892e06fe` |

### REA `inspect-binary-hardening` Evidence
- **Evidence ID**: `ev_2cbc8e098085708f233009344ef2671bf40f822a0d221c5fa41b9c86ee7d656c` (`rea-binary-hardening` v1)
- **Slice 0 (`x86_64`, offset `32768`, size `88,855,328` bytes)**:
  - `pie`: `enabled` (`MH_PIE` set)
  - `allow_stack_execution`: `disabled`
  - `no_heap_execution`: `disabled`
  - `restrict_segment`: `disabled`
  - `code_signature_present`: `enabled` (`LC_CODE_SIGNATURE` present)
  - `encrypted`: `disabled` (no `LC_ENCRYPTION_INFO`)
  - `stack_protector`: `enabled` (`___stack_chk_fail` imported)
- **Slice 1 (`arm64`, offset `88899584`, size `82,556,224` bytes)**:
  - `pie`: `enabled`, `allow_stack_execution`: `disabled`, `code_signature_present`: `enabled`, `encrypted`: `disabled`, `arm64e`: `disabled`, `stack_protector`: `enabled` (`___stack_chk_fail` imported).

---

## 2. Native macOS Architecture & Bundled Subsystems

Inspected via `otool -L /Applications/JMP.app/Contents/MacOS/JMP` and bundle directory inspection:

### 2.1 UI, Graphics & Compute Frameworks
- **AppKit / Cocoa / Carbon / CoreFoundation / Foundation**: Native macOS windowing, menus (`Base.lproj/MainMenu.nib`, `JMPHomeWindow.nib`, `MenuEditor.nib`), and document lifecycle.
- **Metal / MetalKit / MetalPerformanceShaders / OpenGL / QuartzCore**: Hardware-accelerated 2D/3D statistical plotting (`Resources/default.metallib`).
- **Accelerate.framework**: Vectorized linear algebra, FFT, and numerical compute primitives.
- **WebKit.framework** (`Resources/Web/`): Embedded web rendering for HTML/interactive reports and documentation views.
- **CoreGraphics / CoreText / CoreImage / ImageIO / ModelIO**: High-DPI vector rendering, typography, and image export.

### 2.2 Data, Compression & External Integration Bridges
- **Spreadsheet & Archive I/O**: `Frameworks/LibXL.framework` (`.xls`/`.xlsx`), `Frameworks/libzip.framework`, `libz.1.dylib`, `libxml2.2.dylib`.
- **Database Connectivity**: `iODBC.framework`, `iODBCinst.framework` (`/usr/lib/libiodbc.2.dylib`).
- **Statistical & Language Bridges**:
  - `Contents/jmptojava/` (`libjmptojava.dylib`, `libjmptojava92..94.dylib`) — Java bridge.
  - `Resources/tkIntRJMP.R` — R integration bridge.
  - `Frameworks/tkext/` — **306** SAS Threaded Kernel extension libraries (`d2matrix.dylib`, `d2hash.dylib`, `d2hiter.dylib`, `d2logger.dylib`, `d2tstarr.dylib`, localized resource dylibs `t0*`, `icvsjs4u.dylib`, `jmpmlproxy`, etc.).

### 2.3 Resources & Localization
- **Localization**: 8 language packs (`en.lproj`, `de.lproj`, `es.lproj`, `fr.lproj`, `it.lproj`, `ja.lproj`, `ko.lproj`, `zh-Hans.lproj`).
- **String Table**: `Resources/JMP-en.xstr` (`1,893,778` bytes).
- **UI NIBs**: `MainMenu.nib`, `JMPHomeWindow.nib`, `MenuEditor.nib`, `Progress.nib`, `Caption.nib`, `TipOfTheDay.nib`, plus format-specific open/export accessory views (`com.jmp.data-table.open.accessoryView.nib`, `com.jmp.data-table.export.nib`, `com.jmp.report.export.nib`, etc.).
- **Builtins (`Resources/Builtins/`)**: Built-in JSL scripts & `.xlf` files for Tutorials (`Beginners`, `ANOVA`, `DOETutorial`, `Graph Builder`, `Partition`, `Stack`, `Join`), Power & Sample Size Explorers, Operating Characteristic (OC) curves (`OCCurve-XBar`, `OCCurve-P`, `OCCurve-C`, `OCCurve-U`, `OCCurve-NP`, `OCCurve-AcceptSingle`, `OCCurve-AcceptDouble`), and Reliability demonstrations.

---

## 3. Document Types & I/O Matrix

`Info.plist` declares **34** `CFBundleDocumentTypes`:

| Category | Extensions / UTIs | Role |
|---|---|---|
| **Native JMP Documents** | `.jmp` (`com.jmp.data-table`), `.jrn` (`com.jmp.journal`), `.jrp` (`com.jmp.report`), `.jmpprj` (`com.jmp.project`), `.jmpprjarchive`, `.jsl` (`com.jmp.script`), `.jmpapp`, `.jmpappsource`, `.jmpquery` (`com.jmp.sqlquery`), `.jmpcust` | Editor |
| **Native Add-ins / Config** | `.jmpaddin`, `.jmpaddindef` (Viewer); `.jmpmenu`, `.per` (None) | Viewer / None |
| **Tabular & Spreadsheet** | `.csv`, `.tsv`, `.txt`, `.dat`, `.xlsx`, `.xls`, `.json`, `.xml` | Viewer / Editor |
| **Statistical & External Formats** | `.sas7bdat`, `.sas`, `.stx`, `.xpt`, `.sav` (SPSS/PASW), `.mtw`, `.mtp` (Minitab), `.fcs`, `.trc`, `.dbf`, `.shp`, `.r`, `.q`, MATLAB, Triple-S | Viewer |
| **Report & Presentation** | `.pdf`, `.pptx`, plus export accessory views for HTML, RTF, Text, Image, PPTX | Viewer / Export |

---

## 4. Core Functional Modules & Analytical Platforms

Observed from `JMP-en.xstr` platform/menu occurrences and `Builtins/`:

1. **Data Table & Column Model**:
   - Spreadsheet grid with typed columns (`Numeric`, `Character`) and **Modeling Types** (`Continuous`, `Ordinal`, `Nominal`) that automatically govern downstream statistical tests and plot types.
   - **Row States**: `Selected`, `Excluded` (omitted from calculations while remaining visible), `Hidden` (omitted from plots), plus visual markers/colors.
   - **Formula Editor**: Column-level computed expressions referencing other columns and mathematical/statistical functions.
2. **Tables Operations**:
   - `Summary` (group-by aggregation), `Subset` (filtered/selected rows & columns), `Sort`, `Stack` (wide-to-long), `Split` (long-to-wide), `Transpose`, `Concatenate`, `Join` (inner/left/outer key merge), `Update`.
3. **Analyze Platforms**:
   - **Distribution** (203 refs): Univariate summary statistics, quantiles, moments, normality test, histogram + outlier box plot, and Process Capability (`Cp`, `Cpk`, `Pp`, `Ppk`, spec limits).
   - **Fit Y by X** (9 refs): Context-sensitive bivariate router based on `(Y modeling type, X modeling type)`:
     - `Continuous × Continuous` → **Bivariate** (OLS / polynomial fit, $R^2$, ANOVA, parameter estimates, Pearson $r$, Spearman $\rho$, 95% confidence band).
     - `Continuous × Nominal/Ordinal` → **Oneway ANOVA** (group means/CI, pooled ANOVA F-test, pairwise Student's $t$ comparisons).
     - `Nominal/Ordinal × Nominal/Ordinal` → **Contingency** (cross-tabulation, Pearson $\chi^2$, Likelihood Ratio $G^2$, mosaic plot).
     - `Nominal (binary) × Continuous` → **Logistic Fit** (IRLS logistic regression, log-likelihood, $R^2(U)$, Wald $\chi^2$, ROC AUC, S-curve).
   - **Fit Model** (53 refs): Multiple Linear Regression / Standard Least Squares with categorical dummy encoding, ANOVA, parameter estimates, VIF, Actual-by-Predicted and Residual plots.
   - **Multivariate** (34 refs), **Principal Components** (34 refs), **Cluster** (159 refs): Correlation/covariance matrices, PCA (SVD eigenvalues, loadings, scores), K-Means clustering.
   - **Control Chart** (66 refs): SPC charts (`I-MR`, `Xbar-R`) with control limits (`UCL`, `CL`, `LCL`) and Western Electric out-of-control rule flagging.
   - **Tabulate** (13 refs): Interactive pivot/summary tables.
   - **Reliability / Survival** (66 + 17 refs), **Time Series** (19 refs), **Partition** (22 refs), **Neural** (15 refs).
4. **Graph Builder** (17 refs): Interactive visual mapping (`X`, `Y`, `Color`, `Group`) supporting Scatter, Line, Bar, Box, Histogram, and Heatmap views.
5. **DOE** (44 refs): Experimental design generators (Full Factorial, Screening, Response Surface / Central Composite Design).
6. **Journal & Reproducible Log**: Persistent report pinning and offline HTML report export.

---

## 5. Clean-Room Architecture Mapping (`JMP` → `local_PMJ`)

| JMP Subsystem | `local_PMJ` Offline Implementation |
|---|---|
| Cocoa/AppKit + WebKit Shell | Native Swift `LocalPMJ.app` (`NSApplication` + `WKWebView`) on `arm64` macOS |
| Threaded Kernel (`tkext`) Math Engine | Pure Python 3 + `numpy` statistical engine (`pmj_engine/stats_math.py`, `platforms.py`) |
| `.jmp` Data Table & Formula Engine | `pmj_engine/datastore.py` (CSV, TSV, JSON, `.pmj` project format, AST Formula Evaluator, `Tables` transforms) |
| Metal / Quartz Statistical Plots | Zero-CDN custom interactive SVG charting engine (`ui/charts.js`) with SVG/PNG export |
| JMP Home, Data Grid & Report Windows | Offline desktop web UI (`ui/index.html`, `styles.css`, `app.js`) served on `127.0.0.1` via `server.py` |
| JMP Journal & HTML Export | Built-in Journal tab with reproducible command log & standalone offline HTML export |
