"""Site snagging API: photo attachments with EXIF-stripping, mobile thumbnails, and Excel report (T-013)."""
from __future__ import annotations

import io
from datetime import datetime
import json
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile, status
from PIL import Image, ImageOps
import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill
from sqlalchemy.orm import Session

from app.auth import get_current_user, require_authenticated, require_editor_or_admin, verify_csrf
from app.database import get_db
from app.models import Issue, Project, User
from app.models_snagging import IssuePhoto
from app.storage import get_storage, project_key

router = APIRouter(prefix="/api/projects", tags=["snagging"])

MAX_PHOTO_BYTES = 15 * 1024 * 1024  # 15 MB
MAX_PHOTO_PIXELS = 60_000_000  # ~60 MP: larger is refused (protects against decompression bombs)
ALLOWED_FORMATS = {"JPEG": ("image/jpeg", "jpg"), "PNG": ("image/png", "png"), "WEBP": ("image/webp", "webp")}


def _get_issue(db: Session, project_id: int, issue_id: int) -> Issue:
    issue = db.get(Issue, issue_id)
    if not issue or issue.project_id != project_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Issue not found")
    return issue


def _get_photo(db: Session, project_id: int, issue_id: int, photo_id: int) -> IssuePhoto:
    photo = db.get(IssuePhoto, photo_id)
    if not photo or photo.issue_id != issue_id or photo.project_id != project_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Photo not found")
    return photo


def _serialize_photo(p: IssuePhoto) -> Dict[str, Any]:
    return {
        "id": p.id,
        "issue_id": p.issue_id,
        "project_id": p.project_id,
        "content_type": p.content_type,
        "width": p.width,
        "height": p.height,
        "size": p.size,
        "created_by": p.created_by,
        "created_at": p.created_at.isoformat() if p.created_at else None,
        "url": f"/api/projects/{p.project_id}/issues/{p.issue_id}/photos/{p.id}",
        "thumb_url": f"/api/projects/{p.project_id}/issues/{p.issue_id}/photos/{p.id}/thumb",
    }


@router.post(
    "/{project_id}/issues/{issue_id}/photos",
    dependencies=[Depends(require_editor_or_admin), Depends(verify_csrf)],
    status_code=status.HTTP_201_CREATED,
)
async def upload_issue_photo(
    project_id: int,
    issue_id: int,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    user: Optional[User] = Depends(get_current_user),
):
    _get_issue(db, project_id, issue_id)

    raw_bytes = await file.read(MAX_PHOTO_BYTES + 1)  # never read more than the limit into memory
    if len(raw_bytes) > MAX_PHOTO_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE if hasattr(status, "HTTP_413_CONTENT_TOO_LARGE") else 413,
            detail=f"Photo size exceeds maximum allowed 15 MB limit (got {len(raw_bytes)} bytes)",
        )

    try:
        pil_img = Image.open(io.BytesIO(raw_bytes))
        fmt = (pil_img.format or "").upper()
        if fmt not in ALLOWED_FORMATS:
            raise ValueError(f"Format {fmt} not allowed")
        if pil_img.width * pil_img.height > MAX_PHOTO_PIXELS:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                                detail="The photo has too many pixels (over 60 megapixels); use a smaller photo")
        pil_img.load()  # decode now, so a damaged image is a clear 400 instead of a server error later
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="File must be a valid JPEG, PNG, or WebP image",
        )

    # Re-encode with Pillow and drop all EXIF, including GPS. Keep orientation correct.
    pil_img = ImageOps.exif_transpose(pil_img)
    mime_type, ext = ALLOWED_FORMATS[fmt]

    # Convert mode for JPEG if needed
    save_img = pil_img
    if fmt == "JPEG" and save_img.mode in ("RGBA", "P", "LA"):
        save_img = save_img.convert("RGB")
    elif fmt != "JPEG" and save_img.mode not in ("RGB", "RGBA"):
        save_img = save_img.convert("RGBA")

    clean_buf = io.BytesIO()
    if fmt == "JPEG":
        save_img.save(clean_buf, format="JPEG", quality=88)
    elif fmt == "PNG":
        save_img.save(clean_buf, format="PNG", optimize=True)
    else:
        save_img.save(clean_buf, format="WEBP", quality=88)
    clean_bytes = clean_buf.getvalue()

    # 400 px thumbnail
    thumb_img = save_img.copy()
    thumb_img.thumbnail((400, 400), Image.Resampling.LANCZOS)
    thumb_buf = io.BytesIO()
    if fmt == "JPEG":
        thumb_img.save(thumb_buf, format="JPEG", quality=85)
    elif fmt == "PNG":
        thumb_img.save(thumb_buf, format="PNG", optimize=True)
    else:
        thumb_img.save(thumb_buf, format="WEBP", quality=85)
    thumb_bytes = thumb_buf.getvalue()

    creator = user.username if user else "admin"
    photo = IssuePhoto(
        issue_id=issue_id,
        project_id=project_id,
        content_type=mime_type,
        width=save_img.width,
        height=save_img.height,
        size=len(clean_bytes),
        storage_key="",
        thumbnail_key="",
        created_by=creator,
        created_at=datetime.utcnow(),
    )
    db.add(photo)
    db.flush()

    storage_key = project_key(db, project_id, "issues", str(issue_id), "photos", f"{photo.id}.{ext}")
    thumb_key = project_key(db, project_id, "issues", str(issue_id), "photos", f"{photo.id}_thumb.{ext}")
    photo.storage_key = storage_key
    photo.thumbnail_key = thumb_key

    store = get_storage()
    store.write_bytes(storage_key, clean_bytes)
    store.write_bytes(thumb_key, thumb_bytes)

    db.commit()
    db.refresh(photo)

    return _serialize_photo(photo)


