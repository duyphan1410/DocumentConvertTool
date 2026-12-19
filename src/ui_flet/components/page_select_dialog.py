"""
Modal Dialog for PDF Page Selection in DocConvert Studio.
Follows the repository's Flet 0.86.4 Desktop modal standard (overlay-based, no page.open()/close()).
"""
from __future__ import annotations

import logging
from typing import Callable, List, Optional
import flet as ft

from src.i18n import t
from src.utils.pdf_pages import parse_page_selection

logger = logging.getLogger(__name__)


def show_page_select_dialog(
    page: ft.Page,
    filename: str,
    total_pages: int,
    on_confirmed: Callable[[List[int]], None],
    on_cancelled: Optional[Callable[[], None]] = None,
):
    """
    Displays a modal dialog prompting the user to select pages for a PDF file.

    - Default value: "all" (All pages)
    - Validates syntax inline and shows brief error message without closing dialog.
    - Dismissible via 'Hủy' button or dialog backdrop.
    - Once confirmed with valid syntax, calls on_confirmed(selected_pages).
    """
    logger.debug("Opening page select dialog for PDF with %d total pages", total_pages)

    # Clean up previous unmounted/closed dialogs from overlay list (Flet 0.86.4 standard)
    page.overlay[:] = [c for c in page.overlay if not isinstance(c, ft.AlertDialog)]

    error_text = ft.Text(
        value="",
        size=11,
        color=ft.Colors.RED_400,
        visible=False,
    )

    page_input = ft.TextField(
        value="all",
        text_size=13,
        autofocus=True,
        dense=True,
        border_radius=8,
        content_padding=ft.Padding(left=10, top=8, right=10, bottom=8),
        hint_text="all, 1-5, even, odd, 1,3,5-7",
    )

    def close_dialog(e=None, confirmed: bool = False, selected_pages: Optional[List[int]] = None):
        dlg.open = False
        try:
            page.update()
        except Exception:
            pass

        if confirmed and selected_pages is not None:
            on_confirmed(selected_pages)
        elif not confirmed and on_cancelled:
            on_cancelled()

    def validate_and_submit(e=None):
        query = page_input.value or ""
        try:
            pages = parse_page_selection(query, total_pages)
            logger.debug("Page selection confirmed: %d pages selected", len(pages))
            close_dialog(confirmed=True, selected_pages=pages)
        except ValueError as val_err:
            error_text.value = str(val_err)
            error_text.visible = True
            try:
                page.update()
            except Exception:
                pass

    page_input.on_submit = validate_and_submit

    dlg = ft.AlertDialog(
        modal=False,
        on_dismiss=lambda e: close_dialog(confirmed=False),
        title=ft.Row(
            [
                ft.Icon(ft.Icons.PICTURE_AS_PDF_ROUNDED, size=20, color=ft.Colors.RED_400),
                ft.Text(t("dialog.pdf_pages_title"), size=15, weight=ft.FontWeight.W_600),
            ],
            spacing=8,
        ),
        content=ft.Container(
            content=ft.Column(
                [
                    ft.Text(
                        t("dialog.pdf_pages_file_info", filename=filename, total_pages=total_pages),
                        size=12,
                        weight=ft.FontWeight.W_500,
                        color=ft.Colors.PRIMARY,
                    ),
                    ft.Text(
                        t("dialog.pdf_pages_instructions"),
                        size=11,
                        color=ft.Colors.ON_SURFACE_VARIANT,
                    ),
                    page_input,
                    error_text,
                ],
                spacing=8,
                tight=True,
            ),
            width=380,
        ),
        actions=[
            ft.TextButton(
                t("dialog.btn_cancel"),
                on_click=lambda e: close_dialog(confirmed=False),
            ),
            ft.Button(
                t("dialog.btn_confirm"),
                icon=ft.Icons.CHECK_ROUNDED,
                on_click=validate_and_submit,
            ),
        ],
        actions_alignment=ft.MainAxisAlignment.END,
    )

    page.overlay.append(dlg)
    dlg.open = True
    page.update()
