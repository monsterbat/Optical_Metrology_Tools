#!/usr/bin/env python3
"""
Process Capability Preview Dialog

Fits every JMP Best Fit candidate for each variable, shows the JMP-aligned
capability indices, and lets the user switch distributions before writing the
Excel report. Every number comes from src.core.capability_engine.
"""

import tkinter as tk
from tkinter import ttk, messagebox
import pandas as pd
import numpy as np
from typing import Dict, Tuple, Optional
from src.core.pc_calculator import ProcessCapabilityCalculator
from src.core import capability_engine as ce
from src.io import jmp_bridge


class PCPreviewDialog:
    """Process Capability preview dialog."""

    def __init__(self, parent, core, limits_data=None, jmp_version: int = 19):
        self.parent = parent
        self.core = core
        self.limits_data = limits_data
        self.jmp_version = jmp_version  # 19 adds SEV and LEV to the Best Fit candidates
        self.dialog = None
        self.tree = None
        self.calculator = ProcessCapabilityCalculator()

        self.pc_results = {}
        self.aicc_results = {}         # variable -> {distribution key: fit entry}, ordered by AICc
        self.current_selections = {}   # variable -> distribution key
        self.distribution_names = dict(ce.DISPLAY_NAMES)

    def show(self):
        """顯示預覽對話框"""
        self._create_dialog()
        self._calculate_initial_results()
        self._populate_tree()
        
    def _create_dialog(self):
        """創建對話框界面"""
        self.dialog = tk.Toplevel(self.parent)
        self.dialog.title("Process Capability Preview")
        self.dialog.geometry("1500x620")
        self.dialog.grab_set()
        
        # 主框架
        main_frame = tk.Frame(self.dialog)
        main_frame.pack(fill="both", expand=True, padx=10, pady=10)
        
        # 標題
        title_label = tk.Label(main_frame, text="Process Capability Analysis Preview", 
                              font=("Arial", 14, "bold"))
        title_label.pack(pady=(0, 10))
        
        # 說明文字
        desc_label = tk.Label(main_frame, 
                             text="Preview calculation results. You can adjust distribution types and recalculate. Click 'Confirm' to generate Excel report.",
                             font=("Arial", 10))
        desc_label.pack(pady=(0, 2))

        method_label = tk.Label(main_frame,
                                text=("Best Fit = lowest AICc among the JMP Process Capability candidates. "
                                      "Non-normal indices use the percentile method. "
                                      "Cpk uses within sigma (average moving range / 1.128) and exists only for Normal, as in JMP."),
                                font=("Arial", 9), fg="#8a8a8a")
        method_label.pack(pady=(0, 10))
        
        # 創建表格框架
        table_frame = tk.Frame(main_frame)
        table_frame.pack(fill="both", expand=True)
        
        # 創建Treeview
        columns = (
            'Variable', 'Distribution', 'LSL', 'Target', 'USL', 'Sample_Mean', 'Sample_StdDev',
            'Ppk', 'Ppl', 'Ppu', 'Pp', 'Cpm', 'Cpk', 'Expected_Outside', 'Observed_Outside'
        )
        self.tree = ttk.Treeview(table_frame, columns=columns, show='headings', height=15)

        column_configs = {
            'Variable': ('Process', 120),
            'Distribution': ('Distribution', 210),
            'LSL': ('LSL', 70),
            'Target': ('Target', 70),
            'USL': ('USL', 70),
            'Sample_Mean': ('Mean', 80),
            'Sample_StdDev': ('Std Dev', 80),
            'Ppk': ('Ppk', 65),
            'Ppl': ('Ppl', 65),
            'Ppu': ('Ppu', 65),
            'Pp': ('Pp', 65),
            'Cpm': ('Cpm', 65),
            'Cpk': ('Cpk (within)', 90),
            'Expected_Outside': ('Expected % Outside', 125),
            'Observed_Outside': ('Observed % Outside', 125)
        }
        
        for col, (heading, width) in column_configs.items():
            self.tree.heading(col, text=heading)
            self.tree.column(col, width=width, anchor='center')
        
        # 添加滾動條
        v_scrollbar = ttk.Scrollbar(table_frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=v_scrollbar.set)
        
        h_scrollbar = ttk.Scrollbar(table_frame, orient="horizontal", command=self.tree.xview)
        self.tree.configure(xscrollcommand=h_scrollbar.set)
        
        # 放置組件
        self.tree.pack(side="left", fill="both", expand=True)
        v_scrollbar.pack(side="right", fill="y")
        h_scrollbar.pack(side="bottom", fill="x")
        
        # 綁定雙擊事件
        self.tree.bind('<Double-1>', self._on_item_double_click)
        
        # 添加右鍵選單功能（複製表格數據）
        self._create_tree_context_menu()
        
        # 按鈕框架
        button_frame = tk.Frame(main_frame)
        button_frame.pack(fill="x", pady=(10, 0))
        
        # 重新計算按鈕
        refresh_btn = tk.Button(button_frame, text="Recalculate", 
                               command=self._refresh_calculations,
                               font=("Arial", 11), width=12)
        refresh_btn.pack(side="left", padx=(0, 10))
        
        # 顯示分布圖按鈕
        plot_btn = tk.Button(button_frame, text="Show Distribution", 
                            command=self._show_distribution_plots,
                            font=("Arial", 11), width=15)
        plot_btn.pack(side="left", padx=(0, 10))

        jmp_btn = tk.Button(button_frame, text="Compare with JMP",
                            command=self._compare_with_jmp,
                            font=("Arial", 11), width=16)
        jmp_btn.pack(side="left", padx=(0, 10))
        
        # 確認按鈕
        confirm_btn = tk.Button(button_frame, text="Confirm & Generate", 
                               command=self._confirm_and_generate,
                               font=("Arial", 11, "bold"), width=18)
        confirm_btn.pack(side="right", padx=(10, 0))
        
        # 取消按鈕
        cancel_btn = tk.Button(button_frame, text="Cancel", 
                              command=self.dialog.destroy,
                              font=("Arial", 11), width=12)
        cancel_btn.pack(side="right")
        
        
    def _calculate_initial_results(self):
        """Fit all candidates per variable and compute the Best Fit capability."""
        if self.core.processed_data is None:
            messagebox.showerror("Error", "No data available for processing")
            return

        for variable in self.core.get_analysis_variables():
            if variable not in self.core.processed_data.columns:
                continue
            data = self.core.processed_data[variable].dropna()  # keeps row order for moving ranges
            if len(data) < 3:
                continue
            aicc_results = self._calculate_aicc_for_variable(data)
            if not aicc_results:
                continue
            self.aicc_results[variable] = aicc_results
            best_dist = next(iter(aicc_results))  # entries are ordered by AICc
            self.current_selections[variable] = best_dist
            self.pc_results[variable] = self._calculate_pc_for_variable(variable, data, best_dist)

        if not self.pc_results:
            messagebox.showwarning(
                "Warning",
                "All distribution fittings failed.\n\n"
                "Possible reasons:\n"
                "• Data has zero variance (all values are the same)\n"
                "• Insufficient data points"
            )

    def _calculate_aicc_for_variable(self, data) -> Dict[str, Dict]:
        """Fit every Best Fit candidate; the returned dict is ordered by AICc."""
        results = {}
        for fitted in ce.best_fit(np.asarray(data, dtype=float), jmp_version=self.jmp_version):
            label = fitted.name + (" (approx.)" if fitted.approximate else "")
            results[fitted.key] = {
                'fit': fitted,
                'params': fitted.params,
                'aicc': fitted.aicc,
                'display_name': label,
            }
        return results

    def _calculate_pc_for_variable(self, variable: str, data: pd.Series, distribution: str) -> Dict:
        """Capability for one variable with the distribution that was fitted for it."""
        lsl, target, usl = self._get_spec_limits(variable)
        values = np.asarray(data, dtype=float)
        entry = self.aicc_results.get(variable, {}).get(distribution)
        fitted = entry['fit'] if entry else ce.fit(values, distribution)
        if fitted is None:
            raise ValueError(f"{distribution} is not available for {variable}")

        cap = ce.capability(values, fitted, lsl, usl, target)
        result = cap.as_dict()
        result.update({
            'variable': variable,
            'distribution': fitted.name + (" (approx.)" if fitted.approximate else ""),
            'distribution_key': fitted.key,
            'parameters': fitted.params_text(),
            'aicc': fitted.aicc,
            'all_aicc': {v['display_name']: v['aicc'] for v in self.aicc_results.get(variable, {}).values()},
            'n_samples': cap.n,
            'sample_mean': cap.mean,
            'sample_std': cap.std,
        })
        return result
        
    def _get_spec_limits(self, variable: str) -> Tuple[Optional[float], Optional[float], Optional[float]]:
        """獲取規格限制"""
        if self.limits_data is None:
            return None, None, None
            
        # 尋找對應的規格
        matching_rows = self.limits_data[self.limits_data['Variable'] == variable]
        
        if len(matching_rows) == 0:
            return None, None, None
            
        row = matching_rows.iloc[0]
        
        lsl = row.get('LSL')
        target = row.get('Target') 
        usl = row.get('USL')
        
        # 處理空值
        lsl = None if pd.isna(lsl) else float(lsl)
        target = None if pd.isna(target) else float(target)
        usl = None if pd.isna(usl) else float(usl)
        
        return lsl, target, usl

    def _create_tree_context_menu(self):
        """創建表格的右鍵選單"""
        self.tree_context_menu = tk.Menu(self.tree, tearoff=0)
        self.tree_context_menu.add_command(label="Copy Selected Row", command=self._copy_selected_row)
        self.tree_context_menu.add_command(label="Copy All Data", command=self._copy_all_data)
        self.tree_context_menu.add_separator()
        self.tree_context_menu.add_command(label="Export to CSV", command=self._export_to_csv)
        
        def show_context_menu(event):
            try:
                self.tree_context_menu.tk_popup(event.x_root, event.y_root)
            finally:
                self.tree_context_menu.grab_release()
        
        # 綁定右鍵點擊
        self.tree.bind("<Button-2>", show_context_menu)  # macOS
        self.tree.bind("<Button-3>", show_context_menu)  # Windows/Linux
    
    def _copy_selected_row(self):
        """複製選中的行到剪貼簿"""
        selected_items = self.tree.selection()
        if not selected_items:
            messagebox.showinfo("Notice", "Please select rows to copy first")
            return
        
        # 獲取欄位名稱
        columns = self.tree['columns']
        
        # 複製選中的行
        copied_text = []
        for item in selected_items:
            values = self.tree.item(item)['values']
            row_text = '\t'.join(str(v) for v in values)
            copied_text.append(row_text)
        
        # 複製到剪貼簿
        self.dialog.clipboard_clear()
        self.dialog.clipboard_append('\n'.join(copied_text))
        
        messagebox.showinfo("Success", f"Copied {len(selected_items)} row(s)")
    
    def _copy_all_data(self):
        """複製所有數據到剪貼簿（包含標題）"""
        # 獲取欄位名稱
        columns = self.tree['columns']
        headers = [self.tree.heading(col)['text'] for col in columns]
        
        # 添加標題行
        copied_text = ['\t'.join(headers)]
        
        # 添加所有數據行
        for item in self.tree.get_children():
            values = self.tree.item(item)['values']
            row_text = '\t'.join(str(v) for v in values)
            copied_text.append(row_text)
        
        # 複製到剪貼簿
        self.dialog.clipboard_clear()
        self.dialog.clipboard_append('\n'.join(copied_text))
        
        messagebox.showinfo("Success", f"Copied all table data ({len(copied_text)-1} row(s))")
    
    def _export_to_csv(self):
        """匯出表格數據為CSV文件"""
        from tkinter import filedialog
        import csv
        from datetime import datetime
        
        # 選擇儲存位置
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        default_filename = f"PC_Results_{timestamp}.csv"
        
        file_path = filedialog.asksaveasfilename(
            defaultextension=".csv",
            filetypes=[("CSV files", "*.csv"), ("All files", "*.*")],
            initialfile=default_filename
        )
        
        if not file_path:
            return
        
        try:
            # 獲取欄位名稱
            columns = self.tree['columns']
            headers = [self.tree.heading(col)['text'] for col in columns]
            
            # 寫入CSV
            with open(file_path, 'w', newline='', encoding='utf-8-sig') as f:
                writer = csv.writer(f)
                writer.writerow(headers)
                
                for item in self.tree.get_children():
                    values = self.tree.item(item)['values']
                    writer.writerow(values)
            
            messagebox.showinfo("Success", f"Data exported to:\n{file_path}")
        
        except Exception as e:
            messagebox.showerror("Error", f"Export failed: {str(e)}")

    @staticmethod
    def _fmt(value, digits: int = 3) -> str:
        if value is None:
            return "-"
        try:
            value = float(value)
        except (TypeError, ValueError):
            return str(value)
        return f"{value:.{digits}f}" if np.isfinite(value) else "-"

    def _populate_tree(self):
        """Fill the table; indices show 3 decimals like JMP."""
        for item in self.tree.get_children():
            self.tree.delete(item)

        f = self._fmt
        for variable, r in self.pc_results.items():
            values = (
                r['variable'], r['distribution'],
                f(r['lsl']), f(r['target']), f(r['usl']),
                f(r['sample_mean']), f(r['sample_std']),
                f(r.get('ppk')), f(r.get('ppl')), f(r.get('ppu')), f(r.get('pp')), f(r.get('cpm')),
                f(r.get('cpk')),
                f(r.get('expected_outside'), 4), f(r.get('observed_outside'), 2),
            )
            self.tree.insert('', 'end', values=values)

    def _on_item_double_click(self, event):
        """處理項目雙擊事件"""
        selected_item = self.tree.selection()[0] if self.tree.selection() else None
        if not selected_item:
            return
            
        # 獲取變數名稱
        variable = self.tree.item(selected_item)['values'][0]
        
        # 顯示分布選擇對話框
        self._show_distribution_selection_dialog(variable)
        
    def _show_distribution_selection_dialog(self, variable: str):
        """顯示分布選擇對話框"""
        if variable not in self.aicc_results:
            messagebox.showwarning("Warning", f"AICc results not found for variable {variable}")
            return
            
        # 創建新對話框
        selection_dialog = tk.Toplevel(self.dialog)
        selection_dialog.title(f"Select Distribution - {variable}")
        selection_dialog.geometry("600x500")  # 增大視窗尺寸
        selection_dialog.grab_set()
        
        # 標題
        title_label = tk.Label(selection_dialog, text=f"Select Distribution for {variable}", 
                              font=("Arial", 12, "bold"))
        title_label.pack(pady=10)
        
        # 說明
        desc_label = tk.Label(selection_dialog, text="Distributions sorted by AICc (lower is better). (approx.) = estimator not fully published by JMP.")
        desc_label.pack(pady=(0, 10))
        
        # 創建分布列表
        aicc_data = self.aicc_results[variable]
        sorted_distributions = sorted(aicc_data.items(), key=lambda x: x[1]['aicc'])
        
        # 選擇變數
        selected_dist = tk.StringVar(value=self.current_selections[variable])
        
        # 分布選項
        for dist_name, dist_data in sorted_distributions:
            text = f"{dist_data['display_name']}  (AICc: {dist_data['aicc']:.3f})"
            rb = tk.Radiobutton(selection_dialog, text=text, variable=selected_dist, 
                               value=dist_name, font=("Arial", 10))
            rb.pack(anchor='w', padx=20, pady=2)
            
        # 按鈕框架
        btn_frame = tk.Frame(selection_dialog)
        btn_frame.pack(fill="x", pady=20, padx=20)
        
        def apply_selection():
            old_dist = self.current_selections[variable]
            new_dist = selected_dist.get()
            
            if old_dist != new_dist:
                # 更新選擇
                self.current_selections[variable] = new_dist
                
                # 重新計算該變數的PC結果
                data = self.core.processed_data[variable].dropna()
                new_result = self._calculate_pc_for_variable(variable, data, new_dist)
                self.pc_results[variable] = new_result
                
                # 更新表格
                self._populate_tree()
                
                messagebox.showinfo("Success", f"Distribution for {variable} updated to {self.distribution_names.get(new_dist, new_dist)}")
                
            selection_dialog.destroy()
            
        # 確認按鈕
        apply_btn = tk.Button(btn_frame, text="Apply", command=apply_selection,
                             font=("Arial", 11, "bold"), width=10)
        apply_btn.pack(side="right", padx=(10, 0))
        
        # 取消按鈕  
        cancel_btn = tk.Button(btn_frame, text="Cancel", command=selection_dialog.destroy,
                              font=("Arial", 11), width=10)
        cancel_btn.pack(side="right")
        
    def _refresh_calculations(self):
        """重新計算所有結果"""
        # 重新計算所有變數
        for variable in self.current_selections.keys():
            if variable in self.core.processed_data.columns:
                data = self.core.processed_data[variable].dropna()
                dist = self.current_selections[variable]
                new_result = self._calculate_pc_for_variable(variable, data, dist)
                self.pc_results[variable] = new_result
                
        # 更新表格
        self._populate_tree()
        messagebox.showinfo("Complete", "All calculations updated")
        
    def _confirm_and_generate(self):
        """確認並生成Excel報告"""
        try:
            # 使用當前的結果生成報告
            output_path = self.calculator.generate_excel_report_from_results(
                self.pc_results, 
                self.core.file_name,
                self.core.file_path
            )
            
            if output_path:
                messagebox.showinfo("Success", f"Excel report generated:\n{output_path}")
                self.dialog.destroy()
            else:
                messagebox.showerror("Error", "Failed to generate Excel report")
                
        except Exception as e:
            messagebox.showerror("Error", f"Error occurred while generating report:\n{str(e)}")
    
    # ------------------------------------------------------------------
    # Side-by-side check against JMP
    # ------------------------------------------------------------------

    def _jmp_variable_specs(self):
        """One VariableSpec per analysed variable, with the distribution selected here."""
        specs = []
        for variable, result in self.pc_results.items():
            specs.append(jmp_bridge.VariableSpec(
                name=variable,
                distribution=self.current_selections.get(variable, "best"),
                lsl=result.get('lsl'), usl=result.get('usl'), target=result.get('target')))
        return specs

    def _compare_with_jmp(self):
        """Run JMP here if it is installed, or hand a script to someone who has JMP."""
        if not self.pc_results:
            messagebox.showwarning("Warning", "No results to compare")
            return
        jmp_path = jmp_bridge.find_jmp()
        win = tk.Toplevel(self.dialog)
        win.title("Compare with JMP")
        win.geometry("640x300")
        status = (f"JMP found: {jmp_path}" if jmp_path else
                  "JMP is not installed on this computer. Save the script, run it on a computer "
                  "with JMP, then load the CSV files it writes.")
        tk.Label(win, text=status, wraplength=600, justify="left", font=("Arial", 10)).pack(padx=15, pady=15)
        tk.Label(win, text=("JMP uses the same data rows and the distribution selected in this table, "
                            "so the two results can be compared value by value."),
                 wraplength=600, justify="left", font=("Arial", 9), fg="#8a8a8a").pack(padx=15)
        btns = tk.Frame(win)
        btns.pack(pady=20)
        run_btn = tk.Button(btns, text="Run in JMP now", width=16,
                            command=lambda: self._run_jmp_now(win, jmp_path))
        run_btn.pack(side="left", padx=6)
        if not jmp_path:
            run_btn.config(state="disabled")
        tk.Button(btns, text="Save script for JMP...", width=18,
                  command=self._save_jmp_package).pack(side="left", padx=6)
        tk.Button(btns, text="Load JMP results...", width=18,
                  command=self._load_jmp_results).pack(side="left", padx=6)
        tk.Button(win, text="Close", width=10, command=win.destroy).pack(pady=(0, 10))

    def _analysed_data(self) -> pd.DataFrame:
        return self.core.processed_data[list(self.pc_results.keys())]

    def _run_jmp_now(self, parent, jmp_path):
        import tempfile
        import threading
        folder = tempfile.mkdtemp(prefix="omt_jmp_")
        specs = self._jmp_variable_specs()
        data = self._analysed_data()
        state = {}

        def work():
            try:
                state['tables'] = jmp_bridge.run_capability_in_jmp(data, specs, folder, jmp_path)
            except Exception as e:  # reported in the UI thread below
                state['error'] = e

        def poll():
            if thread.is_alive():
                parent.after(500, poll)
                return
            parent.config(cursor="")
            if 'error' in state:
                messagebox.showerror("JMP", f"JMP run failed:\n{state['error']}\n\nFiles: {folder}")
                return
            self._show_jmp_comparison(list(state['tables'].values()), source=folder)

        parent.config(cursor="watch")
        thread = threading.Thread(target=work, daemon=True)
        thread.start()
        parent.after(500, poll)

    def _save_jmp_package(self):
        from tkinter import filedialog
        folder = filedialog.askdirectory(title="Folder for the JMP script and data")
        if not folder:
            return
        files = jmp_bridge.write_jmp_package(self._analysed_data(), self._jmp_variable_specs(), folder)
        messagebox.showinfo(
            "JMP script saved",
            "Open this script in JMP and run it:\n"
            f"{files['script']}\n\n"
            "It writes jmp_overall.csv and jmp_within.csv into the same folder. "
            "Then click 'Load JMP results...' and pick those files.")

    def _load_jmp_results(self):
        from tkinter import filedialog
        paths = filedialog.askopenfilenames(title="JMP summary CSV files",
                                            filetypes=[("CSV files", "*.csv"), ("All files", "*.*")])
        if not paths:
            return
        try:
            tables = [jmp_bridge.read_jmp_summary(p) for p in paths]
        except Exception as e:
            messagebox.showerror("Error", f"Could not read JMP results:\n{e}")
            return
        self._show_jmp_comparison(tables, source=", ".join(paths))

    def _show_jmp_comparison(self, tables, source=""):
        table = jmp_bridge.compare(self.pc_results, tables)
        win = tk.Toplevel(self.dialog)
        win.title("Ours vs JMP")
        win.geometry("820x520")
        matched = int(table["Match"].sum()) if len(table) else 0
        tk.Label(win, text=f"{matched} of {len(table)} values match within tolerance "
                           f"(indices ±{jmp_bridge.DEFAULT_TOLERANCE['index']}, "
                           f"percent ±{jmp_bridge.DEFAULT_TOLERANCE['percent']})",
                 font=("Arial", 11, "bold")).pack(pady=(10, 2))
        tk.Label(win, text=f"JMP results: {source}", font=("Arial", 9), fg="#8a8a8a",
                 wraplength=780).pack(pady=(0, 8))
        cols = list(table.columns)
        tree = ttk.Treeview(win, columns=cols, show='headings', height=18)
        for c in cols:
            tree.heading(c, text=c)
            tree.column(c, width=120, anchor='center')
        for _, r in table.iterrows():
            tree.insert('', 'end', values=(r['Variable'], r['Metric'], f"{r['Ours']:.6f}", f"{r['JMP']:.6f}",
                                           f"{r['Difference']:+.6f}", "yes" if r['Match'] else "NO"))
        tree.pack(fill="both", expand=True, padx=10)
        win.lift()
        win.focus_force()

        def export():
            from tkinter import filedialog
            path = filedialog.asksaveasfilename(defaultextension=".csv", initialfile="ours_vs_jmp.csv",
                                                filetypes=[("CSV files", "*.csv")])
            if path:
                table.to_csv(path, index=False, encoding="utf-8-sig")

        bar = tk.Frame(win)
        bar.pack(pady=8)
        tk.Button(bar, text="Export to CSV", command=export, width=14).pack(side="left", padx=6)
        tk.Button(bar, text="Close", command=win.destroy, width=10).pack(side="left", padx=6)
        return table

    def _show_distribution_plots(self):
        """顯示分布比較圖"""
        selected_item = self.tree.selection()[0] if self.tree.selection() else None
        if not selected_item:
            messagebox.showwarning("Warning", "Please select a variable first")
            return
            
        variable = self.tree.item(selected_item)['values'][0]
        if variable not in self.core.processed_data.columns:
            messagebox.showerror("Error", f"Variable {variable} not found")
            return
            
        data = self.core.processed_data[variable].dropna()
        if len(data) < 3:
            messagebox.showerror("Error", "Insufficient data")
            return
            
        # 創建分布比較對話框
        self._create_distribution_plot_dialog(variable, data)
    
    def _create_distribution_plot_dialog(self, variable: str, data: pd.Series):
        """創建分布比較圖對話框"""
        try:
            import matplotlib.pyplot as plt
            from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
            import matplotlib.patches as patches
        except ImportError:
            messagebox.showerror("Error", "matplotlib is required to display charts")
            return
            
        # 創建新對話框
        plot_dialog = tk.Toplevel(self.dialog)
        plot_dialog.title(f"Distribution Comparison - {variable}")
        plot_dialog.geometry("1400x900")  # 進一步增大視窗
        plot_dialog.grab_set()
        
        # 創建 matplotlib 圖形
        fig, ax = plt.subplots(figsize=(12, 8))
        
        # 畫直方圖
        n_bins = min(50, max(10, len(data) // 10))
        counts, bins, patches_hist = ax.hist(data, bins=n_bins, density=True, alpha=0.6, 
                                           color='lightblue', edgecolor='black', label='Data Histogram')
        
        # AICc results, best first
        if variable in self.aicc_results:
            aicc_data = self.aicc_results[variable]
            sorted_distributions = sorted(aicc_data.items(), key=lambda x: x[1]['aicc'])
            
            # 準備分布曲線顏色
            colors = ['red', 'green', 'orange', 'purple', 'brown', 'pink', 'gray', 'olive', 'cyan', 'magenta']
            x_range = np.linspace(data.min(), data.max(), 1000)
            
            # 獲取規格限制線
            lsl, target, usl = self._get_spec_limits(variable)
            
            # 畫規格限制線
            if lsl is not None:
                ax.axvline(lsl, color='red', linestyle='--', linewidth=2, label=f'LSL={lsl:.3f}')
            if target is not None:
                ax.axvline(target, color='green', linestyle='--', linewidth=2, label=f'Target={target:.3f}')
            if usl is not None:
                ax.axvline(usl, color='red', linestyle='--', linewidth=2, label=f'USL={usl:.3f}')
            
            # 畫分布曲線
            for i, (dist_name, dist_data) in enumerate(sorted_distributions[:8]):  # 最多顯示8條曲線
                if i < len(colors):
                    color = colors[i]
                    try:
                        y_values = dist_data['fit'].pdf(x_range)
                        if y_values is not None:
                            label = f"{dist_data['display_name']} (AICc: {dist_data['aicc']:.2f})"
                            ax.plot(x_range, y_values, color=color, linewidth=2, label=label)
                    except Exception as e:
                        print(f"⚠️ 無法畫 {dist_name} 曲線: {str(e)}")
        
        # 設定圖表
        ax.set_xlabel(f'{variable}', fontsize=12)
        ax.set_ylabel('Density', fontsize=12)
        ax.set_title(f'Distribution Comparison - {variable}', fontsize=14, fontweight='bold')
        ax.legend(bbox_to_anchor=(1.05, 1), loc='upper left')
        ax.grid(True, alpha=0.3)
        
        # 調整佈局
        plt.tight_layout()
        
        # 嵌入到 tkinter
        canvas = FigureCanvasTkAgg(fig, plot_dialog)
        canvas.draw()
        canvas.get_tk_widget().pack(fill="both", expand=True)
        
        # 關閉按鈕
        btn_frame = tk.Frame(plot_dialog)
        btn_frame.pack(fill="x", pady=10)
        tk.Button(btn_frame, text="Close", command=plot_dialog.destroy,
                 font=("Arial", 11), width=12).pack()
