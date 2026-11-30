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
| **JMP Integration** | Compare with JMP: run the same analysis in JMP (or hand the script to someone who has JMP) and compare every index side by side. JMP scripts: open the bundled JSL tools in JMP, write the spec limits table as a JSL script, and make a Best Fit report script from the report or from code saved in JMP |
| **Google Drive** | Download a file shared as "Anyone with the link" by pasting its link, and open it |
| **Variable presets** | Save, import (first column of a CSV or Excel file) and reuse groups of analysis variables; kept in the user's settings folder |
| **Excel Report Export** | One-click export of analysis results to formatted Excel reports |
| **Spec Limit Setup** | GUI-based specification limit management for multiple variables |

## 🏗️ Architecture

```
Optical_Metrology_Tools/
├── app/
│   ├── main_qt.py          # Main window (PySide6)
│   └── main_report.py      # Capability report window on its own (command line)
├── src/
│   ├── core/               # Core computation modules
│   │   ├── pc_calculator.py        # Excel report
│   │   ├── data_processor.py       # Data loading & preprocessing
│   │   ├── capability_engine.py    # JMP-aligned fitting, Best Fit and capability indices
│   │   └── distribution_fitter.py  # AICc ranking (wrapper over the engine)
│   ├── qt/                 # Windows (PySide6); the *_model.py files hold the state without Qt
│   ├── io/                 # JMP bridge and scripts, Google Drive download, presets
│   └── utils/              # Utility modules
├── scripts/jsl/            # JMP Scripting Language scripts
├── build_tools/            # PyInstaller build spec
└── requirements.txt        # Python dependencies
```

## 🚀 Quick Start

### Main window (PySide6)

```bash
python app/main_qt.py
```

One window from opening a file to the report: toolbar, a step panel that ticks off Data / Variables / Clean / Spec limits / Analyze, the data grid with tabs for spec limits, excluded rows (with the reason) and the log, and a column panel to edit spec limits and pick a distribution. Outlier exclusion previews the rows before removing them. Drop a CSV or Excel file on the window to open it, or use the arrow next to **Open** to download a file shared on Google Drive (paste the link; the file has to be shared as "Anyone with the link").

The arrow next to **Variables** applies a saved preset. Presets are made in the Variables dialog: save the ticked columns, import a list from the first column of a CSV or Excel file, or delete them. They are stored in the user's settings folder (macOS: `~/Library/Application Support/Optical Metrology Tools`, Windows: `%APPDATA%\Optical Metrology Tools`), not in the program folder.

The **JMP** menu opens the current data in JMP, opens the bundled JSL tools (duplicate removal, outliers, Normal report, Process Capability launch, export of rows that are not excluded, correlation), writes the spec limits table as a JSL script that sets the Spec Limits column property, and makes a Best Fit report script from code saved in JMP's Process Capability report.

The **Spec limits** tab is an editable table (LSL, Target, USL, distribution per variable): type in a cell, paste a block copied from Excel (with or without a header row) or a single column of numbers, import an existing limits file, and save it back as CSV or Excel. Invalid combinations (LSL not below USL, target outside the limits, text instead of numbers) are rejected with the reason.

**Box Plot** and **Correlation** open from the toolbar with the current data and spec limits. Box plots show one variable, one panel per variable, or the capability box plot (each variable scaled by its spec width, so every LSL and USL lines up at -0.5 and +0.5); vertical or horizontal, with an optional violin outline and a statistics table under the plot. The correlation window plots X against Y (x / y column pairs such as chromaticity coordinates are picked first) with the spec box, a fit line with R², marginal histograms and the regression statistics. Both windows save the plot as PNG, PDF or SVG and copy their statistics for Excel.

### Capability report window (PySide6)

```bash
python app/main_report.py --data measurements.csv --limits limits.csv
```

A JMP-style report: outline, summary table, Ppk index plot with an adjustable goal (1.00 / 1.33 / 1.67), and one section per variable with the histogram, fitted curve, spec lines, indices, nonconformance and a distribution comparison you can click to switch distributions. The main window's **Process Capability** button opens it.

