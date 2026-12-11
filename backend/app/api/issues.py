import base64
import json
import uuid
from typing import List, Optional
from datetime import datetime
from fastapi import APIRouter, Depends, HTTPException, Query, Request, UploadFile, File, status, Response
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Project, Issue, IssueComment, ConceptVersion
from app.schemas import (
    IssueCreate,
    IssueUpdate,
    IssueRead,
    IssueCommentCreate,
    IssueCommentRead,
)
from app.auth import get_current_user, require_authenticated, require_editor_or_admin
from app.bcf.bcf_service import export_bcf_zip, import_bcf_zip
from app.uploads import read_limited

router = APIRouter(tags=["issues"])


def _parse_json_dict(raw: Optional[str]):
    if not raw:
        return None
    try:
        val = json.loads(raw)
        return val if isinstance(val, dict) else None
    except Exception:
        return None


def _decode_snapshot_bytes(raw: Optional[str]):
    """Decode stored base64 PNG/JPEG snapshot string into (bytes, media_type) or (None, None)."""
    if not raw:
        return None, None
    s = raw.strip()
    media = "image/png"
    if s.startswith("data:image/jpeg;base64,"):
        media = "image/jpeg"
        b64 = s.split(",", 1)[1]
    elif s.startswith("data:image/png;base64,"):
        media = "image/png"
        b64 = s.split(",", 1)[1]
    else:
        b64 = s
    try:
        data = base64.b64decode(b64, validate=False)
    except Exception:
        return None, None
    if not data:
        return None, None
    if data[:3] == b"\xff\xd8\xff":
        media = "image/jpeg"
    elif data[:8] == b"\x89PNG\r\n\x1a\n":
        media = "image/png"
    return data, media


def _serialize_comment(c: IssueComment, include_snapshots: bool = True) -> IssueCommentRead:
    has_snap = bool(getattr(c, "snapshot_png_base64", None))
    return IssueCommentRead(
        id=c.id,
        guid=c.guid,
        issue_id=c.issue_id,
        author=c.author,
        comment=c.comment,
        date=c.date,
        modified_date=c.modified_date,
        markup_json=_parse_json_dict(getattr(c, "markup_json", None)),
        viewpoint_data=_parse_json_dict(getattr(c, "viewpoint_data", None)),
        snapshot_png_base64=getattr(c, "snapshot_png_base64", None) if include_snapshots else None,
        snapshot_url=f"/api/issues/{c.issue_id}/comments/{c.id}/snapshot" if has_snap else None,
    )


def _serialize_issue(issue: Issue, change_id: Optional[int] = None, include_snapshots: bool = True) -> IssueRead:
    comments = [_serialize_comment(c, include_snapshots=include_snapshots) for c in (issue.comments or [])]

    vp_data = _parse_json_dict(issue.viewpoint_data)
    markup_data = _parse_json_dict(getattr(issue, "markup_json", None))
    has_snap = bool(issue.snapshot_png_base64)

    linked = None
    if issue.linked_elements:
        try:
            linked = json.loads(issue.linked_elements)
        except Exception:
            pass

    return IssueRead(
        id=issue.id,
        guid=issue.guid,
        project_id=issue.project_id,
        title=issue.title,
        description=issue.description,
        status=issue.status,
        priority=issue.priority,
        topic_type=issue.topic_type,
        stage=issue.stage,
        creation_author=issue.creation_author,
        creation_date=issue.creation_date,
        modified_author=issue.modified_author,
        modified_date=issue.modified_date,
        assigned_to=issue.assigned_to,
        due_date=issue.due_date,
        viewpoint_data=vp_data,
        linked_elements=linked,
        snapshot_png_base64=issue.snapshot_png_base64 if include_snapshots else None,
        snapshot_url=f"/api/issues/{issue.id}/snapshot" if has_snap else None,
        markup_json=markup_data,
        concept_version_id=getattr(issue, "concept_version_id", None),
        comments=comments,
        change_id=change_id,
    )


def check_issue_create_access(
    project_id: int,
    request: Request,
    db: Session = Depends(get_db),
):
    from app.api.ai_changes import get_edit_caller
    return get_edit_caller(request, db, project_id)


