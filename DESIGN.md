# DESIGN — Optical Metrology Tools

> 這份是給外人看的架構說明,**會進 git、會被公開**。⛔ 不要寫個人或公司的事。

## 它在解什麼問題

量測儀器吐出來的是一堆原始數據,而工程師要的是「這批做得好不好」。
中間那段(去重複、排離群、算製程能力、挑分布、出報告)每次都要重做一遍,
而且商業統計軟體很貴。這支工具把那一段自動化。

## 三層

```
app/                進入點:main_qt.py 主畫面;main_report.py 只開報告視窗(命令列)
 └─ src/qt/         畫面(PySide6)。workspace_model、report_model 不含 Qt,可單獨測試;main_window、report_window、plot_windows、
                    jmp_dialogs、drive_dialog 只負責畫;report_render 用 matplotlib 畫報告與盒鬚圖、相關圖,
                    畫面和輸出的 PDF/PNG/Excel 用同一份圖;background 把叫 JMP、下載這類慢的工作放到另一條執行緒
     └─ src/core/   算的部分,⛔ 不碰畫面
         · capability_engine      擬合、Best Fit、製程能力指標(對齊 JMP)
         · pc_calculator          Excel 報告(呼叫 engine)
         · distribution_fitter    AICc 排序(呼叫 engine,保留舊介面)
         · data_processor         讀檔、去重複、排離群
     └─ src/io/     jmp_bridge 叫 JMP 算並對照;jsl_scripts 開 JSL 工具、產規格與 Best Fit 腳本;
                    google_drive 下載分享檔;presets 變數預設組合
     └─ src/utils/  路徑、常數、版本;jmptools 是第三方(MIT)
scripts/jsl/        JMP 腳本:工具腳本在 JMP 開來用,spec_setup 與 Best Fit 報告是樣板,由程式填入
```

## 幾個刻意的決定

**① 算的跟畫的分開。** `src/core/` 底下任何一支都可以單獨 import 來跑,不需要開視窗。
這樣才測得動,也才能之後接命令列。

**② 不直接讀 `.jmp` 二進位檔。** 那個格式沒有公開規格,靠猜位元組去解析,
換一個 JMP 版本就會錯,而且錯了不會報錯 —— 它會給你一組看起來合理的數字。
**所以流程是:在 JMP 裡匯出 CSV 或 Excel,工具讀那個。** 少一步,但結果是對的。

**③ 規格上下限由使用者提供,程式不預設。** 規格是各家自己訂的,
寫死在程式裡既不通用,也等於把別人的驗收標準印在原始碼上。
匯入格式:一張表,欄位 `Variable` / `LSL` / `USL` / `Target` / `Show Limits`。

**④ JMP 整合走「產腳本」不走「呼叫 API」。** JMP 沒有穩定的跨平台自動化介面,
產出 JSL 讓 JMP 打開來跑,反而每一版都能用。「Compare with JMP」也一樣:產一支會自己匯出摘要表再關掉的腳本,
用命令列叫 JMP 跑它。

**⑤ 新畫面的圖用 matplotlib 物件介面,不經過 pyplot。** `report_render` 只建 `Figure`,
放進視窗用 `FigureCanvasQTAgg`,存檔用 Agg,同一張圖不必畫兩次,也不受 GUI 後端影響。
(舊的 tkinter 畫面與它的 `box_plot_analyzer`、`correlation_analyzer` 已經拿掉:前者 import 時就切到 TkAgg,後者改全域樣式。)

**⑥ 變數預設組合存在使用者的設定資料夾,不存在程式資料夾。** 裡面是使用者自己的欄位名稱:放在使用者資料夾,
更新程式不會蓋掉、打包後的程式資料夾唯讀也能存,也不會跟原始碼放在一起。位置:macOS `~/Library/Application Support/Optical Metrology Tools/`、
Windows `%APPDATA%\Optical Metrology Tools\`、其他 `~/.config/Optical Metrology Tools/`;環境變數 `OMT_SETTINGS_DIR` 可以改(測試用)。

**⑦ Google Drive 只下載使用者貼上的連結。** 程式裡不放任何連結;用 gdown 下載(不需要帳號或金鑰),
先下載到暫存資料夾再搬到使用者選的資料夾,同名檔案不覆蓋、改加編號。只有 CSV、Excel 會直接開;`.jmp` 請在 JMP 匯出(見 ②)。

## 資料不進 git

`test_data/`、`docs/`、根目錄的 `*.xlsx`、`temp/`、`dist/`、`build/` 都被排除。
真實量測資料留在本機,repo 裡只有程式。

## 製程能力怎麼算(對齊 JMP)

目標是跟 JMP 的 Process Capability 算出一樣的數字。規則全部來自 JMP 官方說明書
(Statistical Details for Process Capability、Continuous Fit Distributions,18–19 版):

| 項目 | 做法 |
|---|---|
| 候選分布 | Normal、Beta、Exponential、Gamma、Johnson、LEV、Lognormal、2/3 個常態混合、SHASH、SEV、Weibull(SEV、LEV 是 JMP 19 才有,可切回 18) |
| 門檻 | 不帶門檻。Gamma、Lognormal、Weibull 要 x>0,Exponential 要 x≥0,Beta 要 0<x<1 |
| 估參數 | Normal 用不偏標準差(n−1),−2LogLikelihood 也用它;其他用最大概似;Johnson 用 Slifker–Shapiro 分位數法 |
| 挑分布 | AICc = −2logL + 2k + 2k(k+1)/(n−k−1),最小者 |
| 非常態指標 | 分位數法:P0.135%、P50%、P99.865%;Cpm 用擬合分布的平均與標準差 |
| 常態 | Ppk 用整體 s;Cpk 用組內 sigma = 相鄰差絕對值平均 ÷ 1.128,照資料原始順序 |
| 負值 | 不裁切。平均在規格外時 Ppk 是負的 |

驗證:`unit_tests/test_jmp_examples.py` 用 JMP 說明書範例公布的參數與 −2LogLikelihood 重算,
Ppk、Ppl、Ppu、Pp、Cpm、預期超規比例、11 種分布的 AICc 都跟 JMP 一致。

**標成 approx. 的兩種**:Johnson 與常態混合。JMP 沒有公開 Johnson 分位數配對的細節,
也沒有公開混合常態的起始值,這兩種可能跟 JMP 有小差異。要確認就用「Compare with JMP」。

**對照 JMP**:報告視窗的「Compare with JMP」產生一支 JSL,用同一份資料、同一個分布在 JMP 跑,
匯出摘要表,再逐項比對。這台電腦有 JMP 就直接跑;沒有就存成檔案交給有 JMP 的人跑。
