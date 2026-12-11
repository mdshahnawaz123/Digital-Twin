"""Platform F4: the AI gateway's policy. Every AI call asks `ai_refusal()` first; nothing calls a provider directly.

Order of checks (the first that applies refuses):
1. Project flagged confidential (P2001): never.
2. The firm switched AI off, or the firm has no setting and the install's default (MT_AI_DEFAULT_ON) is off.
3. The project switched AI off.
4. The firm's monthly token budget is used up (tokens of all its projects this calendar month, UTC).
5. The install's daily request limit is reached.
6. No provider key is configured.

Usage per firm comes from `llm_usage` (already logged per request).
"""
import os
from datetime import date, datetime
from typing import Any, Dict, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.config import settings
from app.models import LLMUsage, Organisation, Project


def ai_default_on() -> bool:
    """The install's default for firms without their own setting. On, so the in-house install keeps working as before."""
    return os.getenv("MT_AI_DEFAULT_ON", "true").strip().lower() in ("1", "true", "yes")


def _firm(db: Session, project: Project) -> Optional[Organisation]:
    if project.org_id is None:
        from app.tenancy import ensure_default_firm

        return ensure_default_firm(db)
    return db.get(Organisation, project.org_id)


def month_start(now: Optional[datetime] = None) -> datetime:
    now = now or datetime.utcnow()
    return datetime(now.year, now.month, 1)


def firm_tokens_this_month(db: Session, org_id: int) -> int:
    q = (db.query(func.coalesce(func.sum(LLMUsage.input_tokens + LLMUsage.output_tokens), 0))
         .join(Project, Project.id == LLMUsage.project_id)
         .filter(Project.org_id == org_id, LLMUsage.created_at >= month_start()))
    return int(q.scalar() or 0)


def ai_refusal(db: Session, project: Project) -> Optional[Dict[str, str]]:
    """None when AI may run for this project, else {"code", "message"} explaining why not (shown to the user)."""
    if project.is_confidential:
        return {"code": "confidential",
                "message": "Ask AI is disabled for confidential projects (project data cannot be sent to external AI providers)."}
    firm = _firm(db, project)
    firm_on = firm.ai_enabled if (firm is not None and firm.ai_enabled is not None) else ai_default_on()
    if not firm_on:
        return {"code": "firm_off", "message": "AI is switched off for your firm. A firm admin can switch it on."}
    if project.ai_enabled is False:
        return {"code": "project_off", "message": "AI is switched off for this project."}
    if firm is not None and firm.ai_monthly_token_budget is not None:
        used = firm_tokens_this_month(db, firm.id)
        if used >= firm.ai_monthly_token_budget:
            return {"code": "budget",
                    "message": f"Your firm's monthly AI budget is used up ({used:,} of {firm.ai_monthly_token_budget:,} tokens). "
                               "It resets on the 1st, or a firm admin can raise it."}
    today = datetime.combine(date.today(), datetime.min.time())
    today_count = db.query(func.count(LLMUsage.id)).filter(LLMUsage.created_at >= today).scalar() or 0
    if today_count >= settings.llm_daily_request_limit:
        return {"code": "daily_limit",
                "message": f"Daily request limit reached ({settings.llm_daily_request_limit} requests). Try again tomorrow."}
    from app.llm.service import is_provider_configured

    if not is_provider_configured():
        return {"code": "no_key", "message": "AI assistant offline: no API key configured for provider."}
    return None


def firm_usage(db: Session, org_id: int) -> Dict[str, Any]:
    """This month's AI use of a firm, per project (no question text: it may hold project data)."""
    rows = (db.query(Project.id, Project.name, func.count(LLMUsage.id),
                     func.coalesce(func.sum(LLMUsage.input_tokens + LLMUsage.output_tokens), 0))
            .join(LLMUsage, LLMUsage.project_id == Project.id)
            .filter(Project.org_id == org_id, LLMUsage.created_at >= month_start())
            .group_by(Project.id, Project.name).order_by(Project.id).all())
    firm = db.get(Organisation, org_id)
    total = sum(int(r[3]) for r in rows)
    return {"month": month_start().strftime("%Y-%m"), "tokens": total, "requests": sum(int(r[2]) for r in rows),
            "budget": firm.ai_monthly_token_budget if firm else None,
            "projects": [{"project_id": r[0], "name": r[1], "requests": int(r[2]), "tokens": int(r[3])} for r in rows]}
