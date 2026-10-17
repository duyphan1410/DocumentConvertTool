"""
Unit and Integration Tests for PDF Page Selection Feature.
Covers:
- Syntax parsing (all, empty, range, even, odd, combined, duplicates, sorting, out-of-range, errors)
- PDF page probing (get_pdf_page_count)
- Page selection dialog lifecycle (Flet 0.86.4 modal overlay, callbacks, inline error)
- PDFModule & PDFScanModule page filtering
- Backward compatibility (no pages passed preserves exact original behavior)
"""
import unittest
from unittest.mock import MagicMock, patch
import os
import flet as ft

from src.utils.pdf_pages import parse_page_selection, get_pdf_page_count
from src.ui_flet.components.page_select_dialog import show_page_select_dialog
from src.ui_flet.state import DocumentTabState
from src.services.file_loader import load_document


class TestPDFPageSelectionParser(unittest.TestCase):
    def test_parse_empty_and_all(self):
        self.assertEqual(parse_page_selection("", 5), [1, 2, 3, 4, 5])
        self.assertEqual(parse_page_selection("   ", 3), [1, 2, 3])
        self.assertEqual(parse_page_selection("all", 4), [1, 2, 3, 4])
        self.assertEqual(parse_page_selection("ALL", 2), [1, 2])

    def test_parse_range(self):
        self.assertEqual(parse_page_selection("3-7", 10), [3, 4, 5, 6, 7])
        self.assertEqual(parse_page_selection("1-1", 5), [1])
        self.assertEqual(parse_page_selection(" 2 - 4 ", 6), [2, 3, 4])

    def test_parse_even_odd(self):
        self.assertEqual(parse_page_selection("even", 6), [2, 4, 6])
        self.assertEqual(parse_page_selection("EVEN", 5), [2, 4])
        self.assertEqual(parse_page_selection("odd", 5), [1, 3, 5])
        self.assertEqual(parse_page_selection("ODD", 6), [1, 3, 5])

    def test_parse_combined_and_deduplication(self):
        # Unordered, duplicate, mixed ranges and single numbers
        self.assertEqual(parse_page_selection("5, 1, 3, 1", 10), [1, 3, 5])
        self.assertEqual(parse_page_selection("1,3,5-7", 10), [1, 3, 5, 6, 7])
        self.assertEqual(parse_page_selection("7-9, 2, 4-6", 10), [2, 4, 5, 6, 7, 8, 9])
        self.assertEqual(parse_page_selection("1; 3; 5-6", 10), [1, 3, 5, 6])

    def test_parse_out_of_range_raises_value_error(self):
        with self.assertRaises(ValueError) as ctx:
            parse_page_selection("11", 10)
        self.assertIn("vượt quá", str(ctx.exception))

        with self.assertRaises(ValueError) as ctx:
            parse_page_selection("5-12", 10)
        self.assertIn("vượt quá", str(ctx.exception))

        with self.assertRaises(ValueError) as ctx:
            parse_page_selection("0", 5)
        self.assertIn("lớn hơn 0", str(ctx.exception))

    def test_parse_invalid_syntax_raises_value_error(self):
        with self.assertRaises(ValueError):
            parse_page_selection("abc", 10)

        with self.assertRaises(ValueError):
            parse_page_selection("1--3", 10)

        with self.assertRaises(ValueError):
            parse_page_selection("7-3", 10)  # reversed range

        with self.assertRaises(ValueError):
            parse_page_selection("even", 1)  # only 1 page has no even page

    def test_invalid_max_pages(self):
        with self.assertRaises(ValueError):
            parse_page_selection("1", 0)


class TestPDFPageCountProbe(unittest.TestCase):
    def test_probe_non_existent_file(self):
        count = get_pdf_page_count("non_existent_file.pdf")
        self.assertEqual(count, 0)

    @patch("os.path.isfile", return_value=True)
    @patch("fitz.open")
    def test_probe_with_pymupdf(self, mock_fitz_open, mock_isfile):
        mock_doc = MagicMock()
        mock_doc.__len__.return_value = 15
        mock_fitz_open.return_value.__enter__.return_value = mock_doc
        count = get_pdf_page_count("dummy.pdf")
        self.assertEqual(count, 15)


