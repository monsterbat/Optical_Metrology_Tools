"""Open CSV files whatever text encoding they were saved in.

Excel on a Chinese Windows computer saves "CSV" as Big5 (Traditional) or GBK
(Simplified), on a Japanese one as Shift JIS, and on an English one it saves
signs such as "µ" and "²" as Windows-1252. pandas only reads UTF-8 unless it is
told otherwise.

A wrong guess can only garble names, never numbers: in all of these encodings a
digit, comma, quote or line break is always a byte of its own.
"""

from __future__ import annotations

import re
from typing import Optional

import pandas as pd

# Byte pairs of the everyday characters in each encoding, and of its punctuation. Many pairs are
# valid in more than one, but text read with the wrong one mostly lands on rare characters.
EVERYDAY = {
    "gbk": (re.compile(rb"[\xb0-\xd7][\xa1-\xfe]"), re.compile(rb"[\xa1-\xa3].")),
    "cp950": (re.compile(rb"[\xa4-\xc6][\x40-\xfe]"), re.compile(rb"[\xa1-\xa3].")),
    "cp932": (re.compile(rb"[\x82\x83\x88-\x97][\x40-\xfc]"), re.compile(rb"\x81.")),
}
UNIT_SIGNS = {c.encode("cp1252") for c in "°±²³µ·×"}


def guess_encoding(raw: bytes) -> Optional[str]:
    """Encoding of bytes that are not UTF-8, or None when nothing fits well."""
    if set(re.findall(rb"[\x80-\xff]+", raw)) <= UNIT_SIGNS:
        return "cp1252"
    best, best_share = None, 0.5
    for encoding, (everyday, punctuation) in EVERYDAY.items():
        try:
            text = raw.decode(encoding)
        except UnicodeDecodeError:
            continue
        chars = [c.encode(encoding) for c in set(text) if c > "\x7f"]
        chars = [c for c in chars if not punctuation.fullmatch(c)]
        share = sum(bool(everyday.fullmatch(c)) for c in chars) / len(chars) if chars else 0.0
        if share > best_share:
            best, best_share = encoding, share
    return best


def read_csv(path: str, **kwargs) -> pd.DataFrame:
    """pandas.read_csv, falling back to the encoding Excel used when the file is not UTF-8."""
    try:
        return pd.read_csv(path, **kwargs)
    except UnicodeDecodeError:
        with open(path, "rb") as fh:
            encoding = guess_encoding(fh.read())
        if encoding is None:
            raise
        return pd.read_csv(path, encoding=encoding, **kwargs)
