from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy.orm import Session

from app.database import get_db
from app.auth import require_authenticated
from app.schemas import ModelComparisonResponse
from app.comparison import compare_models, export_comparison_excel

router = APIRouter(prefix="/api/models/compare", tags=["comparison"])


@router.get("", response_model=ModelComparisonResponse)
def compare_model_versions(
    base_model_id: int = Query(..., description="ID of baseline model version"),
    target_model_id: int = Query(..., description="ID of target/new model version"),
    db: Session = Depends(get_db),
    _user=Depends(require_authenticated),
):
    try:
        return compare_models(base_model_id, target_model_id, db)
    except ValueError as err:
        raise HTTPException(status_code=404, detail=str(err))
    except Exception as err:
        raise HTTPException(status_code=500, detail=f"Comparison failed: {err}")


@router.get("/export-excel")
def export_comparison_diff_excel(
    base_model_id: int = Query(..., description="ID of baseline model version"),
    target_model_id: int = Query(..., description="ID of target/new model version"),
    db: Session = Depends(get_db),
    _user=Depends(require_authenticated),
):
    try:
        buf = export_comparison_excel(base_model_id, target_model_id, db)
        filename = f"Model_Comparison_m{base_model_id}_vs_m{target_model_id}.xlsx"
        return Response(
            content=buf.getvalue(),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )
    except ValueError as err:
        raise HTTPException(status_code=404, detail=str(err))
    except Exception as err:
        raise HTTPException(status_code=500, detail=f"Excel generation failed: {err}")
