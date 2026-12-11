from datetime import datetime, date
from typing import Dict, Any, Optional, Tuple, List
from sqlalchemy.orm import Session
from sqlalchemy import func

from app.config import settings
from app.models import LLMUsage
from app.schemas import ProjectQueryRequest, QueryCondition
from app.llm.base import BaseLLMProvider, LLMTranslationResult
from app.llm.anthropic_provider import AnthropicProvider
from app.llm.openai_provider import OpenAIProvider
from app.llm.google_provider import GoogleProvider


# Global override provider for unit testing without live API keys
_override_provider: Optional[BaseLLMProvider] = None


def set_override_provider(provider: Optional[BaseLLMProvider]) -> None:
    global _override_provider
    _override_provider = provider


def is_provider_configured() -> bool:
    if _override_provider is not None:
        return True
    return settings.is_llm_configured


def get_llm_provider() -> BaseLLMProvider:
    if _override_provider:
        return _override_provider
    if settings.llm_provider in ("openai", "local", "ollama"):
        return OpenAIProvider()
    if settings.llm_provider == "google":
        return GoogleProvider()
    return AnthropicProvider()


def get_today_request_count(db: Session) -> int:
    """Return count of LLM requests made today (UTC)."""
    today_start = datetime.combine(date.today(), datetime.min.time())
    return (
        db.query(func.count(LLMUsage.id))
        .filter(LLMUsage.created_at >= today_start)
        .scalar()
        or 0
    )


def log_llm_usage(
    db: Session,
    project_id: Optional[int],
    question: str,
    res: LLMTranslationResult,
    success: bool = True,
) -> None:
    """Log per-request token usage, latency, provider, and model."""
    try:
        rec = LLMUsage(
            project_id=project_id,
            question=question[:500] if question else None,
            provider=res.provider,
            model=res.model,
            mode=getattr(res, "mode", None),
            input_tokens=res.input_tokens,
            output_tokens=res.output_tokens,
            latency_ms=round(res.latency_ms, 2),
            success=success,
        )
        db.add(rec)
        db.commit()
    except Exception:
        db.rollback()


