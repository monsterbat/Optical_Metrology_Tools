# Optical Metrology Tools

A Python-based desktop application for optical and display measurement data analysis, featuring **Process Capability (PPK)** calculation, **Best Fit Distribution** analysis, and statistical visualization tools.

Designed for engineers working with optical metrology data, this tool automates the workflow from raw measurement data to process capability reports — eliminating the need for expensive commercial statistical software.

## ✨ Features

| Feature | Description |
|---|---|
| **Process Capability (PPK)** | Ppk, Ppl, Ppu, Pp, Cpm for any fitted distribution (percentile method); Cpk/Cp from within sigma (moving range) for Normal — the same rules as JMP's Process Capability platform |
| **Best Fit Distribution** | AICc ranking of JMP's 12 Best Fit candidates: Normal, Lognormal, Gamma, Weibull, Exponential, Beta, Johnson, SHASH, Mixture of 2/3 Normals, SEV, LEV |
| **Box Plot Analysis** | Interactive box plot visualization with spec limit overlay |
| **Correlation Analysis** | Scatter plots with regression fitting and R² calculation |
| **Data Preprocessing** | Duplicate removal (AAB logic), outlier exclusion (quantile-based) |
| **JMP Integration** | Generate JMP-compatible JSL scripts; run the same analysis in JMP (or hand the script to someone who has JMP) and compare every index side by side |
| **Excel Report Export** | One-click export of analysis results to formatted Excel reports |
| **Spec Limit Setup** | GUI-based specification limit management for multiple variables |

## 🏗️ Architecture

```
Optical_Metrology_Tools/
├── app/                    # Application entry points
│   ├── main.py             # Full version (JMP + Python)
│   ├── main_python.py      # Python-only version (no JMP dependency)
│   └── main_jmp.py         # JMP-dependent version
├── src/
│   ├── core/               # Core computation modules
│   │   ├── pc_calculator.py        # Process Capability calculator
│   │   ├── data_processor.py       # Data loading & preprocessing
│   │   ├── capability_engine.py    # JMP-aligned fitting, Best Fit and capability indices
│   │   ├── distribution_fitter.py  # AICc ranking (wrapper over the engine)
│   │   ├── box_plot_analyzer.py    # Box plot analysis engine
│   │   └── correlation_analyzer.py # Correlation analysis engine
│   ├── ui/                 # GUI components (tkinter)
│   ├── io/                 # File I/O operations
│   └── utils/              # Utility modules
├── scripts/jsl/            # JMP Scripting Language scripts
├── config/                 # Configuration files
├── build_tools/            # PyInstaller build specs
└── requirements.txt        # Python dependencies
```

## 🚀 Quick Start

### Main window (PySide6)

```bash
python app/main_qt.py
```

One window from opening a file to the report: toolbar, a step panel that ticks off Data / Variables / Clean / Spec limits / Analyze, the data grid with tabs for spec limits, excluded rows (with the reason) and the log, and a column panel to edit spec limits and pick a distribution. Outlier exclusion previews the rows before removing them. Drop a CSV or Excel file on the window to open it.

The **Spec limits** tab is an editable table (LSL, Target, USL, distribution per variable): type in a cell, paste a block copied from Excel (with or without a header row) or a single column of numbers, import an existing limits file, and save it back as CSV or Excel. Invalid combinations (LSL not below USL, target outside the limits, text instead of numbers) are rejected with the reason.

**Box Plot** and **Correlation** open from the toolbar with the current data and spec limits. Box plots show one variable, one panel per variable, or the capability box plot (each variable scaled by its spec width, so every LSL and USL lines up at -0.5 and +0.5); vertical or horizontal, with an optional violin outline and a statistics table under the plot. The correlation window plots X against Y (x / y column pairs such as chromaticity coordinates are picked first) with the spec box, a fit line with R², marginal histograms and the regression statistics. Both windows save the plot as PNG, PDF or SVG and copy their statistics for Excel.

### Capability report window (PySide6)

```bash
python app/main_report.py --data measurements.csv --limits limits.csv
```

A JMP-style report: outline, summary table, Ppk index plot with an adjustable goal (1.00 / 1.33 / 1.67), and one section per variable with the histogram, fitted curve, spec lines, indices, nonconformance and a distribution comparison you can click to switch distributions. The classic window's **Process Capability** button opens it too.

**Export report…** writes the report in one go: a PDF (summary table, index plot, one page per variable), one PNG per section, and an Excel file with the number tables plus a Charts sheet. It can be limited to the detail sections that are open.

### Prerequisites

- Python 3.12+ recommended
- JMP (optional, for JMP integration features)

### Installation

```bash
# Clone the repository
git clone https://github.com/monsterbat/Optical_Metrology_Tools.git
cd Optical_Metrology_Tools

# Install dependencies
pip install -r requirements.txt
```

### Run

