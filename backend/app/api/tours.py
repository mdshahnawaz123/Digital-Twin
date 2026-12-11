"""W2: guided walk tours API. Anyone signed in can list and play tours; saving and deleting are editor/admin only."""
from typing import Any, Dict

from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy.orm import Session

from app import tours
from app.auth import require_authenticated, require_editor_or_admin
from app.database import get_db
from app.models import Project

router = APIRouter(prefix="/api/projects", tags=["tours"])


def _project(db: Session, project_id: int) -> None:
    if not db.get(Project, project_id):
        raise HTTPException(status_code=404, detail="Project not found")


def _uname(user) -> str:
    return getattr(user, "username", "") or ""


@router.get("/{project_id}/tours")
def list_tours(project_id: int, db: Session = Depends(get_db), _u=Depends(require_authenticated)):
    _project(db, project_id)
    return {"tours": tours.list_tours(project_id)}


@router.get("/{project_id}/tours/{tour_id}")
def get_tour(project_id: int, tour_id: str, db: Session = Depends(get_db), _u=Depends(require_authenticated)):
    _project(db, project_id)
    try:
        return tours.get(project_id, tour_id)
    except tours.TourError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Tour not found")


@router.post("/{project_id}/tours", status_code=201)
def save_tour(project_id: int, body: Dict[str, Any] = Body(...), db: Session = Depends(get_db),
              user=Depends(require_editor_or_admin)):
    _project(db, project_id)
    try:
        return tours.save(project_id, body, _uname(user))
    except tours.TourError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.delete("/{project_id}/tours/{tour_id}", status_code=204)
def delete_tour(project_id: int, tour_id: str, db: Session = Depends(get_db), _u=Depends(require_editor_or_admin)):
    _project(db, project_id)
    try:
        tours.delete(project_id, tour_id)
    except tours.TourError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Tour not found")