def validate_query_against_catalogue(
    raw_query: Dict[str, Any],
    catalogue: Dict[str, Any],
) -> Tuple[Optional[ProjectQueryRequest], Optional[str]]:
    """
    Validates the translated query using the ProjectQueryRequest Pydantic schema
    AND checks that every pset/name exists in the catalogue. Text values for '=' or 'in'
    are case-insensitively normalized against catalogue values when available.
    """
    try:
        req = ProjectQueryRequest(
            match=raw_query.get("match") or "all",
            conditions=raw_query.get("conditions") or [],
            ifc_class=raw_query.get("ifc_class") or None,
            aggregate=raw_query.get("aggregate") or None,
        )
    except Exception as e:
        return None, f"Schema validation error: {str(e)}"

    known_props = {(p["pset"], p["name"]): p for p in catalogue.get("properties", [])}
    known_classes = set(catalogue.get("ifc_classes", []))

    # Validate IFC class if given
    if req.ifc_class and known_classes and req.ifc_class not in known_classes:
        return None, f"IFC class '{req.ifc_class}' does not exist in masterplan catalogue. Available: {sorted(list(known_classes))}"

    # Validate conditions
    normalized_conditions: List[QueryCondition] = []
    for cond in req.conditions:
        key = (cond.pset, cond.name)
        if key not in known_props:
            # Check case-insensitive pset/name match
            matched_key = None
            for (p_pset, p_name) in known_props.keys():
                if p_pset.lower() == cond.pset.lower() and p_name.lower() == cond.name.lower():
                    matched_key = (p_pset, p_name)
                    break
            if not matched_key:
                return None, f"Property '{cond.pset}.{cond.name}' not found in project catalogue."
            cond = QueryCondition(pset=matched_key[0], name=matched_key[1], op=cond.op, value=cond.value)
            key = matched_key

        prop_meta = known_props[key]

        # Normalize text values if distinct_values are available
        distinct_vals = prop_meta.get("distinct_values")
        is_complete = prop_meta.get("distinct_values_complete", True)
        if distinct_vals and cond.op in ("=", "in"):
            val_map = {str(d["value"]).lower(): str(d["value"]) for d in distinct_vals}
            allowed_str = ", ".join([f"'{d['value']}'" for d in distinct_vals])

            if cond.op == "=":
                raw_str = str(cond.value).strip().lower()
                if raw_str in val_map:
                    cond = QueryCondition(pset=cond.pset, name=cond.name, op=cond.op, value=val_map[raw_str])
                elif is_complete:
                    return None, f"Value '{cond.value}' for property '{cond.pset}.{cond.name}' is not in catalogue. Allowed values: {allowed_str}"
            elif cond.op == "in":
                if isinstance(cond.value, (list, tuple)):
                    new_vals = []
                    for x in cond.value:
                        rx = str(x).strip().lower()
                        if rx in val_map:
                            new_vals.append(val_map[rx])
                        elif is_complete:
                            return None, f"Value '{x}' for property '{cond.pset}.{cond.name}' is not in catalogue. Allowed values: {allowed_str}"
                        else:
                            new_vals.append(str(x))
                    cond = QueryCondition(pset=cond.pset, name=cond.name, op=cond.op, value=new_vals)
                else:
                    rx = str(cond.value).strip().lower()
                    if rx in val_map:
                        cond = QueryCondition(pset=cond.pset, name=cond.name, op=cond.op, value=val_map[rx])
                    elif is_complete:
                        return None, f"Value '{cond.value}' for property '{cond.pset}.{cond.name}' is not in catalogue. Allowed values: {allowed_str}"

        normalized_conditions.append(cond)

    # Validate aggregate if given
    if req.aggregate and req.aggregate.pset and req.aggregate.name:
        agg_key = (req.aggregate.pset, req.aggregate.name)
        if agg_key not in known_props:
            # Try case-insensitive
            matched_agg_key = None
            for (p_pset, p_name) in known_props.keys():
                if p_pset.lower() == req.aggregate.pset.lower() and p_name.lower() == req.aggregate.name.lower():
                    matched_agg_key = (p_pset, p_name)
                    break
            if not matched_agg_key:
                return None, f"Aggregate property '{req.aggregate.pset}.{req.aggregate.name}' not found in catalogue."
            req.aggregate.pset = matched_agg_key[0]
            req.aggregate.name = matched_agg_key[1]

    req.conditions = normalized_conditions
    return req, None


def format_human_readable_filter(req: ProjectQueryRequest) -> str:
    """Formats human-readable string representation of the interpreted filter."""
    parts = []
    if req.ifc_class:
        parts.append(f"Type: {req.ifc_class}")

    cond_parts = []
    for c in req.conditions:
        cond_parts.append(f"{c.pset}.{c.name} {c.op} {c.value}")

    joiner = " AND " if req.match == "all" else " OR "
    if cond_parts:
        parts.append(joiner.join(cond_parts))

    if req.aggregate:
        parts.append(f"Aggregate: {req.aggregate.fn.upper()}({req.aggregate.pset or ''}.{req.aggregate.name or ''})")

    return " | ".join(parts) if parts else "All elements"


def format_template_answer(
    req: ProjectQueryRequest,
    count: int,
    aggregate_value: Optional[float],
) -> str:
    """Generates a grounded natural language answer from a template using real query figures."""
    if req.aggregate:
        fn_name = req.aggregate.fn.upper()
        prop_label = f"{req.aggregate.pset}.{req.aggregate.name}" if req.aggregate.pset and req.aggregate.name else "matching elements"
        if aggregate_value is not None:
            return f"Found {count} matching element(s). The {fn_name} of {prop_label} is {aggregate_value:g}."
        return f"Found {count} matching element(s). No numeric data available for {fn_name} of {prop_label}."

    if count == 0:
        return "No matching elements found in the masterplan for this question."
    if count == 1:
        return f"Found 1 matching element: {format_human_readable_filter(req)}."
    return f"Found {count} matching elements matching: {format_human_readable_filter(req)}."
