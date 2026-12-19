import os
from dataclasses import dataclass
from typing import List, Optional, Callable

from src.core.errors import DocumentError, ErrorCode
from src.core.error_mapper import ErrorMapper
from src.core.validator import validate_file_pipeline
from src.core.registry import ModuleRegistry
import src.modules  # noqa: F401


@dataclass
class LoadResult:
    success: bool
    content: str = ""
    mode: str = ""
    path: str = ""
    session_id: str = ""
    error: Optional[DocumentError] = None
    error_short: Optional[str] = None
    error_detail: Optional[str] = None
    missing_dependencies: Optional[List[str]] = None


def get_missing_dependencies_for_path(path: str, module_name: Optional[str] = None) -> List[str]:
    if module_name:
        module = ModuleRegistry.get_module_by_name(module_name)
    else:
        ext = os.path.splitext(path)[1].lower()
        module = ModuleRegistry.get_module_by_extension(ext)
    if module:
        return module.check_dependencies()
    return []


def load_document(
    path: str,
    session_id: Optional[str] = None,
    module_name: Optional[str] = None,
    progress_callback: Optional[Callable[[int, int, str], None]] = None,
    pages: Optional[List[int]] = None,
) -> LoadResult:
    """
    Loads document file through the Validation Pipeline and Module Importers.
    Guarantees structured DocumentError on failure.
    If session_id is provided, sets MediaAssetManager active session directly without hashing.
    """
    # 1. Validation Pipeline Step (Exist -> Ext -> Type -> Perm -> Size -> Integrity)
    try:
        clean_path = validate_file_pipeline(path)
    except DocumentError as doc_err:
        return LoadResult(
            success=False,
            path=path,
            session_id=session_id or "",
            error=doc_err,
            error_short=doc_err.title,
            error_detail=doc_err.message,
        )
    except Exception as exc:
        doc_err = ErrorMapper.map_exception(exc, context_path=path, stage="read")
        return LoadResult(
            success=False,
            path=path,
            session_id=session_id or "",
            error=doc_err,
            error_short=doc_err.title,
            error_detail=doc_err.message,
        )

    # 2. Asset Manager Session
    from src.services.media_asset_manager import MediaAssetManager
    asset_mgr = MediaAssetManager()
    if session_id:
        asset_mgr.set_active_session(session_id)
        actual_session_id = session_id
    else:
        actual_session_id = asset_mgr.open_session(clean_path)

    ext = os.path.splitext(clean_path)[1].lower()
    if module_name:
        module = ModuleRegistry.get_module_by_name(module_name)
    else:
        module = ModuleRegistry.get_module_by_extension(ext)

    if not module:
        if ext == ".md":
            try:
                with open(clean_path, encoding="utf-8") as f:
                    raw_content = f.read()
                content = asset_mgr.import_local_images(raw_content, os.path.dirname(clean_path), session_id=actual_session_id)
                return LoadResult(success=True, content=content, mode="", path=clean_path, session_id=actual_session_id)
            except Exception as exc:
                doc_err = ErrorMapper.map_exception(exc, context_path=clean_path, stage="read")
                return LoadResult(success=False, path=clean_path, session_id=actual_session_id, error=doc_err, error_short=doc_err.title, error_detail=doc_err.message)

        doc_err = DocumentError(
            code=ErrorCode.UNSUPPORTED_EXTENSION,
            title="Định dạng không hỗ trợ",
            message=f"Tệp đuôi '{ext}' không được hỗ trợ.",
            suggestion="Chọn một tệp thuộc các định dạng .docx, .pdf, .xlsx, .csv, .md, .html.",
        )
        return LoadResult(success=False, path=clean_path, session_id=actual_session_id, error=doc_err, error_short=doc_err.title, error_detail=doc_err.message)

    # 3. Missing Dependencies Check
    missing = module.check_dependencies()
    if missing:
        missing_pkgs = ", ".join(missing)
        doc_err = ErrorMapper.map_exception(
            ModuleNotFoundError(missing_pkgs),
            context_path=clean_path,
            stage="read",
        )
        return LoadResult(
            success=False,
            path=clean_path,
            session_id=actual_session_id,
            error=doc_err,
            error_short=doc_err.title,
            error_detail=doc_err.message,
            missing_dependencies=missing,
        )

    # 4. Importer Execution
    try:
        import inspect
        sig = inspect.signature(module.load_to_markdown)
        kwargs = {}
        if "progress_callback" in sig.parameters and progress_callback is not None:
            kwargs["progress_callback"] = progress_callback
        if "pages" in sig.parameters and pages is not None:
            kwargs["pages"] = pages
        # print("[DEBUG] load_document kwargs keys:", list(kwargs.keys()), "pages:", pages)
        content = module.load_to_markdown(clean_path, **kwargs)
        mode = f"{module.name} -> MD"
        return LoadResult(success=True, content=content, mode=mode, path=clean_path, session_id=actual_session_id)
    except Exception as exc:
        doc_err = ErrorMapper.map_exception(exc, context_path=clean_path, stage="read")
        return LoadResult(
            success=False,
            path=clean_path,
            session_id=actual_session_id,
            error=doc_err,
            error_short=doc_err.title,
            error_detail=doc_err.message,
        )
