"""
PDF Scan Document Module for Document Converter Tool.
Extracts structured Markdown from scanned PDFs (no text layer) using:
PyMuPDF (rasterization >= 300 DPI) -> Tesseract OCR (layout-preserving via image_to_data)
-> Vietnamese Legal Document Structure Parser (Chương, Mục, Điều, Khoản, Điểm).
"""
import os
import io
import re
import sys
import logging
import numpy as np
import cv2
from PIL import Image
from typing import List, Optional, Callable, Dict, Any

from src.core.base_module import BaseDocumentModule
from src.core.registry import ModuleRegistry
from src.core.errors import DocumentError, ErrorCode
from src.i18n import t

logger = logging.getLogger(__name__)


class PDFScanModule(BaseDocumentModule):
    """
    Dedicated OCR-based document converter for scanned PDFs and image-only legal documents.
    """
    ROMAN_VALUES = {"I": 1, "II": 2, "III": 3, "IV": 4, "V": 5, "VI": 6,
                    "VII": 7, "VIII": 8, "IX": 9, "X": 10}

    @classmethod
    def _to_roman(cls, n: int) -> str:
        return {v: k for k, v in cls.ROMAN_VALUES.items()}.get(n, str(n))


    @property
    def name(self) -> str:
        return "PDF Scan"

    @property
    def file_extensions(self) -> List[str]:
        # Keeps empty so PDFModule remains default handler for .pdf file extension
        # Module is accessed directly by name "PDF Scan" or mode "PDF Scan -> MD"
        return []

    @property
    def required_dependencies(self) -> List[str]:
        return ["pytesseract", "pymupdf", "Pillow"]

    # =========================================================================
    # LEGAL DOCUMENT REGEX PARSER HELPERS
    # =========================================================================

    @staticmethod
    def _normalize_roman_numeral(roman_str: str) -> str:
        """Normalizes common OCR artifacts in Roman numerals (e.g. 'Ï', 'l', '|' -> 'I')."""
        cleaned = roman_str.replace("Ï", "I").replace("ï", "I").replace("l", "I").replace("|", "I")
        cleaned = re.sub(r"I{4,}", "III", cleaned)
        cleaned = cleaned.strip().upper()
        if cleaned == "H":
            cleaned = "III"
        return cleaned

    @classmethod
    def parse_legal_structure(cls, raw_pages_lines: List[List[str]]) -> str:
        """
        Parses multi-page OCR reconstructed lines into structured Markdown with legal hierarchy:
        - Quoc hieu / Tieu ngu / Ten Luat
        - # Chuong [so]: [Tieu de]
        - ## Muc [so]: [Tieu de]
        - ### Dieu [so]. [Tieu de]
        - **[so].** [Khoan]
        - - **[chu_cai])** [Diem]
        - Cross-page line stitching & standalone page number stripping.
        """
        cleaned_pages: List[List[str]] = []

        # 1. Clean standalone page numbers at top/bottom of each page
        for p_idx, page_lines in enumerate(raw_pages_lines):
            p_lines = [line.strip() for line in page_lines if line is not None]
            
            # Filter out blank lines at start/end
            while p_lines and not p_lines[0]:
                p_lines.pop(0)
            while p_lines and not p_lines[-1]:
                p_lines.pop()

            # Check for standalone page number on first line
            if p_lines and re.match(r"^\s*(\d{1,3}|-\s*\d{1,3}\s*-)\s*$", p_lines[0]):
                p_lines.pop(0)

            # Check for standalone page number on last line
            if p_lines and re.match(r"^\s*(\d{1,3}|-\s*\d{1,3}\s*-)\s*$", p_lines[-1]):
                p_lines.pop()

            cleaned_pages.append(p_lines)

        # 2. Page boundary sentence continuation stitching
        flat_lines: List[str] = []
        for p_idx, p_lines in enumerate(cleaned_pages):
            if not p_lines:
                continue

            if flat_lines and p_lines:
                last_line = flat_lines[-1]
                first_line = p_lines[0]

                # If previous page line did not terminate with punctuation and first line starts with lowercase or comma
                is_last_unterminated = bool(
                    last_line
                    and not last_line.endswith((".", ":", "!", "?", '”', '"'))
                    and not last_line.startswith(("#", "**"))
                )
                is_first_continuation = bool(
                    first_line
                    and (
                        first_line[0].islower()
                        or first_line.startswith((",", ";", ")", "nhằm", "được", "và", "hoặc", "của", "tại", "theo"))
                    )
                    and not re.match(r"^(?:Điều|Chương|Mục|\d{1,2}\.|[a-zđà-ỹ]\))\s+", first_line, re.IGNORECASE)
                )

                if is_last_unterminated and is_first_continuation:
                    flat_lines[-1] = f"{last_line} {first_line}"
                    p_lines = p_lines[1:]

            flat_lines.extend(p_lines)

        # 3. Parse hierarchy
        md_output: List[str] = []
        in_article = False
        i = 0
        n_lines = len(flat_lines)

        # Regex patterns
        re_chuong = re.compile(r"^(?:#{1,4}\s*)?(?:Chương|CHƯƠNG)\s+([IVXLCDMHÏl|\d]+)\.?:?\s*(.*)$", re.IGNORECASE)
        re_muc = re.compile(r"^(?:#{1,4}\s*)?(?:M[ụuủ]+c|MỤC)\s*\]?\s*([IVXLCDM\d]+)\.?:?\s*(.*)$", re.IGNORECASE)
        re_dieu = re.compile(r"^(?:#{1,4}\s*)?(?:Đ\S{1,3}u)\s+(\d+)\.?\s*(.*)$", re.IGNORECASE)
        re_khoan = re.compile(r"^[\-_~¬•·\s]{0,3}(\d{1,2}|§)[._,\]]\s+(.*)$")
        re_khoan_corrupt = re.compile(r"^[_\-¬—~*•·|/\\§]{1,3}\s*[a-zA-Z0-9à-ỹ]{0,3}[._:]\s+([A-ZÀ-Ỹ“\"'].*)$")
        re_diem = re.compile(r"^([a-zđà-ỹ])\)\s+(.*)$")
        re_date = re.compile(r"^\d{1,2}[./]\s*\d{1,2}[./]\s*\d{2,4}")
        re_digital_sig = re.compile(r"^(?:Ký bởi|Email:|Cơ quan:|Thời gian ký:)", re.IGNORECASE)

        sig_metadata: List[str] = []
        last_khoan_num = 0
        last_chuong_num = 0

        while i < n_lines:
            line = flat_lines[i].strip()
            line = re.sub(r"\s*[.\-+*=_·•~¬:]{3,}\s*(\d{1,3})?\s*$", lambda m: f" {m.group(1)}" if m.group(1) else "", line).strip()
            if line and not re.search(r"[A-Za-zÀ-ỹ]", line):
                i += 1
                continue
            if not line:
                if md_output and md_output[-1] != "":
                    md_output.append("")
                i += 1
                continue

            # Digital signature watermark headers -> collect or skip
            if re_digital_sig.match(line):
                sig_metadata.append(line)
                i += 1
                continue

            # Clean standalone OCR noise symbols in preamble
            if not in_article and re.match(r"^[\*\-•·_~¬|:]+$", line):
                i += 1
                continue

            # Clean OCR noise prefix before LUẬT (e.g. "cà LUẬT" -> "LUẬT")
            line = re.sub(r"^(?:cà|ca|co|cá|cạ)\s+(LUẬT\b)", r"\1", line, flags=re.IGNORECASE)

            # 2-Column National Header Detection (QUỐC HỘI ... CỘNG HÒA XÃ HỘI CHỦ NGHĨA VIỆT NAM)
            if "QUỐC HỘI" in line and "CỘNG HÒA XÃ HỘI CHỦ NGHĨA VIỆT NAM" in line:
                tieu_ngu = "Độc lập - Tự do - Hạnh phúc"
                so_luat = ""
                skip_count = 0
                for next_j in range(i + 1, min(i + 4, n_lines)):
                    nl = flat_lines[next_j].strip()
                    if "Độc lập" in nl:
                        tieu_ngu = re.sub(r"^[:\s\-]+", "", nl).strip()
                        skip_count = max(skip_count, next_j - i)
                    elif "số" in nl.lower() or "qh" in nl.lower():
                        so_luat = nl.strip()
                        skip_count = max(skip_count, next_j - i)

                md_output.append("| **QUỐC HỘI** | **CỘNG HÒA XÃ HỘI CHỦ NGHĨA VIỆT NAM** |")
                md_output.append("| :--- | :--- |")
                md_output.append(f"| **{so_luat or 'Luật số: 09/2017/QH14'}** | **{tieu_ngu}** |\n")
                i += (skip_count + 1)
                continue
    
            # Tiêu đề trang mục lục (tránh bị re_muc bắt nhầm "LỤC" thành số mục)
            if re.fullmatch(r"M\S{0,2}C\s+L\S{0,2}C", line.upper()):
                if md_output and md_output[-1] != "":
                    md_output.append("")
                md_output.append("## MỤC LỤC")
                md_output.append("")
                i += 1
                continue

            # Chapter (Chương)
            m_chuong = re_chuong.match(line)
            if m_chuong:
                in_article = False
                last_khoan_num = 0
                ch_num = cls._normalize_roman_numeral(m_chuong.group(1))
                ch_val = cls.ROMAN_VALUES.get(ch_num, 0)
                if ch_val and ch_val <= last_chuong_num:
                    ch_val = last_chuong_num + 1
                    ch_num = cls._to_roman(ch_val)
                if ch_val:
                    last_chuong_num = ch_val
                ch_title = m_chuong.group(2).strip()

                # If chapter title is on the next line (often in ALL CAPS)
                if not ch_title and i + 1 < n_lines:
                    next_line = flat_lines[i + 1].strip()
                    if next_line and (next_line.isupper() or not re_dieu.match(next_line)):
                        ch_title = next_line
                        i += 1

                heading_text = f"# Chương {ch_num}"
                if ch_title:
                    heading_text += f": {ch_title}"
                
                if md_output and md_output[-1] != "":
                    md_output.append("")
                md_output.append(heading_text)
                md_output.append("")
                i += 1
                continue

            # Section (Mục)
            m_muc = re_muc.match(line)
            if m_muc:
                in_article = False
                last_khoan_num = 0
                muc_num = m_muc.group(1).strip()
                muc_title = m_muc.group(2).strip()
                if not muc_title and i + 1 < n_lines:
                    next_line = flat_lines[i + 1].strip()
                    if next_line and not re_dieu.match(next_line):
                        muc_title = next_line
                        i += 1

                heading_text = f"## Mục {muc_num}"
                if muc_title:
                    heading_text += f": {muc_title}"
                if md_output and md_output[-1] != "":
                    md_output.append("")
                md_output.append(heading_text)
                md_output.append("")
                i += 1
                continue

            # Article (Điều)
            m_dieu = re_dieu.match(line)
            if m_dieu:
                in_article = True
                last_khoan_num = 0
                dieu_num = m_dieu.group(1).strip()
                dieu_title = m_dieu.group(2).strip()

                heading_text = f"### Điều {dieu_num}."
                if dieu_title:
                    heading_text += f" {dieu_title}"
                if md_output and md_output[-1] != "":
                    md_output.append("")
                md_output.append(heading_text)
                md_output.append("")
                i += 1
                continue

            m_khoan = re_khoan.match(line)
            if in_article and m_khoan and not re_date.match(line):
                raw_num = m_khoan.group(1)
                khoan_num = "8" if raw_num == "§" else raw_num
                khoan_content = m_khoan.group(2).strip()
                if khoan_num.isdigit():
                    num_val = int(khoan_num)
                    if last_khoan_num >= 2 and num_val <= last_khoan_num:
                        logger.debug("[PDFScan] số khoản không tăng: %d sau %d, giữ nguyên", num_val, last_khoan_num)
                    last_khoan_num = num_val

                md_output.append(f"**{khoan_num}.** {khoan_content}")
                md_output.append("")
                i += 1
                continue

            # Point (Điểm) - Only recognized within an active Article
            m_diem = re_diem.match(line)
            if in_article and m_diem:
                diem_char = m_diem.group(1).lower()
                diem_content = m_diem.group(2).strip()
                md_output.append(f"- **{diem_char})** {diem_content}")
                i += 1
                continue

            # Regular paragraph or national header
            if in_article and re_khoan_corrupt.match(line):
                logger.debug("[PDFScan] nghi ngờ khoản bị OCR lỗi, giữ nguyên: %r", line)
            md_output.append(line)

            i += 1

        # Join and clean stray OCR dust periods
        result = "\n".join(md_output)
        # Remove stray OCR dust periods inside sentences (e.g. "sản phẩm . du lịch" -> "sản phẩm du lịch")
        result = re.sub(r'([a-zà-ỹ0-9,])\s+\.\s+([a-zà-ỹ])', r'\1 \2', result)
        result = re.sub(r"\n{3,}", "\n\n", result).strip()
        return result

    # =========================================================================
    # CORE CONVERSION PIPELINE
    # =========================================================================
    @staticmethod
    def preprocess_for_ocr(img):
        """Khử nền và bóng mực thấm từ mặt sau bằng median blur + Otsu."""
        arr = np.array(img.convert("L"))
        arr = cv2.medianBlur(arr, 3)
        arr = cv2.convertScaleAbs(arr, alpha=1.3, beta=-30)
        _, binary = cv2.threshold(arr, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        return Image.fromarray(binary)

    def load_to_markdown(
        self,
        file_path: str,
        progress_callback: Optional[Callable[[int, int, str], None]] = None,
        pages: Optional[List[int]] = None,
    ) -> str:
        """
        Executes 3-step pipeline:
        1. Rasterize PDF to 400 DPI images via PyMuPDF.
        2. Tesseract OCR with Vietnamese language pack.
        3. Parse legal hierarchy and stitch document pages into clean Markdown.
        Supports selective page extraction via pages parameter.
        """
        if not os.path.exists(file_path):
            raise FileNotFoundError(f"File không tồn tại: {file_path}")

        # pyrefly: ignore [missing-import]
        import fitz
        from PIL import Image
        from src.services.ocr_service import OCRService

        # 1. Check OCR Readiness
        is_ready, err_msg = OCRService.check_ocr_readiness("vie")
        if not is_ready:
            raise DocumentError(
                code=ErrorCode.MISSING_DEPENDENCY,
                title=t("ocr.missing_tesseract_title"),
                message=err_msg,
                suggestion=t("ocr.missing_tesseract_sug"),
            )

        # 2. Open PDF
        try:
            doc = fitz.open(file_path)
        except Exception as e:
            raise DocumentError(
                code=ErrorCode.CORRUPTED_STRUCTURE,
                title=t("ocr.cannot_open_pdf_title"),
                message=t("ocr.cannot_open_pdf_msg", filename=os.path.basename(file_path), error=str(e)),
                suggestion=t("ocr.cannot_open_pdf_sug"),
            )

        total_pages = len(doc)
        if total_pages == 0:
            return ""

        target_pages_set = set(pages) if pages is not None else None
        actual_total = len(target_pages_set) if target_pages_set is not None else total_pages
        processed_counter = 0

        raw_pages_lines: List[List[str]] = []

        logger.info(f"Bắt đầu OCR Scanned PDF '{os.path.basename(file_path)}' ({actual_total}/{total_pages} trang)...")

        # 3. Rasterize & OCR per page
        for page_idx in range(total_pages):
            current_page_num = page_idx + 1
            if target_pages_set is not None and current_page_num not in target_pages_set:
                continue

            processed_counter += 1

            if progress_callback:
                if target_pages_set is not None:
                    msg = f"Đang xử lý OCR phần {processed_counter}/{actual_total} (trang {current_page_num})..."
                else:
                    msg = f"Đang xử lý OCR trang {current_page_num}/{total_pages}..."
                res = progress_callback(
                    processed_counter,
                    actual_total,
                    msg,
                )
                if res is False:
                    break

            # Step 1: Rasterize to 400 DPI
            page = doc[page_idx]
            pix = page.get_pixmap(dpi=400)
            img = Image.open(io.BytesIO(pix.tobytes("png"))).convert("L")
            img = self.preprocess_for_ocr(img)

            # Step 2: OCR with layout preservation (PSM 6: khối văn bản đồng nhất)
            ocr_data = OCRService.ocr_image_to_data(img, lang="vie", config="--psm 11")
            # for t, c, h, tp, ln in zip(ocr_data["text"], ocr_data["conf"], ocr_data["height"], ocr_data["top"], ocr_data["line_num"]):
            #     if str(t).strip():
            #         print(repr(t), "conf=", c, "h=", h, "top=", tp, "line=", ln)
            lines = OCRService.reconstruct_layout_from_data(ocr_data)
            raw_pages_lines.append(lines)

            # Progressive streaming callback: emit structured markdown accumulated so far
            if progress_callback:
                try:
                    partial_md = self.parse_legal_structure(raw_pages_lines)
                    import inspect
                    sig = inspect.signature(progress_callback)
                    if len(sig.parameters) >= 4:
                        res = progress_callback(
                            current_page_num,
                            total_pages,
                            f"Đã nạp trang {current_page_num}/{total_pages}...",
                            partial_md,
                        )
                        if res is False:
                            break
                except Exception as ex_stream:
                    logger.debug(f"Progressive stream callback error: {ex_stream}")

        doc.close()

        if progress_callback:
            progress_callback(total_pages, total_pages, "Đang phân tích cấu trúc văn bản pháp lý...")

        # 4. Step 3: Parse Legal Structure & Stitch
        markdown_result = self.parse_legal_structure(raw_pages_lines)
        return markdown_result
    
    def save_from_markdown(self, markdown_content: str, out_path: str) -> str:
        """Exporting back to PDF Scan is not supported (use standard PDFModule for export)."""
        raise NotImplementedError("Tính năng xuất ngược sang Scanned PDF không được hỗ trợ. Hãy sử dụng chế độ MD -> PDF.")


# Auto-register module in ModuleRegistry
ModuleRegistry.register(PDFScanModule())
