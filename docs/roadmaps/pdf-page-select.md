# Roadmap: Chọn trang khi mở file PDF

**Trạng thái:** Plan, đang hoàn thiện checklist
**Phạm vi:** Luồng mở file PDF từ File Explorer. Menu chuột phải "Convert với chọn trang" làm sau.

## 1. Mục tiêu

Khi người dùng bấm file PDF trong File Explorer, hiện hộp thoại chọn trang trước khi render sang Editor Buffer và Live Document Preview.

Cú pháp hỗ trợ: `all` (hoặc để trống), `3-7`, `even`, `odd`, `1,3,5-7`.

## 2. Điểm vào đã xác định

| Vai trò | File | Hàm / Khối mã | Dòng mã cụ thể |
|---|---|---|---|
| Click file | `src/ui_flet/views/explorer_view.py` | `FileTreeItem._handle_click` | L258-261 |
| Xử lý click ở app | `src/ui_flet/app.py` | `_on_explorer_file_clicked` | L815-824 |
| Chữ ký hàm mở file | `src/ui_flet/controllers/file_controller.py` | `async def open_file_by_path` | L67 |
| Dedup guard cần sửa | `src/ui_flet/controllers/file_controller.py` | `existing_tab = find_tab_by_path` | L89-110 |
| Lời gọi load cần sửa | `src/ui_flet/controllers/file_controller.py` | `asyncio.to_thread(load_document, ...)` | L257-263 |
| Gán dữ liệu tab sau load | `src/ui_flet/controllers/file_controller.py` | `target_tab.full_content = content` | L334-346 |
| Render Editor & Preview | `src/ui_flet/controllers/file_controller.py` | `editor_view.set_text`, `preview.set_processed_content` | L363-378 |
| Lưu session manifest | `src/ui_flet/controllers/file_controller.py` | `def save_tab_session` (tab dict serialization) | L817, L823-836 |
| Khôi phục session | `src/ui_flet/controllers/file_controller.py` | `def _sync_load_all_draft_data` (manifest read) | L1007, L1013-1068 |
| Lưu draft text & meta | `src/ui_flet/controllers/file_controller.py` | `def perform_autosave` (ghi .md và _meta.json) | L1110, L1141-1158 |
| Hàm load tài liệu | `src/services/file_loader.py` | `def load_document` | L36 |
| Load PDF chuẩn | `src/modules/pdf_module.py` | `PDFModule.load_to_markdown` | L927 |
| Load PDF scan (OCR) | `src/modules/pdf_scan_module.py` | `PDFScanModule.load_to_markdown` | L301 |
| Menu chuột phải (làm sau) | `src/ui_flet/components/context_menu.py` | `ExplorerContextMenu.show_file_menu` | L183-287 |

## 3. Khuyến nghị

**Truyền `pages: Optional[list[int]]` xuống `load_to_markdown`** của cả `PDFModule` và `PDFScanModule`, chỉ xử lý các trang được chọn.

Lý do: không tốn tài nguyên bóc text, OCR, bảng và ảnh trên trang bị bỏ qua. Với PDF lớn hoặc PDF scan qua Tesseract 300 DPI, đây là cách tiết kiệm tài nguyên và thời gian nhất.

Phương án thay thế (load đủ rồi cắt Markdown) không được chọn vì tốn thời gian và cắt Markdown theo trang không chính xác.

## 4. Kế hoạch triển khai

