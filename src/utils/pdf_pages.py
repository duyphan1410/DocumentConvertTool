"""
PDF Page Selection and Parsing Utility.
Provides pure functional helpers to parse custom page query strings
and safely probe PDF page counts.
"""
from __future__ import annotations

import logging
import os
import re
from typing import List, Optional

logger = logging.getLogger(__name__)


def get_pdf_page_count(file_path: str) -> int:
    """
    Returns the total number of pages in a PDF file using PyMuPDF (fitz) or pdfplumber.
    Returns 0 if the file does not exist, is invalid, or fails to open.
    Does not log full path or document content.
    """
    if not file_path or not os.path.isfile(file_path):
        return 0

    try:
        import fitz
        with fitz.open(file_path) as doc:
            count = len(doc)
            logger.debug("Probed PDF page count: %d", count)
            return count
    except Exception as exc:
        logger.debug("PyMuPDF probe failed: %s, attempting pdfplumber fallback", type(exc).__name__)

    try:
        import pdfplumber
        with pdfplumber.open(file_path) as pdf:
            count = len(pdf.pages)
            logger.debug("Probed PDF page count via pdfplumber: %d", count)
            return count
    except Exception as exc:
        logger.debug("pdfplumber probe failed: %s", type(exc).__name__)

    return 0


def parse_page_selection(query: str, max_pages: int) -> List[int]:
    """
    Parses a page selection query string into a sorted, unique list of 1-based page indices.

    Supported syntax:
    - Empty or "all": All pages from 1 to max_pages
    - Range: "3-7" -> [3, 4, 5, 6, 7]
    - Even: "even" -> [2, 4, 6, ...]
    - Odd: "odd" -> [1, 3, 5, ...]
    - Combined list: "1,3,5-7" -> [1, 3, 5, 6, 7]

    Rules:
    - Pages are 1-indexed.
    - If any page index is <= 0 or > max_pages, raises ValueError.
    - If syntax is invalid, raises ValueError.
    - Duplicates and unordered pages are sorted and deduplicated.
    - Does not log absolute paths or document content.
    """
    if max_pages <= 0:
        raise ValueError("Số trang của tài liệu không hợp lệ.")

    cleaned = (query or "").strip().lower()
    logger.debug("Parsing page selection query: '%s' (max_pages=%d)", cleaned, max_pages)

    if not cleaned or cleaned == "all":
        res = list(range(1, max_pages + 1))
        logger.debug("Selected all %d pages", len(res))
        return res

    if cleaned == "even":
        res = [p for p in range(1, max_pages + 1) if p % 2 == 0]
        if not res:
            raise ValueError(f"Tài liệu chỉ có {max_pages} trang, không có trang chẵn.")
        logger.debug("Selected %d even pages", len(res))
        return res

    if cleaned == "odd":
        res = [p for p in range(1, max_pages + 1) if p % 2 != 0]
        logger.debug("Selected %d odd pages", len(res))
        return res

    # Allow commas and spaces as separators
    chunks = [c.strip() for c in re.split(r"[,;]+", cleaned) if c.strip()]
    if not chunks:
        res = list(range(1, max_pages + 1))
        return res

    selected_pages: set[int] = set()

    for chunk in chunks:
        # Check single number
        if chunk.isdigit():
            val = int(chunk)
            if val <= 0:
                raise ValueError(f"Số trang phải lớn hơn 0 (nhập: {val}).")
            if val > max_pages:
                raise ValueError(f"Trang {val} vượt quá tổng số {max_pages} trang của tệp.")
            selected_pages.add(val)
            continue

        # Check range pattern: "start-end"
        m = re.fullmatch(r"^(\d+)\s*-\s*(\d+)$", chunk)
        if m:
            start, end = int(m.group(1)), int(m.group(2))
            if start <= 0 or end <= 0:
                raise ValueError("Số trang trong khoảng phải lớn hơn 0.")
            if start > end:
                raise ValueError(f"Khoảng trang không hợp lệ: {start}-{end}.")
            if end > max_pages:
                raise ValueError(f"Trang kết thúc {end} vượt quá tổng số {max_pages} trang của tệp.")
            for p in range(start, end + 1):
                selected_pages.add(p)
            continue

        # Unrecognized syntax
        raise ValueError(f"Cú pháp trang không hợp lệ: '{chunk}'. Hỗ trợ ví dụ: 1-5, even, odd, 1,3,5-7.")

    sorted_res = sorted(selected_pages)
    if not sorted_res:
        raise ValueError("Không có trang nào được chọn.")

    logger.debug("Successfully parsed %d pages: min=%d, max=%d", len(sorted_res), sorted_res[0], sorted_res[-1])
    return sorted_res


def format_page_ranges(pages: Optional[List[int]]) -> str:
    """
    Formats a list of 1-based page numbers into compact range notation, e.g. [1, 2, 3, 5] -> '1-3,5'.
    """
    if not pages:
        return ""
    sorted_pages = sorted(set(pages))
    ranges: List[str] = []
    start = prev = sorted_pages[0]
    for p in sorted_pages[1:]:
        if p == prev + 1:
            prev = p
        else:
            ranges.append(f"{start}-{prev}" if start != prev else f"{start}")
            start = prev = p
    ranges.append(f"{start}-{prev}" if start != prev else f"{start}")
    return ",".join(ranges)
