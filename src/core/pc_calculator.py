#!/usr/bin/env python3
"""
Process Capability Calculator - Python only.

Thin layer over src.core.capability_engine: Best Fit selection, JMP-aligned
capability indices, and the Excel report.
"""

import os
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from src.core import capability_engine as ce

# Result keys copied from capability_engine.Capability into report rows.
CAPABILITY_FIELDS = (
    'ppk', 'ppl', 'ppu', 'pp', 'cpm', 'cpk', 'cpl', 'cpu', 'cp', 'cpm_within', 'within_sigma',
    'expected_below', 'expected_above', 'expected_outside',
    'expected_within_below', 'expected_within_above', 'expected_within_outside',
    'observed_below', 'observed_above', 'observed_outside', 'approximate',
)

# (Excel column, result key) in report order.
REPORT_COLUMNS = (
    ('Variable', 'variable'),
    ('Sample_Count', 'sample_count'),
    ('Sample_Mean', 'sample_mean'),
    ('Sample_Std', 'sample_std'),
    ('Best_Distribution', 'best_distribution'),
    ('Distribution_Parameters', 'distribution_parameters'),
    ('AICc', 'best_aicc'),
    ('Approximate_Fit', 'approximate'),
    ('LSL', 'lsl'),
    ('Target', 'target'),
    ('USL', 'usl'),
    ('PPK', 'ppk'),
    ('PPL', 'ppl'),
    ('PPU', 'ppu'),
    ('PP', 'pp'),
    ('CPM', 'cpm'),
    ('CPK', 'cpk'),
    ('CPL', 'cpl'),
    ('CPU', 'cpu'),
    ('CP', 'cp'),
    ('CPM_Within', 'cpm_within'),
    ('Within_Sigma', 'within_sigma'),
    ('Expected_%_Below_LSL', 'expected_below'),
    ('Expected_%_Above_USL', 'expected_above'),
    ('Expected_%_Outside', 'expected_outside'),
    ('Expected_Within_%_Outside', 'expected_within_outside'),
    ('Observed_%_Below_LSL', 'observed_below'),
    ('Observed_%_Above_USL', 'observed_above'),
    ('Observed_%_Outside', 'observed_outside'),
)