@router.post(
    "/api/projects/{project_id}/issues",
    response_model=IssueRead,
    status_code=status.HTTP_201_CREATED,
)
def create_issue(
    project_id: int,
    payload: IssueCreate,
    request: Request,
    db: Session = Depends(get_db),
    caller = Depends(check_issue_create_access),
):
    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    from app.models import AIChangeLog
    author_name = caller.username

    concept_ver_id = payload.concept_version_id
    if concept_ver_id is not None:
        cv = db.query(ConceptVersion).filter(
            ConceptVersion.id == concept_ver_id,
            ConceptVersion.project_id == project_id,
        ).first()
        if not cv:
            raise HTTPException(status_code=404, detail="Design option (concept version) not found in this project")

    issue = Issue(
        guid=str(uuid.uuid4()),
        project_id=project_id,
        title=payload.title.strip() or "Untitled Issue",
        description=payload.description,
        status=payload.status or "open",
        priority=payload.priority or "normal",
        topic_type=payload.topic_type or "Issue",
        stage=payload.stage,
        creation_author=author_name,
        creation_date=datetime.utcnow(),
        assigned_to=payload.assigned_to,
        due_date=payload.due_date,
        viewpoint_data=json.dumps(payload.viewpoint_data) if payload.viewpoint_data else None,
        linked_elements=json.dumps([e.model_dump() for e in payload.linked_elements]) if payload.linked_elements else None,
        snapshot_png_base64=payload.snapshot_png_base64,
        markup_json=json.dumps(payload.markup_json) if payload.markup_json else None,
        concept_version_id=concept_ver_id,
    )
    db.add(issue)
    db.flush()

    change_id = None
    if caller.token_id is not None or caller.via == "token":
        log_entry = AIChangeLog(
            project_id=project_id,
            token_id=caller.token_id,
            kind="issue_created",
            object_id=str(issue.id),
            before_json="{}",
            after_json=json.dumps({"issue_id": issue.id, "title": issue.title, "status": issue.status}),
        )
        db.add(log_entry)
        db.flush()
        change_id = log_entry.id

    db.commit()
    db.refresh(issue)
    return _serialize_issue(issue, change_id=change_id)


@router.get(
    "/api/projects/{project_id}/issues",
    response_model=List[IssueRead],
)
def list_issues(
    project_id: int,
    status_filter: Optional[str] = Query(None, alias="status"),
    priority: Optional[str] = None,
    assigned_to: Optional[str] = None,
    concept_version_id: Optional[int] = None,
    has_markup: Optional[bool] = None,
    include_snapshots: bool = Query(False),
    db: Session = Depends(get_db),
    _user=Depends(require_authenticated),
):
    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    query = db.query(Issue).filter(Issue.project_id == project_id)
    if status_filter:
        query = query.filter(Issue.status == status_filter.lower())
    if priority:
        query = query.filter(Issue.priority == priority.lower())
    if assigned_to:
        query = query.filter(Issue.assigned_to == assigned_to)
    if concept_version_id is not None:
        query = query.filter(Issue.concept_version_id == concept_version_id)
    if has_markup is True:
        query = query.filter(Issue.markup_json.isnot(None))
    elif has_markup is False:
        query = query.filter(Issue.markup_json.is_(None))

    issues = query.order_by(Issue.creation_date.desc()).all()
    return [_serialize_issue(i, include_snapshots=include_snapshots) for i in issues]


@router.get("/api/issues/{issue_id}/snapshot")
def get_issue_snapshot(
    issue_id: int,
    db: Session = Depends(get_db),
    _user=Depends(require_authenticated),
):
    issue = db.query(Issue).filter(Issue.id == issue_id).first()
    if not issue or not issue.snapshot_png_base64:
        raise HTTPException(status_code=404, detail="Snapshot not found")
    data, media = _decode_snapshot_bytes(issue.snapshot_png_base64)
    if not data:
        raise HTTPException(status_code=404, detail="Snapshot not found")
    return Response(
        content=data,
        media_type=media,
        headers={
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, max-age=3600",
        },
    )


@router.get("/api/issues/{issue_id}/comments/{comment_id}/snapshot")
def get_comment_snapshot(
    issue_id: int,
    comment_id: int,
    db: Session = Depends(get_db),
    _user=Depends(require_authenticated),
):
    c = db.query(IssueComment).filter(
        IssueComment.id == comment_id,
        IssueComment.issue_id == issue_id,
    ).first()
    if not c or not getattr(c, "snapshot_png_base64", None):
        raise HTTPException(status_code=404, detail="Snapshot not found")
    data, media = _decode_snapshot_bytes(c.snapshot_png_base64)
    if not data:
        raise HTTPException(status_code=404, detail="Snapshot not found")
    return Response(
        content=data,
        media_type=media,
        headers={
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, max-age=3600",
        },
    )


@router.get(
    "/api/issues/{issue_id}",
    response_model=IssueRead,
)
def get_issue(
    issue_id: int,
    db: Session = Depends(get_db),
    _user=Depends(require_authenticated),
):
    issue = db.query(Issue).filter(Issue.id == issue_id).first()
    if not issue:
        raise HTTPException(status_code=404, detail="Issue not found")
    return _serialize_issue(issue)