```bash
# Python-only version (recommended, no JMP required)
python app/main_python.py

# Full version (requires JMP installed)
python app/main.py
```

## 📦 Tech Stack

| Category | Technology |
|---|---|
| Language | Python 3.12+ |
| GUI | tkinter |
| Data Processing | pandas, numpy |
| Statistics | scipy (stats, optimize, special) |
| Visualization | matplotlib |
| Excel I/O | openpyxl |
| JMP File Reader | jmptools by Thomas K. Reynolds (MIT, vendored) |

## 📄 License

This project is for personal and educational purposes.

---

# Optical Metrology Tools（光學量測數據分析工具）

一套基於 Python 的桌面應用程式，專為光學與顯示器量測數據分析而設計，具備 **製程能力 (PPK)** 計算、**最佳擬合分佈** 分析，以及統計可視化工具。

此工具為從事光學量測的工程師設計，能自動化從原始量測數據到製程能力報告的完整流程，無需依賴昂貴的商業統計軟體。

## ✨ 功能特色

| 功能 | 說明 |
|---|---|
| **製程能力 (PPK)** | 任何擬合分布都算 Ppk、Ppl、Ppu、Pp、Cpm(分位數法);常態另算組內 sigma(移動全距)的 Cpk、Cp,規則與 JMP 的 Process Capability 相同 |
| **最佳擬合分佈** | 用 AICc 排序 JMP 的 12 種 Best Fit 候選:Normal、Lognormal、Gamma、Weibull、Exponential、Beta、Johnson、SHASH、2/3 個常態混合、SEV、LEV |
| **箱形圖分析** | 互動式箱形圖視覺化，可疊加規格限制線 |
| **相關性分析** | 散佈圖搭配迴歸擬合及 R² 計算 |
| **數據前處理** | 重複值移除（AAB 邏輯）、異常值排除（分位數法） |
| **JMP 整合** | 產生 JMP 相容的 JSL 腳本;在 JMP 跑同一份分析(或把腳本交給有 JMP 的人),逐項對照兩邊的數字 |
| **Excel 報告匯出** | 一鍵匯出格式化的分析結果至 Excel |
| **規格限制設定** | 圖形介面管理多變數的規格限制 |

## 🚀 快速開始

### 主畫面(PySide6)

```bash
python app/main_qt.py
```

一個視窗從開檔做到出報告:工具列、左邊步驟會打勾(資料、欄位、清理、規格、分析)、中間資料表(另有規格、被排除的列與原因、紀錄三個分頁)、右邊欄位面板可以直接改規格和指定分布。排除異常值前會先列出會刪掉哪幾列。把 CSV 或 Excel 拖到視窗上就能開。

**Spec limits** 分頁是可以直接編輯的規格表(每個變數的 LSL、Target、USL、分布):在格子裡輸入、從 Excel 整塊貼上(有沒有表頭都行)或只貼一欄數字、匯入舊的規格檔,也能另存成 CSV 或 Excel。不合理的組合(LSL 不小於 USL、Target 超出上下限、填了文字)會擋下來並說明原因。

工具列的 **Box Plot**、**Correlation** 會帶著目前的數據與規格開視窗。盒鬚圖可以看單一變數、每個變數各一格,或製程能力盒鬚圖(每個變數用規格寬度換算,所有上下限都對齊在 -0.5 與 +0.5);可以直放或橫放、加小提琴外框,圖下面有統計表。相關圖畫 X 對 Y(色度座標這類 x / y 成對的欄位會先選好),有規格框、迴歸線與 R²、兩邊的直方圖和迴歸統計。兩個視窗都能把圖存成 PNG、PDF 或 SVG,統計數字可以複製貼到 Excel。

### 製程能力報告視窗(PySide6)

```bash
python app/main_report.py --data measurements.csv --limits limits.csv
```

照 JMP 報表的結構:左邊大綱、總表、Ppk 長條圖(目標可切 1.00 / 1.33 / 1.67),每個變數一區,有直方圖、擬合曲線、規格線、各項指標、不良率,以及可以點選換分布的分布比較表。舊畫面的 **Process Capability** 按鈕也會開這個視窗。

**Export report…** 一次輸出整份報告:PDF(總表、Ppk 長條圖、每個變數一頁)、每一區一張 PNG,以及含數字表和圖表分頁的 Excel。可以只輸出目前展開的變數。

### 環境需求

- 建議使用 Python 3.12+
- JMP（選用，僅 JMP 整合功能需要）

### 安裝

```bash
# 複製專案
git clone https://github.com/monsterbat/Optical_Metrology_Tools.git
cd Optical_Metrology_Tools

# 安裝相依套件
pip install -r requirements.txt
```

### 執行

```bash
# Python 獨立版（推薦，不需要安裝 JMP）
python app/main_python.py

# 完整版（需要已安裝 JMP）
python app/main.py
```
