"""CSV files saved by Excel on Chinese, Japanese and English Windows open like UTF-8 ones."""

import numpy as np
import pandas as pd
import pytest

from src.io.presets import read_variable_list
from src.qt.workspace_model import WorkspaceModel
from src.utils.csv_files import guess_encoding, read_csv

TRADITIONAL = ["序號", "亮度", "均勻度", "判定"]
SIMPLIFIED = ["序列号", "亮度", "均匀性", "判定"]
JAPANESE = ["シリアル番号", "輝度", "均一性", "判定"]
SIGNS = ["ID", "Luminance (cd/m²)", "Thickness (µm)", "Temperature (°C)"]
CASES = [("utf-8", TRADITIONAL), ("utf-8-sig", TRADITIONAL), ("cp950", TRADITIONAL),
         ("gbk", SIMPLIFIED), ("utf-8", SIMPLIFIED), ("cp932", JAPANESE), ("cp1252", SIGNS)]


def table(columns):
    rng = np.random.default_rng(4)
    return pd.DataFrame({columns[0]: [f"DEMO{i:03d}" for i in range(40)],
                         columns[1]: np.round(rng.normal(100, 5, 40), 3),
                         columns[2]: np.round(rng.normal(90, 2, 40), 3),
                         columns[3]: ["PASS"] * 39 + ["FAIL"]})


@pytest.mark.parametrize("encoding,columns", CASES)
def test_main_window_opens_every_encoding(tmp_path, encoding, columns):
    path, expected = tmp_path / "data.csv", table(columns)
    expected.to_csv(path, index=False, encoding=encoding)
    ws = WorkspaceModel()
    ws.load(str(path))
    pd.testing.assert_frame_equal(ws.core.raw_data.reset_index(drop=True), expected)
    assert ws.variables == columns[1:3]


@pytest.mark.parametrize("encoding,name", [("cp950", "均勻度"), ("gbk", "均匀性"), ("cp932", "均一性")])
def test_spec_limits_and_variable_list(tmp_path, encoding, name):
    path = tmp_path / "limits.csv"
    pd.DataFrame({"Variable": [name], "LSL": [80], "USL": [120], "Target": [100]}).to_csv(
        path, index=False, encoding=encoding)
    ws = WorkspaceModel()
    ok, message = ws.core.load_spec_limits(str(path))
    assert ok, message
    assert list(ws.core.limits_data["Variable"]) == [name]
    assert read_variable_list(str(path)) == [name]


@pytest.mark.parametrize("encoding,word", [("cp950", "合格"), ("gbk", "检验员"), ("cp932", "検査員")])
def test_text_only_in_the_cells(tmp_path, encoding, word):
    path = tmp_path / "cells.csv"
    expected = pd.DataFrame({"x": [1.25, 2.5], "note": ["ok", word]})
    expected.to_csv(path, index=False, encoding=encoding)
    pd.testing.assert_frame_equal(read_csv(str(path)), expected)


def test_text_that_fits_no_encoding_is_refused_not_garbled(tmp_path):
    raw = "Größe,Prüfer\n1,2\n".encode("cp1252")
    assert guess_encoding(raw) is None
    path = tmp_path / "other.csv"
    path.write_bytes(raw)
    with pytest.raises(UnicodeDecodeError):
        read_csv(str(path))