@router.patch(
    "/api/issues/{issue_id}",
    response_model=IssueRead,
)
def update_issue(
    issue_id: int,
    payload: IssueUpdate,
    db: Session = Depends(get_db),
    user=Depends(require_editor_or_admin),
):
    issue = db.query(Issue).filter(Issue.id == issue_id).first()
    if not issue:
        raise HTTPException(status_code=404, detail="Issue not found")

    author_name = user.get("username", "admin") if isinstance(user, dict) else getattr(user, "username", "admin")

    if payload.title is not None:
        issue.title = payload.title.strip() or issue.title
    if payload.description is not None:
        issue.description = payload.description
    if payload.status is not None:
        issue.status = payload.status
    if payload.priority is not None:
        issue.priority = payload.priority
    if payload.topic_type is not None:
        issue.topic_type = payload.topic_type
    if payload.stage is not None:
        issue.stage = payload.stage
    if payload.assigned_to is not None:
        issue.assigned_to = payload.assigned_to
    if payload.due_date is not None:
        issue.due_date = payload.due_date
    if payload.viewpoint_data is not None:
        issue.viewpoint_data = json.dumps(payload.viewpoint_data)
    if payload.linked_elements is not None:
        issue.linked_elements = json.dumps([e.model_dump() for e in payload.linked_elements])
    if payload.snapshot_png_base64 is not None:
        issue.snapshot_png_base64 = payload.snapshot_png_base64
    if payload.markup_json is not None:
        issue.markup_json = json.dumps(payload.markup_json)
    if payload.concept_version_id is not None:
        cv = db.query(ConceptVersion).filter(
            ConceptVersion.id == payload.concept_version_id,
            ConceptVersion.project_id == issue.project_id,
        ).first()
        if not cv:
            raise HTTPException(status_code=404, detail="Design option (concept version) not found in this project")
        issue.concept_version_id = payload.concept_version_id

    issue.modified_author = author_name
    issue.modified_date = datetime.utcnow()

    db.commit()
    db.refresh(issue)
    return _serialize_issue(issue)


@router.delete(
    "/api/issues/{issue_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_issue(
    issue_id: int,
    db: Session = Depends(get_db),
    _user=Depends(require_editor_or_admin),
):
    issue = db.query(Issue).filter(Issue.id == issue_id).first()
    if not issue:
        raise HTTPException(status_code=404, detail="Issue not found")
    db.delete(issue)
    db.commit()
    return None


@router.post(
    "/api/issues/{issue_id}/comments",
    response_model=IssueCommentRead,
    status_code=status.HTTP_201_CREATED,
)
def add_issue_comment(
    issue_id: int,
    payload: IssueCommentCreate,
    db: Session = Depends(get_db),
    user=Depends(require_editor_or_admin),
):
    issue = db.query(Issue).filter(Issue.id == issue_id).first()
    if not issue:
        raise HTTPException(status_code=404, detail="Issue not found")

    author_name = user.get("username", "admin") if isinstance(user, dict) else getattr(user, "username", "admin")

    comment = IssueComment(
        guid=str(uuid.uuid4()),
        issue_id=issue_id,
        author=author_name,
        comment=payload.comment.strip(),
        date=datetime.utcnow(),
        markup_json=json.dumps(payload.markup_json) if payload.markup_json else None,
        viewpoint_data=json.dumps(payload.viewpoint_data) if payload.viewpoint_data else None,
        snapshot_png_base64=payload.snapshot_png_base64,
    )
    db.add(comment)

    issue.modified_author = author_name
    issue.modified_date = datetime.utcnow()

    db.commit()
    db.refresh(comment)
    return _serialize_comment(comment)


@router.get(
    "/api/projects/{project_id}/issues/export-bcf",
)
def export_project_bcf(
    project_id: int,
    db: Session = Depends(get_db),
    _user=Depends(require_authenticated),
):
    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    try:
        buf = export_bcf_zip(project_id, db)
    except Exception as err:
        raise HTTPException(status_code=400, detail=f"BCF 2.1 Export failed: {err}")

    filename = f"BCF_{project.name.replace(' ', '_')}_{project_id}.bcfzip"
    return Response(
        content=buf.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post(
    "/api/projects/{project_id}/issues/import-bcf",
    response_model=List[IssueRead],
)
async def import_project_bcf(
    project_id: int,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    user=Depends(require_editor_or_admin),
):
    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    author_name = user.get("username", "import") if isinstance(user, dict) else getattr(user, "username", "import")

    content = await read_limited(file)
    try:
        imported = import_bcf_zip(project_id, content, db, default_author=author_name)
    except Exception as err:
        raise HTTPException(status_code=400, detail=f"BCF 2.1 Import validation failed: {err}")

    return [_serialize_issue(i) for i in imported]


@router.post("/api/projects/{project_id}/issues/import-clashes", dependencies=[Depends(require_editor_or_admin)])
async def import_clash_report(project_id: int, request: Request, file: UploadFile = File(...), db: Session = Depends(get_db),
                              user=Depends(get_current_user)):
    """Navisworks clash report (XML) or clash JSON -> Clash issues linked to the clashing elements (app/clash_import.py)."""
    from app.clash_import import MAX_BYTES, ClashImportError, import_clashes, parse

    if not db.query(Project).filter(Project.id == project_id).first():
        raise HTTPException(status_code=404, detail="Project not found")
    name = (file.filename or "clashes.xml").replace("\\", "/").rsplit("/", 1)[-1]
    if not name.lower().endswith((".xml", ".json")):
        raise HTTPException(status_code=400, detail="Upload the Navisworks clash report as XML, or clash results as JSON")
    data = await file.read(MAX_BYTES + 1)
    try:
        clashes = parse(data, name)
    except ClashImportError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return import_clashes(db, project_id, clashes, getattr(user, "username", None) or "clash import")