| Thứ tự | File | Sửa gì |
|---|---|---|
| 1 | `src/utils/pdf_pages.py` (mới) | `parse_page_selection(query, max_pages) -> list[int]`, `get_pdf_page_count(path) -> int` |
| 2 | `src/ui_flet/components/page_select_dialog.py` (mới) | Hộp thoại chọn trang Flet 0.86.4, mặc định "all", báo lỗi inline, callback xác nhận/hủy |
| 3 | `src/ui_flet/state.py` | Thêm trường `selected_pages: Optional[list[int]] = None` vào `DocumentTabState` |
| 4 | `src/modules/pdf_module.py` & `src/modules/pdf_scan_module.py` | Thêm `pages: Optional[list[int]] = None` vào `load_to_markdown` của cả hai module, chỉ xử lý trang trong danh sách. Không truyền thì hành vi cũ |
| 5 | `src/services/file_loader.py` | Thêm `pages: Optional[list[int]] = None` vào `load_document` và chuyển tiếp xuống module tương ứng |
| 6 | `src/ui_flet/controllers/file_controller.py` | Thêm `pages` vào `open_file_by_path`; đặt `force_reload = True` nếu `pages != existing_tab.selected_pages`; truyền `pages` vào `asyncio.to_thread(load_document, ...)`; lưu `selected_pages` vào `target_tab`; bổ sung key `"selected_pages"` vào cả `perform_autosave` (`_meta.json`) và `save_tab_session` (`tab_session.json`); khôi phục an toàn bằng `item.get("selected_pages")` trong `_sync_load_all_draft_data`; cập nhật nhãn `on_load_progress` |
| 7 | `src/ui_flet/app.py` | Trong `_on_explorer_file_clicked`: nếu là PDF và có > 1 trang thì hiện dialog. Nếu 1 trang thì mở luôn. Khi xác nhận mới gọi `open_file_by_path(pages=...)` |

**Ràng buộc thứ tự thực thi:**
- Bước 1 (`get_pdf_page_count`) bắt buộc phải có trước Bước 7 để `app.py` kiểm tra số trang file PDF trước khi quyết định mở dialog.
- Bước 6 (`file_controller.py`) bắt buộc phải hoàn thành trước Bước 7 để chữ ký `open_file_by_path(pages=...)` sẵn sàng nhận tham số.

## 5. Quy tắc

- Chỉ áp dụng cho PDF. DOCX, XLSX, CSV, HTML, MD giữ nguyên hành vi cũ.
- **Hỏi trang khi mở lại**: Người dùng bấm mở file PDF trong File Explorer thì LUÔN hiện dialog chọn trang (nếu file > 1 trang), kể cả khi file đó đã mở sẵn trong một tab trước đó.
- PDF 1 trang: bỏ qua dialog, mở luôn.
- Trang vượt số trang hoặc cú pháp sai: báo lỗi ngắn gọn trong dialog, không mở file.
- Trang trùng hoặc không theo thứ tự: sắp xếp tăng dần và loại trùng.
- Cùng một hàm parse cho luồng mở file và menu chuột phải sau này.
- Không log đường dẫn tuyệt đối hoặc nội dung tài liệu.
- **Dedup guard**: Khi mở lại file đã có tab, nếu danh sách trang khác với trang đã mở trước đó thì bắt buộc nạp lại (`force_reload=True`).
- **Autosave & Session**: `perform_autosave` ghi `full_content` vào `drafts/{tab_id}.md`. Hiện tại cả `perform_autosave` lẫn `save_tab_session` **chưa lưu `selected_pages`**. Cần bổ sung key `"selected_pages"` vào meta JSON của `perform_autosave` và manifest dict của `save_tab_session`. Khi khôi phục trong `_sync_load_all_draft_data`, dùng `item.get("selected_pages")` với giá trị mặc định `None` để tương thích ngược hoàn toàn với session cũ.
- **Tiến trình hiển thị**: Khi nạp theo danh sách trang, cập nhật nhãn tiến trình `on_load_progress` dạng "phần X/Y" để không gây nhầm lẫn với tổng số trang thực tế của file gốc.

## 6. Test cần viết

### 6.1. Test riêng cho `src/utils/pdf_pages.py`
- Parse cú pháp hợp lệ: `all`, rỗng, khoảng `3-7`, chẵn `even`, lẻ `odd`, kết hợp `1,3,5-7`.
- Cú pháp sai: ký tự lạ (`abc`, `1--3`, `5-2`), báo lỗi rõ ràng.
- Ngoài phạm vi: trang vượt quá `max_pages` (ví dụ file 10 trang nhưng nhập `12`).
- Sắp xếp & loại trùng: nhập `5,1,3,1` trả về `[1, 3, 5]`.
- Hàm `get_pdf_page_count`: trả về đúng số trang của file PDF mẫu, xử lý an toàn khi file lỗi/không tồn tại.