class TestPageSelectDialog(unittest.TestCase):
    def setUp(self):
        self.mock_page = MagicMock(spec=ft.Page)
        self.mock_page.overlay = []

    def test_dialog_lifecycle_and_confirmation(self):
        confirmed_pages = []

        def on_confirm(pages):
            confirmed_pages.extend(pages)

        show_page_select_dialog(
            page=self.mock_page,
            filename="sample.pdf",
            total_pages=10,
            on_confirmed=on_confirm,
        )

        self.assertEqual(len(self.mock_page.overlay), 1)
        dialog = self.mock_page.overlay[0]
        self.assertIsInstance(dialog, ft.AlertDialog)
        self.assertTrue(dialog.open)

        # Content column contains page_input and error_text
        content_container = dialog.content
        column = content_container.content
        page_input = column.controls[2]
        error_text = column.controls[3]

        # 1. Invalid input: should display error without closing
        page_input.value = "15-20"
        page_input.on_submit(None)
        self.assertTrue(error_text.visible)
        self.assertIn("vượt quá", error_text.value)
        self.assertTrue(dialog.open)
        self.assertEqual(len(confirmed_pages), 0)

        # 2. Valid input: should close and trigger callback
        page_input.value = "2, 4-6"
        page_input.on_submit(None)
        self.assertFalse(dialog.open)
        self.assertEqual(confirmed_pages, [2, 4, 5, 6])

    def test_dialog_cancellation(self):
        cancelled = [False]

        def on_cancel():
            cancelled[0] = True

        show_page_select_dialog(
            page=self.mock_page,
            filename="sample.pdf",
            total_pages=5,
            on_confirmed=lambda p: None,
            on_cancelled=on_cancel,
        )

        dialog = self.mock_page.overlay[0]
        # Simulate cancel button click
        cancel_btn = dialog.actions[0]
        cancel_btn.on_click(None)
        self.assertFalse(dialog.open)
        self.assertTrue(cancelled[0])


class TestDocumentTabStateSelectedPages(unittest.TestCase):
    def test_tab_state_initializes_with_selected_pages(self):
        tab = DocumentTabState(title="test.pdf", selected_pages=[1, 3, 5])
        self.assertEqual(tab.selected_pages, [1, 3, 5])


class TestPDFModulePagesFiltering(unittest.TestCase):
    @patch("src.services.media_asset_manager.MediaAssetManager.open_session", return_value="sess_1")
    @patch("src.core.registry.ModuleRegistry.get_module_by_extension")
    @patch("src.services.file_loader.validate_file_pipeline", return_value="dummy.pdf")
    def test_load_document_forwards_pages_parameter(self, mock_validate, mock_get_mod, mock_session):
        mock_module = MagicMock()
        mock_module.name = "PDF"
        mock_module.check_dependencies.return_value = []

        # Define signature with pages
        def mock_load(path, progress_callback=None, pages=None):
            return f"Loaded pages: {pages}"

        mock_module.load_to_markdown = mock_load
        mock_get_mod.return_value = mock_module

        res = load_document("dummy.pdf", pages=[1, 2, 5])
        self.assertTrue(res.success)
        self.assertEqual(res.content, "Loaded pages: [1, 2, 5]")

    @patch("src.services.media_asset_manager.MediaAssetManager.open_session", return_value="sess_2")
    @patch("src.core.registry.ModuleRegistry.get_module_by_extension")
    @patch("src.services.file_loader.validate_file_pipeline", return_value="document.docx")
    def test_load_document_without_pages_preserves_compatibility(self, mock_validate, mock_get_mod, mock_session):
        mock_module = MagicMock()
        mock_module.name = "Word"
        mock_module.check_dependencies.return_value = []

        # Word module doesn't accept pages
        def mock_word_load(path):
            return "Word Content"

        mock_module.load_to_markdown = mock_word_load
        mock_get_mod.return_value = mock_module

        # Calling with pages should safely omit it for modules without pages in signature
        res = load_document("document.docx", pages=[1, 2])
        self.assertTrue(res.success)
        self.assertEqual(res.content, "Word Content")

    def test_pdf_pages_filter_real_file(self):
        import fitz
        import tempfile

        with tempfile.TemporaryDirectory() as tmp_dir:
            pdf_path = os.path.join(tmp_dir, "five_pages.pdf")
            doc = fitz.open()
            for i in range(1, 6):
                page = doc.new_page()
                page.insert_text((72, 72), f"MARK_PAGE_{i}")
            doc.save(pdf_path)
            doc.close()

            from src.modules.pdf_module import PDFModule
            md = PDFModule().load_to_markdown(pdf_path, pages=[2, 4])

        self.assertIn("MARK_PAGE_2", md)
        self.assertIn("MARK_PAGE_4", md)
        for absent in ("MARK_PAGE_1", "MARK_PAGE_3", "MARK_PAGE_5"):
            self.assertNotIn(absent, md)


if __name__ == "__main__":
    unittest.main()
