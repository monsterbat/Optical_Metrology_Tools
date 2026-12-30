#!/usr/bin/env python3
"""
Process Capability Python Only - Core Module
完全使用Python實現的數據處理和過程能力分析
Author: SC Hsiao
Version: 1.0
"""

import pandas as pd
import numpy as np
import os
from datetime import datetime
from typing import Dict, List, Tuple, Optional, Any
from scipy import stats
import warnings

from src.utils.csv_files import read_csv

warnings.filterwarnings('ignore')

def quantile_range_bounds(values, tail: float, q: float) -> Tuple[float, float]:
    """Bounds of JMP's Quantile Range Outliers: [Q(tail) - q*R, Q(1-tail) + q*R], R = Q(1-tail) - Q(tail).

    Quantiles follow JMP's definition: rank (n+1)p, linear interpolation between the
    neighbouring sorted values, clamped to the smallest and largest value. That is
    numpy's "weibull" method; pandas' default (rank 1+(n-1)p) gives slightly different bounds.
    """
    v = np.asarray(values, dtype=float)
    v = v[np.isfinite(v)]
    lo, hi = np.quantile(v, [tail, 1.0 - tail], method="weibull")
    spread = hi - lo
    return float(lo - q * spread), float(hi + q * spread)


class PythonPCCore:
    """Pure Python Process Capability Analysis Core Class"""
    
    def __init__(self):
        self.raw_data = None
        self.processed_data = None
        self.limits_data = None
        self.selected_variables = []  # 使用者在介面上自己選
        self.file_path = None
        self.file_name = None
        
        # 預設column names (based on JSL script)
        self.sn_col_name = "SerialNumber"
        self.judge_col_name = "OverallResult"
        self.date_col_name = "StartTime"
        self.pass_values = ["PASS"]
        self.fail_values = ["FAIL"]
        
        # Outlier detection parameters
        self.tail_quantile = 0.1
        self.q_value = 3

        # The classic window saves excluded rows as a CSV next to the data file;
        # the new window lists them in its Excluded rows tab instead and turns this off.
        self.save_excluded_files = True
        
    def load_data_file(self, file_path: str, sheet_name: str = None, data_start_row: int = 1) -> bool:
        """
        載入CSV或Excel檔案
        
        Args:
            file_path: 檔案路徑
            sheet_name: Excel工作表名稱 (CSV檔案時為None)
            data_start_row: 數據開始行號 (0-based, 預設為1即第二行)
        
        Returns:
            bool: 載入成功返回True
        """
        try:
            self.file_path = file_path
            self.file_name = os.path.splitext(os.path.basename(file_path))[0]
            
            if file_path.lower().endswith('.csv'):
                # 讀取CSV檔案
                if data_start_row > 0:
                    # data_start_row是1-based，轉換為0-based，然後跳過從第1行到data_start_row-1行
                    skip_rows = list(range(1, data_start_row)) if data_start_row > 1 else None
                    self.raw_data = read_csv(file_path, header=0, skiprows=skip_rows)
                else:
                    self.raw_data = read_csv(file_path)
            elif file_path.lower().endswith(('.xlsx', '.xls')):
                # 讀取Excel檔案
                if data_start_row > 0:
                    # data_start_row是1-based，轉換為0-based，然後跳過從第1行到data_start_row-1行
                    skip_rows = list(range(1, data_start_row)) if data_start_row > 1 else None
                    if sheet_name:
                        self.raw_data = pd.read_excel(file_path, sheet_name=sheet_name, header=0, skiprows=skip_rows)
                    else:
                        self.raw_data = pd.read_excel(file_path, header=0, skiprows=skip_rows)
                else:
                    if sheet_name:
                        self.raw_data = pd.read_excel(file_path, sheet_name=sheet_name)
                    else:
                        self.raw_data = pd.read_excel(file_path)
            else:
                raise ValueError("不支援的檔案格式，請使用CSV或Excel檔案")
            
            # 初始化processed_data
            self.processed_data = self.raw_data.copy()
            
            print(f"✅ 成功載入檔案: {os.path.basename(file_path)}")
            print(f"   數據形狀: {self.raw_data.shape}")
            print(f"   欄位: {list(self.raw_data.columns)}")
            
            return True
            
        except Exception as e:
            print(f"❌ 載入檔案失敗: {str(e)}")
            return False
    
    def get_excel_sheets(self, file_path: str) -> List[str]:
        """取得Excel檔案的所有工作表名稱"""
        try:
            if file_path.lower().endswith(('.xlsx', '.xls')):
                excel_file = pd.ExcelFile(file_path)
                return excel_file.sheet_names
            else:
                return []
        except Exception:
            return []
    
    def get_columns(self) -> List[str]:
        """取得當前數據的所有欄位名稱"""
        if self.raw_data is not None:
            return list(self.raw_data.columns)
        return []
    
    def validate_required_columns(self) -> bool:
        """驗證必要欄位是否存在"""
        if self.processed_data is None:
            return False
        
        columns = list(self.processed_data.columns)
        missing_cols = []
        
        print(f"🔍 檢查必要欄位...")
        print(f"   尋找欄位: {self.sn_col_name}, {self.judge_col_name}, {self.date_col_name}")
        print(f"   可用欄位前10個: {columns[:10]}")
        
        if self.sn_col_name not in columns:
            missing_cols.append(self.sn_col_name)
        else:
            print(f"   ✅ 找到 {self.sn_col_name}")
            
        if self.judge_col_name not in columns:
            missing_cols.append(self.judge_col_name)
        else:
            print(f"   ✅ 找到 {self.judge_col_name}")
            
        if self.date_col_name not in columns:
            missing_cols.append(self.date_col_name)
        else:
            print(f"   ✅ 找到 {self.date_col_name}")
        
        if missing_cols:
            print(f"❌ 缺少必要欄位: {missing_cols}")
            # 嘗試尋找類似的欄位名稱
            for missing_col in missing_cols:
                similar_cols = []
                for col in columns:
                    # 確保col是字串類型
                    col_str = str(col)
                    missing_col_str = str(missing_col)
                    if (missing_col_str.lower() in col_str.lower() or 
                        col_str.lower() in missing_col_str.lower()):
                        similar_cols.append(col_str)
                        
                if similar_cols:
                    print(f"   可能的相似欄位 ({missing_col}): {similar_cols}")
            return False
        
        print(f"✅ 所有必要欄位都存在")
        return True
    
    def exclude_duplicates(self) -> Tuple[bool, str]:
        """Remove retests with the AAB rule of scripts/jsl/duplicate_process.jsl.

        Rows of one serial number are ordered by test time; times that cannot be
        parsed go last, in file order. Only the first three tests count: the first
        PASS among them is kept, and when none of them passed, the last of them is
        kept (the third, or the second when there are only two). Tests after the
        third are always removed. Rows without a serial number are kept.
        The result is ordered by the first appearance of each serial number.

        Returns:
            Tuple[bool, str]: (success, message)
        """
        if not self.validate_required_columns():
            return False, "Missing required columns"

        try:
            df = self.processed_data.reset_index(drop=True)
            original_count = len(df)
            order, keep = self._aab_order_and_keep(df)
            ordered = df.iloc[order]
            excluded_rows = ordered[~keep]
            if len(excluded_rows) > 0:
                self._save_excluded_data(excluded_rows, "duplicate")
            self.processed_data = ordered[keep].reset_index(drop=True)

            message = "✅ AAB duplicate removal completed\n"
            message += f"   Original data: {original_count} records\n"
            message += f"   Removed duplicates: {len(excluded_rows)} records\n"
            message += f"   Remaining data: {len(self.processed_data)} records"
            print(message)
            return True, message

        except Exception as e:
            error_msg = f"❌ AAB duplicate removal failed: {str(e)}"
            print(error_msg)
            import traceback
            traceback.print_exc()
            return False, error_msg

    @staticmethod
    def _parse_test_times(values: pd.Series) -> pd.Series:
        """Test times as datetimes; text must start with YYYYMMDD-HHMMSS, anything else is NaT."""
        if pd.api.types.is_datetime64_any_dtype(values):
            return values
        stamp = values.astype(str).str.strip().str.extract(r"^(\d{8}-\d{6})", expand=False)
        return pd.to_datetime(stamp, format="%Y%m%d-%H%M%S", errors="coerce")

    def _aab_order_and_keep(self, df: pd.DataFrame) -> Tuple[np.ndarray, np.ndarray]:
        """Row positions in output order, and which of those rows the AAB rule keeps."""
        n = len(df)
        pos = np.arange(n)
        codes, _ = pd.factorize(df[self.sn_col_name])  # -1 = no serial number
        valid = codes >= 0
        first = pos.copy()  # group key: first row of the serial number; rows without one stand alone
        if valid.any():
            _, at = np.unique(codes[valid], return_index=True)
            first[valid] = pos[valid][at][codes[valid]]

        times = self._parse_test_times(df[self.date_col_name])
        missing = times.isna().to_numpy()
        t = times.to_numpy(dtype="datetime64[ns]").astype("int64")
        t = np.where(missing, np.iinfo(np.int64).max, t)
        order = np.lexsort((pos, t, first))

        group = pd.Series(first[order])
        by = group.groupby(group.to_numpy())
        test_no = by.cumcount().to_numpy() + 1
        tests = by.transform("size").to_numpy()
        passed = df[self.judge_col_name].iloc[order].astype(str).isin(self.pass_values).to_numpy()
        pass_no = pd.Series(np.where(passed & (test_no <= 3), test_no, 4))
        first_pass = pass_no.groupby(group.to_numpy()).transform("min").to_numpy()
        kept_no = np.where(first_pass <= 3, first_pass, np.minimum(tests, 3))
        return order, test_no == kept_no

    def load_spec_limits(self, limits_file_path: str) -> Tuple[bool, str]:
        """
        載入規格限制檔案
        
        Args:
            limits_file_path: limits檔案路徑
            
        Returns:
            Tuple[bool, str]: (成功/失敗, 訊息)
        """
        try:
            if limits_file_path.lower().endswith('.csv'):
                limits_df = read_csv(limits_file_path)
            elif limits_file_path.lower().endswith(('.xlsx', '.xls')):
                limits_df = pd.read_excel(limits_file_path)
            else:
                return False, "Unsupported file format"
            
            # 驗證limits檔案格式
            required_cols = ['Variable', 'LSL', 'USL', 'Target']
            if not all(col in limits_df.columns for col in required_cols):
                return False, f"Limits file must contain columns: {required_cols}"
            
            self.limits_data = limits_df
            
            message = f"✅ Successfully loaded spec limits file\n"
            message += f"   Number of variables: {len(limits_df)}\n"
            message += f"   Variables: {list(limits_df['Variable'].values)}"
            
            print(message)
            return True, message
            
        except Exception as e:
            error_msg = f"❌ Failed to load spec limits file: {str(e)}"
            print(error_msg)
            return False, error_msg
    
    def exclude_outliers(self, tail_quantile: float = None, q_value: float = None) -> Tuple[bool, str]:
        """
        移除異常值 - 使用quantile-based方法
        
        Args:
            tail_quantile: 尾部分位數 (預設0.1)
            q_value: Q值 (預設3)
            
        Returns:
            Tuple[bool, str]: (成功/失敗, 訊息)
        """
        if self.processed_data is None:
            return False, "沒有可處理的數據"
        
        # 使用傳入的參數或預設值
        if tail_quantile is not None:
            self.tail_quantile = tail_quantile
        if q_value is not None:
            self.q_value = q_value
        
        try:
            original_count = len(self.processed_data)
            outlier_indices = set()
            
            # 只對選定的分析變數進行異常值檢測，而不是所有數值型欄位
            analysis_variables = self.get_analysis_variables()
            
            print(f"🔍 對以下變數進行異常值檢測: {analysis_variables}")
            
            for col in analysis_variables:
                if col in self.processed_data.columns:
                    data = self.processed_data[col].dropna()
                    
                    if len(data) > 0:
                        lower_bound, upper_bound = quantile_range_bounds(data, self.tail_quantile, self.q_value)
                        
                        # 找出outliers
                        col_outliers = self.processed_data[
                            (self.processed_data[col] < lower_bound) | 
                            (self.processed_data[col] > upper_bound)
                        ].index
                        
                        outlier_indices.update(col_outliers)
                        
                        if len(col_outliers) > 0:
                            print(f"   變數 {col}: 發現 {len(col_outliers)} 個異常值 (界限: {lower_bound:.6f} ~ {upper_bound:.6f})")
                        else:
                            print(f"   變數 {col}: 無異常值")
                else:
                    print(f"   ⚠️ 變數 {col} 不存在於數據中")
            
            # 提取outlier數據
            if outlier_indices:
                outlier_data = self.processed_data.loc[list(outlier_indices)]
                self._save_excluded_data(outlier_data, "outlier")
                
                # 從主數據中移除outliers
                self.processed_data = self.processed_data.drop(list(outlier_indices))
            
            outlier_count = len(outlier_indices)
            final_count = len(self.processed_data)
            
            message = f"✅ Outlier removal completed\n"
            message += f"   Original data: {original_count} records\n"
            message += f"   Removed outliers: {outlier_count} records\n"
            message += f"   Remaining data: {final_count} records\n"
            message += f"   Parameters: Tail Quantile={self.tail_quantile}, Q={self.q_value}"
            
            print(message)
            return True, message
            
        except Exception as e:
            error_msg = f"❌ Outlier removal failed: {str(e)}"
            print(error_msg)
            return False, error_msg
    
    def _save_excluded_data(self, excluded_data: pd.DataFrame, data_type: str):
        """儲存被排除的數據"""
        if not self.save_excluded_files:
            return
        try:
            if self.file_path and len(excluded_data) > 0:
                # 生成檔案名稱
                timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                output_name = f"{self.file_name}_{timestamp}_{data_type}_data.csv"
                output_path = os.path.join(os.path.dirname(self.file_path), output_name)
                
                # 儲存CSV檔案
                excluded_data.to_csv(output_path, index=False)
                print(f"📁 已儲存{data_type}數據: {output_name}")
                
        except Exception as e:
            print(f"⚠️ 儲存{data_type}數據失敗: {str(e)}")
    
    def set_analysis_variables(self, variables: List[str]):
        """設定要分析的變數"""
        if self.processed_data is not None:
            available_vars = list(self.processed_data.columns)
            valid_vars = [var for var in variables if var in available_vars]
            
            if valid_vars:
                self.selected_variables = valid_vars
                print(f"✅ 已設定分析變數: {self.selected_variables}")
            else:
                print(f"❌ 沒有找到有效的分析變數")
        else:
            self.selected_variables = variables
    
    def get_analysis_variables(self) -> List[str]:
        """取得目前設定的分析變數"""
        return self.selected_variables.copy()
    
    def get_available_variables(self) -> List[str]:
        """取得所有可用的數值型變數"""
        if self.processed_data is not None:
            numeric_columns = self.processed_data.select_dtypes(include=[np.number]).columns
            # 排除系統欄位
            system_cols = [self.sn_col_name, self.judge_col_name, self.date_col_name]
            return [col for col in numeric_columns if col not in system_cols]
        return []
    
    def get_data_summary(self) -> Dict[str, Any]:
        """取得數據摘要資訊"""
        if self.processed_data is None:
            return {}
        
        summary = {
            'total_records': len(self.processed_data),
            'total_columns': len(self.processed_data.columns),
            'numeric_columns': len(self.get_available_variables()),
            'selected_variables': self.selected_variables.copy(),
            'has_limits': self.limits_data is not None
        }
        
        if self.limits_data is not None:
            summary['limits_variables'] = list(self.limits_data['Variable'].values)
        
        return summary