### 6.2. Test riêng cho `src/ui_flet/components/page_select_dialog.py`
- Khởi tạo control và hiển thị modal theo chuẩn thực tế của codebase (`file_modals.py`):
  - Mở: dọn dialog cũ qua `page.overlay`, gắn `page.overlay.append(dlg)`, đặt `dlg.open = True` và gọi `page.update()` (tuyệt đối không dùng `page.open()` vì Flet 0.86.4 Desktop sẽ ném `AttributeError`).
  - Đóng: đặt `dlg.open = False` và gọi `page.update()` (không dùng `page.close()`, không xóa khỏi overlay khi đang animate đóng).
- Nhập cú pháp sai: hiển thị thông báo lỗi inline trực tiếp trong dialog, không đóng dialog.
- Bấm Xác nhận: gọi đúng `on_confirm(pages)` với mảng trang đã parse và đóng dialog.
- Bấm Hủy: gọi `on_cancel()`, đóng dialog an toàn.

### 6.3. Test tích hợp luồng nạp & tương thích ngược
- PDF 1 trang: bỏ qua dialog, tự động nạp.
- PDF nhiều trang với trang đã chọn: chỉ các trang được chỉ định xuất hiện trong Markdown đầu ra.
- Mở lại cùng file PDF với trang khác: kích hoạt `force_reload=True`, nạp đúng nội dung mới.
- Không truyền `pages`: nạp toàn bộ file, hành vi giống hệt bản cũ.
- Các định dạng khác (DOCX, XLSX, CSV, HTML, MD): không bị ảnh hưởng.

## 7. Việc cần làm trước khi code

- [ ] **Xác nhận đường đi từ `open_file_by_path` đến Editor Buffer và Preview**:
  - `open_file_by_path(path)` đặt trạng thái loading trên tab, `editor_view.set_loading()`, `preview.set_content("*Loading...*")`.
  - `load_document` chạy trong `asyncio.to_thread`.
  - Khi hoàn tất: `target_tab.full_content = content`.
  - Editor nhận: `self.editor_view.set_text(content[:EDITOR_DISPLAY_LIMIT])`.
  - Preview nhận: tính `processed_md = await process_markdown_media_async(content, ...)` rồi gọi `self.preview.set_processed_content(processed_md, content, ...)`.
- [x] **Kiểm tra cache / index và Autosave theo đường dẫn tại `open_file_by_path`**:
  - Multi-Tab Deduplication Guard (`find_tab_by_path` L89-110 `file_controller.py`): Đã xác nhận nếu `force_reload=False` và tab đã mở thì chuyển tab mà không nạp lại -> Cần đặt `force_reload = True` khi `pages != existing_tab.selected_pages`.
  - MetadataIndex (PKB): Đã xác nhận chỉ quét Markdown/PKB cho backlinks, không can thiệp cache nội dung PDF.
  - Draft / Autosave (`perform_autosave` L1110 & `save_tab_session` L817): Đã xác nhận đọc `full_content` ghi draft `.md`, nhưng HIỆN TẠI CHƯA LƯU `selected_pages` trong meta JSON hay `tab_session.json`. Cần bổ sung vào cả hai hàm và khôi phục an toàn bằng `.get("selected_pages")`.
- [ ] **Xác nhận mở dialog trước khi tạo tab (Flet 0.86.4)**:
  - Kiểm chứng dialog gắn vào `self.page.overlay` trước khi `open_file_by_path` được kích hoạt.
  - Xác nhận khi bấm Hủy không tạo tab rác, không gây lỗi unmounted control.

## 8. Ngoài phạm vi (làm sau)

- Menu chuột phải "Convert với chọn trang..."
- MCP tool `import_document_to_markdown` tham số `pages`
- Nhớ lựa chọn trang lần sau
