# Optical Metrology Tools

[English](#english) | [繁體中文](#繁體中文)

![Capability report made from the sample data](assets/readme/05_report_summary.png)

<a id="english"></a>

## English

**Optical Metrology Tools turns a display measurement file into a process capability report.**
Open a CSV or Excel file, set aside retests and broken readings, enter the spec limits, and get Ppk for every measured value, worked out with the same rules as JMP's Process Capability platform. It is a free desktop app (Python and Qt) for Windows and macOS.

> Every number and screenshot in this README comes from made-up sample data written by [`examples/make_sample_data.py`](examples/make_sample_data.py). All values are in arbitrary units on a round scale (most targets are 100 with limits 80 to 120), so none of them is a real product spec. The repository contains no real measurements.

**Contents**

1. [Try it in five minutes](#1-try-it-in-five-minutes)
2. [The workflow at a glance](#2-the-workflow-at-a-glance)
3. [Step-by-step guide](#3-step-by-step-guide)
4. [How to read the numbers](#4-how-to-read-the-numbers)
5. [Questions](#5-questions)
6. [For developers](#6-for-developers)

### 1. Try it in five minutes

```bash
git clone https://github.com/monsterbat/Optical_Metrology_Tools.git
cd Optical_Metrology_Tools
pip install -r requirements.txt        # Python 3.12, not newer
python examples/make_sample_data.py    # writes two made-up CSV files into examples/
python app/main_qt.py                  # opens the main window
```

In the window: **Open** → `examples/sample_measurements.csv`, then **Specs → Import spec limits file…** → `examples/sample_spec_limits.csv`, then **Process Capability**.

### 2. The workflow at a glance

```mermaid
flowchart LR
    A["1 Open data<br/>CSV · Excel · Google Drive"] --> B["2 Choose variables"]
    B --> C["3 Clean<br/>retests · outliers"]
    C --> D["4 Spec limits<br/>LSL · Target · USL"]
    D --> E["5 Process Capability<br/>Best Fit + Ppk"]
    E --> F["6 Check one variable"]
    F --> G["7 Export<br/>PDF · PNG · Excel"]
    E -.-> H["Compare with JMP<br/>(optional)"]
```

The left side of the main window lists the same steps and ticks each one off as you go. Cleaning is optional; the other steps are needed for a report.

### 3. Step-by-step guide

#### Step 1: Open the data

![Main window with the sample data open](assets/readme/01_open_data.png)

- Click **Open**, or drop the file on the window. CSV and Excel both work; for Excel you choose the sheet and the first data row. CSV files with Chinese or Japanese column names open too, whether saved as UTF-8 or by Excel on a Chinese or Japanese Windows computer (Big5, GBK, Shift JIS).
- The file needs one row per test and one column per measured value. The sample has 318 rows: 300 panels, 18 of them tested twice.
- Click a column to see its histogram, mean and standard deviation on the right.
- The arrow next to **Open** downloads a file shared on Google Drive: paste the link (the file must be shared as "Anyone with the link").

| Column | Needed for | Example from the sample |
|---|---|---|
| Measured values (numbers) | Everything | `Center_Luminance` = 93.69 |
| `SerialNumber` | Removing retests | `DEMO00016` |
| `OverallResult` (PASS or FAIL) | Removing retests | `FAIL` |
| `StartTime` (`YYYYMMDD-HHMMSS`) | Removing retests | `20260105-083200` |

#### Step 2: Choose the variables

**Variables** lists the numeric columns; tick the ones to analyse. A ticked set can be saved as a preset, or imported from the first column of a CSV or Excel file. The arrow next to **Variables** applies a saved preset.

#### Step 3: Clean the data (optional)

**3a. Remove retests.** When a panel was tested more than once, only one test should count. For each serial number the tool sorts the tests by `StartTime`, looks at the first three and keeps the first PASS. If none of the first three passed, it keeps the last of them. Tests after the third are not counted. This is the rule of the bundled JMP script [`scripts/jsl/duplicate_process.jsl`](scripts/jsl/duplicate_process.jsl), which calls it the AAB rule.

| Tests of one panel, in time order | Test that is kept |
|---|---|
| PASS | 1st |
| FAIL, PASS | 2nd |
| FAIL, FAIL, PASS | 3rd |
| PASS, PASS, PASS | 1st |
| FAIL, FAIL, FAIL | 3rd |
| FAIL, FAIL, FAIL, PASS | 3rd (the 4th is not counted) |

![Excluded rows tab after removing retests](assets/readme/02_remove_duplicates.png)

Nothing is deleted: the rows that are set aside move to the **Excluded rows** tab together with the reason. In the sample, the 18 failed first tries are set aside and 300 rows remain.

**3b. Exclude outliers.** One broken reading can bend the whole report. In the sample one panel reads a contrast ratio of 4, while the others read about 100. **Clean → Exclude outliers** first lists the rows that would go, and nothing is removed until you confirm.

![Outlier preview: one row would be excluded](assets/readme/03_exclude_outliers.png)

A value counts as an outlier when it lies more than Q times the inter-quantile range beyond the lower or upper tail quantile (JMP's Explore Outliers, Quantile Range; the defaults are 0.10 and 3). For the sample's contrast ratio that range is 64.383 to 133.9, so only the reading of 4 goes.

#### Step 4: Enter the spec limits

![Spec limits tab](assets/readme/04_spec_limits.png)

- The **Spec limits** tab has one row per variable: LSL (lower spec limit), Target and USL (upper spec limit).
- Fill it with **Import from file**, with **Paste from Excel** (a block with or without a header row), or by typing in the cells. The panel on the right edits the selected variable.
- One limit is enough: in the sample, uniformity only has an LSL and response time only has a USL.
- The Check column catches mistakes: an LSL that is not below the USL, a target outside the limits, or text instead of a number.
- **Save as file** keeps the table for next time.

#### Step 5: Run Process Capability

![Capability summary and index plot](assets/readme/05_report_summary.png)

Click **Process Capability**. For each variable the tool fits the candidate distributions JMP uses, keeps the best one (lowest AICc, as JMP's Best Fit does) and works out the indices. Fitting runs in the background with a progress bar and can be cancelled.

- **Summary table**: one row per variable with the distribution, limits, N, mean, standard deviation, Ppk, Cpk and the expected share outside the limits.
- **Index plot**: one bar per variable against a goal (1.00, 1.33 or 1.67, chosen at the top right). Orange bars are below the goal. In the sample, `Uniformity` (Ppk 1.18) and `Response_Time` (Ppk 1.26) are the ones to look at.

#### Step 6: Check one variable

![Detail of one variable](assets/readme/06_report_detail.png)

Click a variable in the outline on the left.

- The histogram shows the data, the fitted curve and the spec lines.
- The index table lists Ppk, Ppl, Ppu, Pp and Cpm (and Cpk and Cp for a Normal fit).
- The portion table compares the observed share outside the limits with the share the fitted curve expects.
- **Compare distributions** lists every candidate with its AICc. Click a row to use that distribution instead. For `Center_Luminance` the best fit is Lognormal, with Ppk 1.787.

#### Step 7: Export

- **Export report** writes a PDF (summary, index plot and one page per variable), one PNG per section, and an Excel file with the tables and a Charts sheet.
- **Copy summary** copies the summary table, ready to paste into Excel.
- **Export data** in the main window saves the cleaned rows.

#### More tools

**Box Plot.** The capability box plot scales every variable by its spec width, so all the limits line up at ±0.5. A variable whose box sits close to a dashed line is close to a limit. It can also show one variable or one panel per variable, vertical or horizontal, with an optional violin outline.

![Capability box plot](assets/readme/07_box_plot.png)

**Correlation.** Plots X against Y with the spec box, a fit line with R² and histograms on both edges. Column pairs such as chromaticity x and y are offered first.

![Correlation of White_x and White_y](assets/readme/08_correlation.png)

**Compare with JMP** (report toolbar) runs the same rows with the same distributions in JMP and lists every index next to ours: indices should match within ±0.001 and percentages within ±0.01. Without JMP on this computer, save the script and data, run them where JMP is installed and load the two CSV files it writes. The **JMP** menu in the main window opens the data and the bundled JSL tools in JMP.

### 4. How to read the numbers

| Term | What it means |
|---|---|
| LSL, USL | Lower and upper spec limit: the range a good panel must stay in |
| Target | The ideal value |
| Ppk | How far the process stays from the nearer limit, counted in steps of three standard deviations. Bigger is better |
| Ppl, Ppu | The same for the lower or the upper limit alone; Ppk is the smaller of the two |
| Pp | How wide the spec range is compared with the spread, wherever the centre is |
| Cpk, Cp | Like Ppk and Pp, but with the short-term spread from neighbouring tests (moving range); Normal fit only |
| Cpm | Like Pp, but it also counts how far the mean is from the target |
| Expected % outside | The share of panels the fitted curve predicts outside the limits |
| AICc | The score used to choose the distribution; lower fits better |

For data that follows a Normal curve, Ppk translates into the share expected outside the nearer limit:

| Ppk | Expected outside the nearer limit |
|---|---|
| 1.00 | 0.135% (about 1,350 per million) |
| 1.33 | 0.0032% (about 32 per million) |
| 1.67 | 0.00003% (about 0.3 per million) |

### 5. Questions

**Does my data leave my computer?** No. Everything runs on your computer. The Google Drive option only downloads the file whose link you paste.

**Do I need JMP?** No. JMP is used only by Compare with JMP and the JMP menu.

**Why do some distributions say "approx."?** JMP does not publish how it estimates the Johnson and normal-mixture fits, so those numbers are close to JMP's but should be confirmed in JMP.

**Why is "Remove duplicates (AAB rule)" greyed out?** The file has no `SerialNumber`, `OverallResult` and `StartTime` columns, which the retest rule needs.

### 6. For developers

| Category | Technology |
|---|---|
| Language | Python 3.12 (the pinned packages have no builds for 3.13 and later) |
| Interface | PySide6 (Qt for Python, LGPL-3.0), pyqtgraph |
| Data | pandas, numpy |
| Statistics | scipy (stats, optimize, special) |
| Charts | matplotlib |
| Google Drive download | gdown |
| Excel | openpyxl |
| JMP file reader | jmptools by Thomas K. Reynolds (MIT, vendored) |

```
Optical_Metrology_Tools/
├── app/main_qt.py        # main window
├── app/main_report.py    # capability report on its own: --data file.csv --limits limits.csv
├── src/core/             # loading, cleaning, distribution fitting, capability indices
├── src/qt/               # windows; the *_model.py files hold the state without Qt
├── src/io/               # JMP bridge and scripts, Google Drive, presets
├── scripts/jsl/          # JMP scripts
├── examples/             # made-up sample data and the README screenshot script
├── assets/readme/        # README screenshots
└── unit_tests/
```

- Run every check: `make check` (compiles the sources and runs pytest).
- Rebuild the screenshots after an interface change: `python examples/readme_screenshots.py`.

Licensed under the [MIT License](LICENSE). Third-party notices are in [THIRD_PARTY_LICENSES](THIRD_PARTY_LICENSES).

---

<a id="繁體中文"></a>

## 繁體中文

**Optical Metrology Tools 把顯示器量測檔變成製程能力報告。**
打開 CSV 或 Excel,把重測和壞掉的讀值先拿開,填好規格上下限,就能得到每個量測項目的 Ppk。算法照 JMP 的 Process Capability。這是免費的桌面程式(Python 和 Qt),Windows 和 macOS 都能用。

> 這份說明裡的數字和截圖，全部來自 [`examples/make_sample_data.py`](examples/make_sample_data.py) 產生的模擬數據。所有數值都是任意單位的整數刻度(大多是目標 100、規格 80 到 120),不是任何產品的真實規格。這個 repo 裡沒有任何真實量測資料。

**目錄**

1. [五分鐘試用](#1-五分鐘試用)
2. [整體流程](#2-整體流程)
3. [操作步驟](#3-操作步驟)
4. [數字怎麼看](#4-數字怎麼看)
5. [常見問題](#5-常見問題)
6. [給開發者](#6-給開發者)

### 1. 五分鐘試用

```bash
git clone https://github.com/monsterbat/Optical_Metrology_Tools.git
cd Optical_Metrology_Tools
pip install -r requirements.txt        # 要用 Python 3.12,3.13 以後裝不起來
python examples/make_sample_data.py    # 在 examples/ 產生兩個模擬數據的 CSV
python app/main_qt.py                  # 打開主畫面
```

在視窗裡：按 **Open** 選 `examples/sample_measurements.csv`,再按 **Specs → Import spec limits file…** 選 `examples/sample_spec_limits.csv`,最後按 **Process Capability**。

### 2. 整體流程

```mermaid
flowchart LR
    A["1 開資料<br/>CSV · Excel · Google Drive"] --> B["2 選要分析的欄位"]
    B --> C["3 清理<br/>重測 · 異常值"]
    C --> D["4 規格<br/>LSL · Target · USL"]
    D --> E["5 製程能力<br/>最佳分布 + Ppk"]
    E --> F["6 看單一項目"]
    F --> G["7 匯出<br/>PDF · PNG · Excel"]
    E -.-> H["跟 JMP 對照<br/>(選用)"]
```

主畫面左邊列著同樣的步驟，做完一步就打一個勾。清理可以跳過，其他步驟都要做才能出報告。

### 3. 操作步驟

#### 第 1 步：開資料

![打開模擬數據後的主畫面](assets/readme/01_open_data.png)

- 按 **Open**,或把檔案拖到視窗上。CSV 和 Excel 都可以;Excel 會讓你選工作表和資料從第幾列開始。欄名有中文或日文的 CSV 也讀得到:UTF-8,或中文、日文 Windows 的 Excel 直接存的(Big5、GBK、Shift JIS)都可以。
- 檔案的格式是一次測試一列、一個量測項目一欄。模擬數據有 318 列:300 片面板，其中 18 片測了兩次。
- 點任何一欄，右邊會顯示它的分布圖、平均和標準差。
- **Open** 旁邊的箭頭可以下載 Google Drive 分享的檔案：貼上連結即可，檔案要設成「知道連結的人都能檢視」。

| 欄位 | 用在哪 | 模擬數據的例子 |
|---|---|---|
| 量測值(數字) | 全部 | `Center_Luminance` = 93.69 |
| `SerialNumber` | 去掉重測 | `DEMO00016` |
| `OverallResult`(PASS 或 FAIL) | 去掉重測 | `FAIL` |
| `StartTime`(`YYYYMMDD-HHMMSS`) | 去掉重測 | `20260105-083200` |

#### 第 2 步：選要分析的欄位

按 **Variables** 會列出所有數字欄，勾選要分析的。勾好的一組可以存成預設組合，也可以從 CSV 或 Excel 的第一欄匯入。**Variables** 旁邊的箭頭可以直接套用存好的組合。

#### 第 3 步：清理資料(可跳過)

**3a. 去掉重測。** 同一片面板測了好幾次，只能算一次。程式把每個序號的測試照 `StartTime` 排好，只看前 3 次，留下第一個 PASS。前 3 次都沒有 PASS,就留前 3 次裡的最後一次。第 4 次以後一律不算。規則跟內附的 JMP 腳本 [`scripts/jsl/duplicate_process.jsl`](scripts/jsl/duplicate_process.jsl) 一樣，腳本裡叫它 AAB 規則。

| 同一片面板的測試(照時間) | 留下哪一次 |
|---|---|
| PASS | 第 1 次 |
| FAIL、PASS | 第 2 次 |
| FAIL、FAIL、PASS | 第 3 次 |
| PASS、PASS、PASS | 第 1 次 |
| FAIL、FAIL、FAIL | 第 3 次 |
| FAIL、FAIL、FAIL、PASS | 第 3 次(第 4 次不算) |

![去掉重測後的被排除列分頁](assets/readme/02_remove_duplicates.png)

資料不會被刪掉：拿開的列會移到 **Excluded rows** 分頁，旁邊寫著原因。模擬數據裡，18 次第一次就失敗的測試被拿開，剩下 300 列。

**3b. 排除異常值。** 一個壞掉的讀值就能把整份報告拉歪。模擬數據裡有一片面板的對比是 4,其他面板都在 100 左右。**Clean → Exclude outliers** 會先列出會被拿掉的列，你確認後才真的拿掉。

![異常值預覽：只有一列會被排除](assets/readme/03_exclude_outliers.png)

判斷方法跟 JMP 的 Explore Outliers(Quantile Range)一樣：數值超出上下尾端分位數，而且超出的距離大於 Q 倍的分位數間距，就算異常值。預設是 0.10 和 3。模擬數據的對比，合理範圍算出來是 64.383 到 133.9,所以只有那個 4 被拿掉。

#### 第 4 步：填規格

![規格分頁](assets/readme/04_spec_limits.png)

- **Spec limits** 分頁一個項目一列:LSL(規格下限)、Target(目標值)、USL(規格上限)。
- 可以用 **Import from file** 匯入、用 **Paste from Excel** 整塊貼上(有沒有表頭都行),或直接在格子裡打字。右邊的面板也能改目前選到的項目。
- 只有一邊的規格也可以：模擬數據的均勻度只有下限，反應時間只有上限。
- Check 欄會擋下填錯的情況：下限沒有小於上限、目標值超出上下限、填了文字。
- **Save as file** 可以存起來，下次直接用。

#### 第 5 步：算製程能力

![製程能力總表和指標圖](assets/readme/05_report_summary.png)

按 **Process Capability**。程式會對每個項目試 JMP 用的各種分布，留下最合適的一個，也就是 AICc 最低的，跟 JMP 的 Best Fit 一樣，再算出各項指標。計算在背景跑，有進度條，可以按取消。

- **總表**:一個項目一列，有分布、規格、筆數、平均、標準差、Ppk、Cpk、預期超出規格的比例。
- **指標圖**:每個項目一條長條，跟右上角選的目標比(1.00、1.33 或 1.67)。橘色代表沒達標。模擬數據裡要注意的是 `Uniformity`(Ppk 1.18)和 `Response_Time`(Ppk 1.26)。

#### 第 6 步：看單一項目

![單一項目的細節](assets/readme/06_report_detail.png)

點左邊大綱裡的項目名稱。

- 分布圖上有實際數據、擬合曲線和規格線。
- 指標表列出 Ppk、Ppl、Ppu、Pp、Cpm;擬合結果是常態時，還有 Cpk 和 Cp。
- 比例表把實際超出規格的比例，跟擬合曲線預期的比例放在一起比。
- **Compare distributions** 列出每種分布的 AICc,點一列就改用那個分布。`Center_Luminance` 最合適的是對數常態(Lognormal),Ppk 1.787。

#### 第 7 步：匯出

- **Export report** 一次產出 PDF(總表、指標圖、每個項目一頁)、每段一張 PNG,和一份有表格與 Charts 工作表的 Excel。
- **Copy summary** 複製總表，可以直接貼進 Excel。
- 主畫面的 **Export data** 存下清理後的資料。

#### 其他工具

**箱型圖(Box Plot)。** 製程能力箱型圖把每個項目都用自己的規格寬度縮放，所以所有上下限都對齊在 ±0.5。箱子越靠近虛線，代表越靠近規格邊緣。也可以只畫一個項目或每個項目一格，直的橫的都行，還能加小提琴形狀的外框。

![製程能力箱型圖](assets/readme/07_box_plot.png)

**相關圖(Correlation)。** 畫 X 對 Y 的散佈圖，有規格框、擬合線和 R²,上方和右邊各有一張分布圖。像色度 x、y 這種成對的欄位會優先列出來。

![White_x 對 White_y 的相關圖](assets/readme/08_correlation.png)

**跟 JMP 對照(Compare with JMP)** 在報告的工具列上。它用同樣的資料和分布在 JMP 跑一次，把兩邊的每個指標並排列出：指標差在 ±0.001 內、百分比差在 ±0.01 內算一致。這台電腦沒有 JMP 的話，可以把腳本和資料存下來，拿到有 JMP 的電腦跑，再把它產生的兩個 CSV 讀回來。主畫面的 **JMP** 選單可以把資料和內附的 JSL 工具在 JMP 裡打開。

### 4. 數字怎麼看

| 名詞 | 意思 |
|---|---|
| LSL、USL | 規格下限、上限：合格的面板要落在這個範圍內 |
| Target | 目標值 |
| Ppk | 製程離比較近的那條規格線有多遠，用「3 個標準差」當一步來算。越大越好 |
| Ppl、Ppu | 只看下限或只看上限的 Ppk;Ppk 取兩者中比較小的 |
| Pp | 規格範圍的寬度跟數據散開程度的比，不管中心在哪 |
| Cpk、Cp | 跟 Ppk、Pp 一樣，但散開程度只看相鄰測試之間的差異(移動全距);只有常態才算 |
| Cpm | 跟 Pp 類似，但平均離目標值越遠分數越低 |
| 預期超出比例 | 擬合曲線預測會超出規格的面板比例 |
| AICc | 用來挑分布的分數，越低代表越合適 |

數據符合常態分布時,Ppk 可以換算成「預期超出比較近那條規格線的比例」:

| Ppk | 預期超出比較近那條規格線 |
|---|---|
| 1.00 | 0.135%(每百萬片約 1,350 片) |
| 1.33 | 0.0032%(每百萬片約 32 片) |
| 1.67 | 0.00003%(每百萬片約 0.3 片) |

### 5. 常見問題

**資料會離開我的電腦嗎?** 不會。全部在你的電腦上算。Google Drive 功能只會下載你貼上連結的那個檔案。

**一定要有 JMP 嗎?** 不用。只有「跟 JMP 對照」和 JMP 選單會用到 JMP。

**為什麼有些分布後面寫 approx.?** JMP 沒有公開 Johnson 和常態混合分布的估計方法，所以這兩種的數字只會很接近 JMP,要以 JMP 為準。

**為什麼 Remove duplicates (AAB rule) 按不了?** 檔案裡沒有 `SerialNumber`、`OverallResult`、`StartTime` 這三欄，去掉重測的規則需要它們。

### 6. 給開發者

技術棧、資料夾結構和指令請看上面英文版的 [For developers](#6-for-developers)。

- 跑全部檢查:`make check`(編譯原始碼並跑 pytest)。
- 介面改過之後重產截圖:`python examples/readme_screenshots.py`。

授權是 [MIT License](LICENSE),第三方授權在 [THIRD_PARTY_LICENSES](THIRD_PARTY_LICENSES)。