@router.get(
    "/{project_id}/issues/{issue_id}/photos",
    dependencies=[Depends(require_authenticated)],
)
def list_issue_photos(
    project_id: int,
    issue_id: int,
    db: Session = Depends(get_db),
):
    _get_issue(db, project_id, issue_id)
    photos = (
        db.query(IssuePhoto)
        .filter(IssuePhoto.issue_id == issue_id, IssuePhoto.project_id == project_id)
        .order_by(IssuePhoto.id.asc())
        .all()
    )
    return [_serialize_photo(p) for p in photos]


@router.get(
    "/{project_id}/issues/{issue_id}/photos/{photo_id}",
    dependencies=[Depends(require_authenticated)],
)
def get_issue_photo(
    project_id: int,
    issue_id: int,
    photo_id: int,
    db: Session = Depends(get_db),
):
    photo = _get_photo(db, project_id, issue_id, photo_id)
    store = get_storage()
    data = store.read_bytes(photo.storage_key)
    if data is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Photo file not found in storage")
    return Response(
        content=data,
        media_type=photo.content_type,
        headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "private, max-age=3600"},
    )


@router.get(
    "/{project_id}/issues/{issue_id}/photos/{photo_id}/thumb",
    dependencies=[Depends(require_authenticated)],
)
def get_issue_photo_thumb(
    project_id: int,
    issue_id: int,
    photo_id: int,
    db: Session = Depends(get_db),
):
    photo = _get_photo(db, project_id, issue_id, photo_id)
    store = get_storage()
    data = store.read_bytes(photo.thumbnail_key)
    if data is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Thumbnail file not found in storage")
    return Response(
        content=data,
        media_type=photo.content_type,
        headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "private, max-age=3600"},
    )


@router.delete(
    "/{project_id}/issues/{issue_id}/photos/{photo_id}",
    dependencies=[Depends(require_editor_or_admin), Depends(verify_csrf)],
)
def delete_issue_photo(
    project_id: int,
    issue_id: int,
    photo_id: int,
    db: Session = Depends(get_db),
):
    photo = _get_photo(db, project_id, issue_id, photo_id)
    store = get_storage()
    store.delete(photo.storage_key)
    store.delete(photo.thumbnail_key)
    db.delete(photo)
    db.commit()
    return {"deleted": True, "id": photo_id}


@router.get(
    "/{project_id}/snags.xlsx",
    dependencies=[Depends(require_authenticated)],
)
def export_snags_excel(
    project_id: int,
    db: Session = Depends(get_db),
):
    proj = db.get(Project, project_id)
    if not proj:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found")

    snags = (
        db.query(Issue)
        .filter(Issue.project_id == project_id, Issue.topic_type.ilike("snag"))
        .order_by(Issue.id.desc())
        .all()
    )

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Snags"

    headers = [
        "Title",
        "Status",
        "Priority",
        "Assignee",
        "Due Date",
        "Element",
        "Photo Count",
        "Created By",
    ]
    ws.append(headers)

    header_fill = PatternFill(start_color="F1F5F9", end_color="F1F5F9", fill_type="solid")
    header_font = Font(name="Calibri", size=11, bold=True, color="0F172A")
    for col_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="left", vertical="center")

    for s in snags:
        # Extract element label
        element_str = ""
        if s.linked_elements:
            try:
                parsed = json.loads(s.linked_elements)
                if isinstance(parsed, list):
                    items = []
                    for el in parsed:
                        if isinstance(el, dict):
                            items.append(el.get("global_id") or el.get("name") or str(el))
                        else:
                            items.append(str(el))
                    element_str = ", ".join(items)
                elif isinstance(parsed, dict):
                    element_str = parsed.get("global_id") or parsed.get("name") or str(parsed)
                else:
                    element_str = str(parsed)
            except Exception:
                element_str = str(s.linked_elements)

        photo_count = db.query(IssuePhoto).filter(IssuePhoto.issue_id == s.id).count()
        due_str = s.due_date.strftime("%Y-%m-%d") if s.due_date else ""

        ws.append([
            s.title,
            s.status,
            s.priority,
            s.assigned_to or "",
            due_str,
            element_str,
            photo_count,
            s.creation_author or "",
        ])

    # Auto-adjust column widths
    for col in ws.columns:
        max_len = max(len(str(cell.value or "")) for cell in col)
        col_letter = openpyxl.utils.get_column_letter(col[0].column)
        ws.column_dimensions[col_letter].width = max(max_len + 3, 12)

    buf = io.BytesIO()
    wb.save(buf)
    excel_bytes = buf.getvalue()

    filename = f"snags_project_{project_id}.xlsx"
    return Response(
        content=excel_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
