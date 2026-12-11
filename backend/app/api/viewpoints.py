import json
from typing import List
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Project, Viewpoint
from app.schemas import ViewpointCreate, ViewpointResponse
from app.auth import require_authenticated, require_editor_or_admin

router = APIRouter(tags=["viewpoints"])


def _serialize_viewpoint(vp: Viewpoint) -> ViewpointResponse:
    return ViewpointResponse(
        id=vp.id,
        project_id=vp.project_id,
        name=vp.name,
        camera_position=json.loads(vp.camera_position) if vp.camera_position else {"x": 0, "y": 0, "z": 0},
        camera_target=json.loads(vp.camera_target) if vp.camera_target else {"x": 0, "y": 0, "z": 0},
        section_plane=json.loads(vp.section_plane) if vp.section_plane else None,
        color_by=vp.color_by,
        isolated_model_id=vp.isolated_model_id,
        hidden_element_guids=json.loads(vp.hidden_element_guids) if vp.hidden_element_guids else [],
        created_at=vp.created_at,
    )


@router.post("/api/projects/{project_id}/viewpoints", response_model=ViewpointResponse, status_code=status.HTTP_201_CREATED)
def create_viewpoint(
    project_id: int,
    payload: ViewpointCreate,
    db: Session = Depends(get_db),
    _user=Depends(require_editor_or_admin),
):
    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    vp = Viewpoint(
        project_id=project_id,
        name=payload.name.strip() or "Untitled Viewpoint",
        camera_position=json.dumps(payload.camera_position),
        camera_target=json.dumps(payload.camera_target),
        section_plane=json.dumps(payload.section_plane) if payload.section_plane else None,
        color_by=payload.color_by,
        isolated_model_id=payload.isolated_model_id,
        hidden_element_guids=json.dumps(payload.hidden_element_guids) if payload.hidden_element_guids else None,
    )
    db.add(vp)
    db.commit()
    db.refresh(vp)
    return _serialize_viewpoint(vp)


@router.get("/api/projects/{project_id}/viewpoints", response_model=List[ViewpointResponse])
def list_viewpoints(
    project_id: int,
    db: Session = Depends(get_db),
    _user=Depends(require_authenticated),
):
    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    viewpoints = db.query(Viewpoint).filter(Viewpoint.project_id == project_id).order_by(Viewpoint.created_at.desc()).all()
    return [_serialize_viewpoint(vp) for vp in viewpoints]


@router.get("/api/viewpoints/{viewpoint_id}", response_model=ViewpointResponse)
def get_viewpoint(
    viewpoint_id: int,
    db: Session = Depends(get_db),
    _user=Depends(require_authenticated),
):
    vp = db.query(Viewpoint).filter(Viewpoint.id == viewpoint_id).first()
    if not vp:
        raise HTTPException(status_code=404, detail="Viewpoint not found")
    return _serialize_viewpoint(vp)


@router.delete("/api/viewpoints/{viewpoint_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_viewpoint(
    viewpoint_id: int,
    db: Session = Depends(get_db),
    _user=Depends(require_editor_or_admin),
):
    vp = db.query(Viewpoint).filter(Viewpoint.id == viewpoint_id).first()
    if not vp:
        raise HTTPException(status_code=404, detail="Viewpoint not found")
    db.delete(vp)
    db.commit()
    return None