class ProcessCapabilityCalculator:
    """Process capability calculator backed by capability_engine."""

    def __init__(self, jmp_version: int = 19):
        self.jmp_version = jmp_version

    def perform_best_fit_analysis(self, data: pd.DataFrame, variables: List[str]) -> Dict[str, Any]:
        """Best Fit (lowest AICc) for each variable."""
        results = {}
        for variable in variables:
            if variable not in data.columns:
                continue
            var_data = data[variable].dropna()
            if len(var_data) < 3:
                continue
            fits = ce.best_fit(var_data.to_numpy(dtype=float), jmp_version=self.jmp_version)
            if not fits:
                continue
            results[variable] = {
                'best_distribution': fits[0].name,
                'best_key': fits[0].key,
                'best_aicc': fits[0].aicc,
                'distribution_parameters': fits[0].params_text(),
                'all_distributions': {f.name: f.aicc for f in fits},
                'fits': fits,
                'data_count': len(var_data),
                'data_mean': float(var_data.mean()),
                'data_std': float(var_data.std()),
                'data_min': float(var_data.min()),
                'data_max': float(var_data.max()),
            }
        return results

    def calculate_process_capability(self, data: pd.DataFrame, variables: List[str],
                                     limits_data: pd.DataFrame = None) -> Dict[str, Any]:
        """Best Fit plus capability indices for each variable."""
        results = {}
        for variable, info in self.perform_best_fit_analysis(data, variables).items():
            lsl, usl, target = self._get_spec_limits(variable, limits_data)
            values = data[variable].dropna().to_numpy(dtype=float)
            cap = ce.capability(values, info['fits'][0], lsl, usl, target)
            row = {k: v for k, v in info.items() if k != 'fits'}
            row.update({k: getattr(cap, k) for k in CAPABILITY_FIELDS})
            row.update({'variable': variable, 'sample_count': cap.n, 'sample_mean': cap.mean,
                        'sample_std': cap.std, 'lsl': lsl, 'usl': usl, 'target': target})
            results[variable] = row
        return results

    def _get_spec_limits(self, variable: str, limits_data: pd.DataFrame) -> Tuple[Optional[float], Optional[float], Optional[float]]:
        """Return (LSL, USL, Target) for a variable; None when not set."""
        lsl = usl = target = None
        if limits_data is not None:
            var_limits = limits_data[limits_data['Variable'] == variable]
            if len(var_limits) > 0:
                row = var_limits.iloc[0]
                lsl = float(row['LSL']) if pd.notna(row.get('LSL', None)) else None
                usl = float(row['USL']) if pd.notna(row.get('USL', None)) else None
                target = float(row['Target']) if pd.notna(row.get('Target', None)) else None
        return lsl, usl, target

    def generate_excel_report(self, results: Dict[str, Any], output_path: str = None) -> str:
        """Write the capability table and the AICc comparison to an Excel file."""
        try:
            rows = []
            for variable, result in results.items():
                row = {}
                for column, key in REPORT_COLUMNS:
                    value = variable if key == 'variable' else result.get(key)
                    row[column] = '' if value is None else value
                rows.append(row)
            df = pd.DataFrame(rows, columns=[c for c, _ in REPORT_COLUMNS])

            if output_path is None:
                timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                output_path = f"ProcessCapability_Report_{timestamp}.xlsx"

            with pd.ExcelWriter(output_path, engine='openpyxl') as writer:
                df.to_excel(writer, sheet_name='Process_Capability', index=False)

                aicc_rows = []
                for variable, result in results.items():
                    for dist_name, aicc_value in (result.get('all_distributions') or {}).items():
                        aicc_rows.append({
                            'Variable': variable,
                            'Distribution': dist_name,
                            'AICc': aicc_value,
                            'Is_Best': dist_name == result.get('best_distribution', ''),
                        })
                if aicc_rows:
                    pd.DataFrame(aicc_rows).to_excel(writer, sheet_name='AICc_Comparison', index=False)

                self._format_excel_sheets(writer, df)

            print(f"Excel report written: {output_path}")
            return output_path

        except Exception as e:
            print(f"Excel report failed: {e}")
            return ""

    def generate_excel_report_from_results(self, pc_results: Dict[str, Any],
                                           file_name: str = None, file_path: str = None) -> str:
        """Excel report from the preview dialog results."""
        try:
            converted = {}
            for variable, r in pc_results.items():
                row = {k: r.get(k) for k in CAPABILITY_FIELDS}
                row.update({
                    'sample_count': r.get('n_samples', 0),
                    'sample_mean': r.get('sample_mean'),
                    'sample_std': r.get('sample_std'),
                    'best_distribution': r.get('distribution', 'Unknown'),
                    'distribution_parameters': r.get('parameters', ''),
                    'best_aicc': r.get('aicc'),
                    'lsl': r.get('lsl'),
                    'usl': r.get('usl'),
                    'target': r.get('target'),
                    'all_distributions': r.get('all_aicc', {}),
                })
                converted[variable] = row

            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            if file_name:
                base_name = os.path.splitext(file_name)[0]
                output_path = f"PC_Report_{base_name}_{timestamp}.xlsx"
            else:
                output_path = f"ProcessCapability_Report_{timestamp}.xlsx"
            if file_path:
                output_path = os.path.join(os.path.dirname(file_path), output_path)

            return self.generate_excel_report(converted, output_path)

        except Exception as e:
            print(f"Excel report from preview results failed: {e}")
            return ""
    
    def _format_excel_sheets(self, writer, main_df):
        """格式化Excel工作表"""
        try:
            from openpyxl.styles import Font, Alignment, PatternFill
            from openpyxl.utils.dataframe import dataframe_to_rows
            
            # 取得工作表
            ws = writer.sheets['Process_Capability']
            
            # 設定標題格式
            header_font = Font(bold=True, color="FFFFFF")
            header_fill = PatternFill(start_color="366092", end_color="366092", fill_type="solid")
            
            for cell in ws[1]:
                cell.font = header_font
                cell.fill = header_fill
                cell.alignment = Alignment(horizontal="center")
            
            # 調整欄寬
            for column in ws.columns:
                max_length = 0
                column_letter = column[0].column_letter
                for cell in column:
                    try:
                        if len(str(cell.value)) > max_length:
                            max_length = len(str(cell.value))
                    except (TypeError, ValueError):
                        continue
                adjusted_width = min(max_length + 2, 20)
                ws.column_dimensions[column_letter].width = adjusted_width
            
        except Exception as e:
            print(f"⚠️ Excel格式化失敗: {str(e)}")
    
    def get_summary_statistics(self, results: Dict[str, Any]) -> Dict[str, Any]:
        """取得摘要統計"""
        if not results:
            return {}
        
        summary = {
            'total_variables': len(results),
            'variables_with_specs': 0,
            'average_ppk': 0,
            'min_ppk': float('inf'),
            'max_ppk': float('-inf'),
            'distribution_summary': {}
        }
        
        ppk_values = []
        
        for variable, result in results.items():
            # 統計有規格的變數
            if result.get('lsl') is not None or result.get('usl') is not None:
                summary['variables_with_specs'] += 1
            
            # 收集PPK值
            ppk = result.get('ppk')
            if ppk is not None and not np.isnan(ppk):
                ppk_values.append(ppk)
                summary['min_ppk'] = min(summary['min_ppk'], ppk)
                summary['max_ppk'] = max(summary['max_ppk'], ppk)
            
            # 統計分布類型
            dist = result.get('best_distribution', 'Unknown')
            if dist in summary['distribution_summary']:
                summary['distribution_summary'][dist] += 1
            else:
                summary['distribution_summary'][dist] = 1
        
        # 計算平均PPK
        if ppk_values:
            summary['average_ppk'] = float(np.mean(ppk_values))
        else:
            summary['min_ppk'] = 0
            summary['max_ppk'] = 0
        
        return summary