**Compare with JMP…** runs the same rows with the same distribution per variable in JMP and lists every index next to ours (match within ±0.001 for indices, ±0.01 for percentages). Without JMP on this computer, save the script and data, run it where JMP is installed, and load the two CSV files it writes. **JMP script…** saves a JMP Best Fit report script with the distributions selected in the report.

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
python app/main_qt.py
```

## 📦 Tech Stack

| Category | Technology |
|---|---|
| Language | Python 3.12+ |
| GUI | PySide6 (Qt for Python, LGPL-3.0), pyqtgraph |
| Data Processing | pandas, numpy |
| Statistics | scipy (stats, optimize, special) |
| Visualization | matplotlib |
| Google Drive download | gdown |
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
| **JMP 整合** | Compare with JMP:在 JMP 跑同一份分析(或把腳本交給有 JMP 的人),逐項對照兩邊的數字。JMP 腳本:在 JMP 開內附的 JSL 工具、把規格表寫成 JSL 腳本、從報告或從 JMP 存下的程式碼產生 Best Fit 報告腳本 |
| **Google Drive** | 貼上「知道連結的人都能檢視」的分享連結,下載後直接開啟 |
| **變數預設組合** | 存下、匯入(CSV 或 Excel 的第一欄)、重複套用一組分析變數;存在使用者的設定資料夾 |
| **Excel 報告匯出** | 一鍵匯出格式化的分析結果至 Excel |
| **規格限制設定** | 圖形介面管理多變數的規格限制 |

## 🚀 快速開始

### 主畫面(PySide6)

```bash
python app/main_qt.py
```

一個視窗從開檔做到出報告:工具列、左邊步驟會打勾(資料、欄位、清理、規格、分析)、中間資料表(另有規格、被排除的列與原因、紀錄三個分頁)、右邊欄位面板可以直接改規格和指定分布。排除異常值前會先列出會刪掉哪幾列。把 CSV 或 Excel 拖到視窗上就能開;**Open** 旁邊的箭頭可以下載 Google Drive 分享的檔案(貼上連結,檔案要設成「知道連結的人都能檢視」)。

**Variables** 旁邊的箭頭可以套用存好的變數預設組合。預設組合在 Variables 視窗裡管理:把勾選的欄位存起來、從 CSV 或 Excel 的第一欄匯入清單、刪除。存在使用者的設定資料夾(macOS:`~/Library/Application Support/Optical Metrology Tools`,Windows:`%APPDATA%\Optical Metrology Tools`),不放在程式資料夾裡。

**JMP** 選單可以把目前的數據在 JMP 打開、在 JMP 開內附的 JSL 工具(去重複、異常值、常態報告、Process Capability 啟動視窗、匯出沒被排除的列、相關圖)、把規格表寫成設定 Spec Limits 欄位屬性的 JSL 腳本,以及從 JMP 製程能力報告存下的程式碼產生 Best Fit 報告腳本。

**Spec limits** 分頁是可以直接編輯的規格表(每個變數的 LSL、Target、USL、分布):在格子裡輸入、從 Excel 整塊貼上(有沒有表頭都行)或只貼一欄數字、匯入舊的規格檔,也能另存成 CSV 或 Excel。不合理的組合(LSL 不小於 USL、Target 超出上下限、填了文字)會擋下來並說明原因。

工具列的 **Box Plot**、**Correlation** 會帶著目前的數據與規格開視窗。盒鬚圖可以看單一變數、每個變數各一格,或製程能力盒鬚圖(每個變數用規格寬度換算,所有上下限都對齊在 -0.5 與 +0.5);可以直放或橫放、加小提琴外框,圖下面有統計表。相關圖畫 X 對 Y(色度座標這類 x / y 成對的欄位會先選好),有規格框、迴歸線與 R²、兩邊的直方圖和迴歸統計。兩個視窗都能把圖存成 PNG、PDF 或 SVG,統計數字可以複製貼到 Excel。

### 製程能力報告視窗(PySide6)

```bash
python app/main_report.py --data measurements.csv --limits limits.csv
```

照 JMP 報表的結構:左邊大綱、總表、Ppk 長條圖(目標可切 1.00 / 1.33 / 1.67),每個變數一區,有直方圖、擬合曲線、規格線、各項指標、不良率,以及可以點選換分布的分布比較表。主畫面的 **Process Capability** 按鈕會開這個視窗。

**Compare with JMP…** 用同樣的資料列、每個變數同樣的分布在 JMP 跑一次,把每個指標跟我們的數字並排列出(指標差 ±0.001、百分比差 ±0.01 以內算一致)。這台電腦沒有 JMP 時,存下腳本和數據,拿到有 JMP 的電腦跑,再讀回它寫出的兩個 CSV。**JMP script…** 把報告裡選定的分布存成 JMP 的 Best Fit 報告腳本。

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
python app/main_qt.py
```
