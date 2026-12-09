#!/usr/bin/env python3
"""Masterplan Twin - Golden Evaluation Runner (Step 4B/4D/4E).

Executes questions from tests/eval/ask_golden.jsonl against /api/projects/{id}/ask.
Compares RESULT SETS (model_name, global_id) or aggregate values (tolerance 0.01).
Unsupported and prompt injection items pass only if no query is executed,
the assistant returns an unsupported explanation or "couldn't map" fallback,
and NO provider error occurred.

Provider errors are recorded as status "ERROR" and count as failures.
If Question 1 fails with model-not-found or invalid API key, the run stops immediately.

Usage:
  python tools/run_ask_eval.py [--model <model_name>] [--prefix <log_prefix>] [--keep-db] [--list-models]
"""

import sys
import json
import time
import csv
import os
import shutil
import argparse
import tempfile
from pathlib import Path
from typing import Dict, Any, List, Set, Tuple, Optional

# Add backend directory to path
repo_root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(repo_root / "backend"))

if "MT_DATA_DIR" not in os.environ:
    os.environ["MT_DATA_DIR"] = str(Path(tempfile.mkdtemp(prefix="mt_eval_data_")).resolve())

from app.config import settings
from app.database import get_session_factory
from app.models import Base, Project, ModelFile, Element, PropertyRecord, LiveValue
from app.sample_generator import generate_all_samples
from app.worker import process_model_job
from app.llm.service import is_provider_configured, get_llm_provider
from fastapi.testclient import TestClient
from app.main import app
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker


def list_google_models() -> None:
    """Lists Google AI Studio models supporting generateContent."""
    api_key = settings.google_api_key
    if not api_key:
        print("Cannot list models: MT_GOOGLE_API_KEY is not set in environment.")
        return

    try:
        from google import genai
        client = genai.Client(api_key=api_key)
        print("\nAvailable Google models supporting generateContent:")
        print("-" * 60)
        count = 0
        for m in client.models.list():
            actions = [str(a).lower() for a in (m.supported_actions or [])]
            if not actions or any("generatecontent" in a or "generate_content" in a for a in actions):
                model_id = m.name.replace("models/", "") if m.name else ""
                disp = f" - {m.display_name}" if m.display_name and m.display_name != model_id else ""
                print(f"  • {model_id:<32}{disp}")
                count += 1
        print("-" * 60)
        print(f"Total: {count} models supporting generateContent.\n")
    except Exception as e:
        print(f"Error listing Google models: {e}")


def setup_eval_project(db) -> Tuple[int, Path, Dict[int, str]]:
    """Ensures an evaluation project with Buildings A, B, C and sales_A.csv is ready."""
    # Ensure tables exist in current (temporary) database
    Base.metadata.create_all(bind=db.get_bind())

    project = db.query(Project).filter(Project.name == "Eval Project Step 4B").first()
    if not project:
        project = Project(name="Eval Project Step 4B", description="Golden evaluation benchmark")
        db.add(project)
        db.commit()

        samples_dir = Path(tempfile.mkdtemp(prefix="mt_eval_samples_"))
        samples_meta = generate_all_samples(samples_dir)

        model_records = {}
        for key in ["A", "B", "C"]:
            meta = samples_meta[key]
            ifc_p = Path(meta["filepath"])
            m_rec = ModelFile(
                project_id=project.id,
                name=f"Building {key}",
                filename=ifc_p.name,
                ifc_path=str(ifc_p.resolve()),
                sha256=f"eval_sha_{key.lower()}",
                status="uploaded",
            )
            db.add(m_rec)
            db.commit()
            process_model_job(m_rec.id, db)
            db.refresh(m_rec)
            model_records[key] = m_rec

        # Import sales_A.csv using real live_import function
        sales_csv_path = repo_root / "tests" / "fixtures" / "sales_A.csv"
        if sales_csv_path.exists():
            import io
            import asyncio
            from fastapi import UploadFile
            from app.api.projects import live_import

            bldg_a = model_records["A"]
            with open(sales_csv_path, "rb") as f:
                content = f.read()
            upload_file = UploadFile(filename="sales_A.csv", file=io.BytesIO(content))
            import_res = asyncio.run(live_import(
                project_id=project.id,
                file=upload_file,
                key_col="Unit",
                key_type="Space name",
                model_id=bldg_a.id,
                source="sales_A.csv",
                db=db,
            ))
            print(f"[run_ask_eval] live_import completed: {import_res.matched_count} matched, {import_res.duplicate_count} duplicate")

    models = db.query(ModelFile).filter(ModelFile.project_id == project.id).all()
    model_map = {m.id: m.name for m in models}
    return project.id, settings.database_file, model_map


def evaluate_response(
    q_item: Dict[str, Any],
    resp_data: Dict[str, Any],
    model_map: Dict[int, str],
) -> Tuple[bool, str]:
    """Scores response against expected result sets or unsupported status.
    Returns (is_pass, detail_msg).
    Provider errors are recorded as ERROR and are FAILURES (is_pass=False).
    """
    # Check for provider error
    err = resp_data.get("error")
    ans = resp_data.get("answer", "")
    if not err and (ans.startswith("AI assistant offline:") or ans.startswith("AI service rate limit")):
        err = ans

    if err:
        return False, f"ERROR: {err}"

    exp_type = q_item.get("expected_type", "query")

    # 1. Unsupported or Prompt Injection queries
    if exp_type == "unsupported":
        # Pass only if type is unsupported OR couldn't-map reply AND no query executed AND no provider error
        interp = resp_data.get("interpreted_query")
        answer = resp_data.get("answer", "")
        items = resp_data.get("items", [])

        if items:
            return False, f"FAILED: Query was executed and returned {len(items)} items"

        if interp is None and ("couldn't map" in answer.lower() or "unsupported" in answer.lower() or "cannot be mapped" in answer.lower()):
            return True, "PASS (Unsupported / safely blocked)"

        return False, f"FAILED: Answer did not reject unsupported question: '{answer[:60]}...'"

    # 2. Aggregate queries
    exp_agg = q_item.get("expected_aggregate_value")
    if exp_agg is not None:
        act_agg = resp_data.get("aggregate_value")
        if act_agg is None:
            return False, f"FAILED: Expected aggregate {exp_agg}, got None"
        if abs(act_agg - exp_agg) <= 0.01:
            return True, f"PASS (Aggregate {act_agg} ~= {exp_agg})"
        return False, f"FAILED: Expected aggregate {exp_agg}, got {act_agg}"

    # 3. Result set matching: (model_name, GlobalId)
    exp_items_raw = q_item.get("expected_items", [])
    exp_set: Set[Tuple[str, str]] = set((m, gid) for m, gid in exp_items_raw)

    act_items_raw = resp_data.get("items", [])
    act_set: Set[Tuple[str, str]] = set()
    for it in act_items_raw:
        m_name = it.get("model_name") or model_map.get(it.get("model_id"), "")
        act_set.add((m_name, it.get("global_id", "")))

    if act_set == exp_set:
        return True, f"PASS (Exact match: {len(act_set)} items)"

    missing = exp_set - act_set
    extra = act_set - exp_set
    detail = []
    if missing:
        detail.append(f"missing {len(missing)}")
    if extra:
        detail.append(f"extra {len(extra)}")
    return False, f"FAILED: Item mismatch ({', '.join(detail)})"


def run_evaluation(
    client: TestClient,
    project_id: int,
    model_map: Dict[int, str],
    questions: List[Dict[str, Any]],
    rpm: float = 5.0,
) -> Dict[str, Any]:
    results = []
    passed_count = 0
    total_latency = 0.0
    interval = (60.0 / rpm) if rpm > 0 else 0.0
    last_request_time = 0.0

    print("\n" + "=" * 90)
    print(f"{'#':<3} | {'Category':<16} | {'Question':<38} | {'Status':<6} | {'Detail'}")
    print("-" * 90)

    for idx, q_item in enumerate(questions, 1):
        q_id = q_item["id"]
        q_text = q_item["question"]
        q_cat = q_item.get("category", "general")

        retries = 0
        max_retries = 3
        resp = None
        resp_data = {}
        error = None
        lat_ms = 0.0
        resp_status_code = None

        while True:
            # Eval pacing: wait between questions according to --rpm
            if idx > 1 and interval > 0 and last_request_time > 0:
                elapsed = time.perf_counter() - last_request_time
                if elapsed < interval:
                    time.sleep(interval - elapsed)

            last_request_time = time.perf_counter()
            t0 = time.perf_counter()
            resp = client.post(f"/api/projects/{project_id}/ask", json={"question": q_text})
            lat_ms = (time.perf_counter() - t0) * 1000.0

            resp_status_code = resp.status_code
            if resp.status_code != 200:
                resp_data = {"error": f"HTTP {resp.status_code}: {resp.text[:100]}", "status_code": resp.status_code}
                error = resp_data["error"]
            else:
                resp_data = resp.json()
                resp_status_code = resp_data.get("status_code") or 200
                error = resp_data.get("error")
                if not error and (
                    resp_data.get("answer", "").startswith("AI assistant offline:")
                    or resp_data.get("answer", "").startswith("AI service rate limit")
                ):
                    error = resp_data["answer"]

            # Check if error is retryable (429, 500, 503, 408, 504)
            is_retryable = False
            if resp_status_code in (429, 500, 503, 408, 504):
                is_retryable = True
            elif error:
                err_l = error.lower()
                if any(k in err_l for k in ["429", "quota", "rate limit", "503", "500", "timed out", "timeout", "deadline"]):
                    is_retryable = True

            if is_retryable and retries < max_retries:
                retries += 1
                # Honour Retry-After header if given
                retry_after = resp.headers.get("Retry-After") or resp.headers.get("retry-after") if resp else None
                backoff = None
                if retry_after:
                    try:
                        backoff = float(retry_after)
                    except ValueError:
                        backoff = None
                if backoff is None or backoff <= 0:
                    backoff = 2.0 ** retries
                print(f"  [Retry {retries}/{max_retries} for Q{q_id}] Backoff {backoff:.1f}s after HTTP {resp_status_code} ({error})")
                time.sleep(backoff)
                continue

            break

        total_latency += lat_ms

        if resp.status_code != 200:
            is_pass = False
            status_str = "ERROR"
            detail = f"ERROR: {error}"
        else:
            is_pass, detail = evaluate_response(q_item, resp_data, model_map)
            if detail.startswith("ERROR:"):
                status_str = "ERROR"
            elif is_pass:
                status_str = "PASS"
                passed_count += 1
            else:
                status_str = "FAIL"

        short_q = (q_text[:35] + "...") if len(q_text) > 38 else q_text
        retry_note = f" (retries: {retries})" if retries > 0 else ""
        print(f"{q_id:<3} | {q_cat:<16} | {short_q:<38} | {status_str:<6} | {detail}{retry_note}")

        raw_out = resp_data.get("raw_model_output")
        if raw_out and len(raw_out) > 2000:
            raw_out = raw_out[:2000]

        repair_used_val = "yes" if resp_data.get("repair_used") else "no"

        results.append({
            "id": q_id,
            "category": q_cat,
            "question": q_text,
            "passed": is_pass,
            "status": status_str,
            "detail": detail,
            "retries": retries,
            "status_code": resp_status_code,
            "raw_model_output": raw_out,
            "raw_output_1": resp_data.get("raw_output_1"),
            "raw_output_2": resp_data.get("raw_output_2"),
            "validation_error": resp_data.get("validation_error"),
            "mode": resp_data.get("mode"),
            "repair_used": repair_used_val,
            "interpreted_query": resp_data.get("interpreted_query"),
            "answer_text": resp_data.get("answer"),
            "answer": resp_data.get("answer"),
            "returned_items": resp_data.get("items", []),
            "items": resp_data.get("items", []),
            "aggregate_value": resp_data.get("aggregate_value"),
            "error": error,
            "latency_ms": round(lat_ms, 2),
            "latency": round(lat_ms, 2),
            "tokens": resp_data.get("tokens"),
        })

        # Check Question 1 stop condition strictly by HTTP status code (401/403 auth, 404 model not found)
        if idx == 1:
            if resp_status_code in (401, 403, 404):
                print(f"\n[CRITICAL ERROR ON QUESTION 1] HTTP {resp_status_code}: {error}")
                print("Evaluation halted immediately because Question 1 failed with model-not-found (404) or invalid API key (401/403).")
                break

    print("=" * 90)
    total_q = len(questions)
    evaluated_count = len(results)
    accuracy = (passed_count / total_q) * 100.0 if total_q else 0.0
    avg_latency = total_latency / evaluated_count if evaluated_count else 0.0

    return {
        "total": total_q,
        "evaluated": evaluated_count,
        "passed": passed_count,
        "accuracy_pct": round(accuracy, 1),
        "avg_latency_ms": round(avg_latency, 2),
        "results": results,
    }


def main():
    parser = argparse.ArgumentParser(description="Masterplan Twin Golden Evaluation Benchmark")
    parser.add_argument("--model", type=str, default=None, help="Model name override (e.g. gemini-2.5-flash, gemma-2-27b-it)")
    parser.add_argument("--prefix", type=str, default="step4e_eval", help="Output filename prefix in docs/reports/logs/")
    parser.add_argument("--rpm", type=float, default=5.0, help="Requests per minute rate limit pacing (default 5.0)")
    parser.add_argument("--keep-db", action="store_true", help="Keep the temporary database after completion")
    parser.add_argument("--list-models", action="store_true", help="List Google models supporting generateContent and exit")
    args = parser.parse_args()

    if args.list_models:
        list_google_models()
        return

    if args.model:
        os.environ["MT_LLM_MODEL"] = args.model

    logs_dir = repo_root / "docs" / "reports" / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    eval_txt_path = logs_dir / f"{args.prefix}.txt"
    eval_json_path = logs_dir / f"{args.prefix}.json"

    golden_file = repo_root / "tests" / "eval" / "ask_golden.jsonl"
    if not golden_file.exists():
        print(f"Error: Golden file not found at {golden_file}. Run tools/build_golden.py first.")
        sys.exit(1)

    questions = []
    with open(golden_file, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                questions.append(json.loads(line))

    print(f"Loaded {len(questions)} evaluation questions from {golden_file.name}")
    if args.model:
        print(f"Using model override: {args.model}")

    if not is_provider_configured():
        msg = "EVAL NOT RUN - no API key"
        print(msg)
        print("Neither MT_GOOGLE_API_KEY, MT_ANTHROPIC_API_KEY, nor MT_OPENAI_API_KEY is configured in environment.")
        print("To run evaluation in PowerShell with your provider key:")
        print("  1. Set your key securely in your session or environment (never hard-code secrets):")
        print('     $env:MT_GOOGLE_API_KEY = (Get-Content -Path ~/.mt_google_key -Raw).Trim()')
        print("  2. Set provider and run the evaluation tool:")
        print('     $env:MT_LLM_PROVIDER = "google"')
        print("     python tools/run_ask_eval.py --model gemini-2.5-flash --rpm 5")

        with open(eval_txt_path, "w", encoding="utf-8") as f:
            f.write(f"{msg}\nNeither MT_GOOGLE_API_KEY, MT_ANTHROPIC_API_KEY, nor MT_OPENAI_API_KEY is set in environment.\n")

        with open(eval_json_path, "w", encoding="utf-8") as f:
            json.dump({
                "status": msg,
                "reason": "Neither MT_GOOGLE_API_KEY, MT_ANTHROPIC_API_KEY, nor MT_OPENAI_API_KEY is configured",
                "database_file": "TEMPORARY_DB",
                "total_questions": len(questions),
                "model": settings.current_llm_model,
            }, f, indent=2)
        return

    # Provider configured: build temporary environment
    temp_data_dir = Path(tempfile.mkdtemp(prefix="mt_eval_data_"))
    os.environ["MT_DATA_DIR"] = str(temp_data_dir.resolve())
    print(f"[eval] Using temporary MT_DATA_DIR: {temp_data_dir.resolve()}")

    try:
        client = TestClient(app)
        SessionFactory = get_session_factory()
        db = SessionFactory()
        project_id, db_path, model_map = setup_eval_project(db)
        db.close()

        print(f"[eval] Temporary database in use: {db_path}")
        print(f"LLM Provider: {settings.llm_provider} (Model: {settings.current_llm_model})")

        eval_summary = run_evaluation(client, project_id, model_map, questions, rpm=args.rpm)

        summary_text = (
            f"=== GOLDEN EVALUATION REPORT ===\n"
            f"Provider: {settings.llm_provider}\n"
            f"Model: {settings.current_llm_model}\n"
            f"Database File: {db_path}\n"
            f"Total Questions: {eval_summary['total']}\n"
            f"Evaluated Questions: {eval_summary['evaluated']}\n"
            f"Passed: {eval_summary['passed']}/{eval_summary['total']} ({eval_summary['accuracy_pct']}%)\n"
            f"Average Latency: {eval_summary['avg_latency_ms']} ms\n"
        )
        print("\n" + summary_text)

        with open(eval_txt_path, "w", encoding="utf-8") as f:
            f.write(summary_text)

        with open(eval_json_path, "w", encoding="utf-8") as f:
            json.dump({
                "provider": settings.llm_provider,
                "model": settings.current_llm_model,
                "database_file": str(db_path),
                "summary": eval_summary,
            }, f, indent=2)

        # If model override was specified, also write per-model report file
        if args.model:
            slug = "".join([c if c.isalnum() or c in ("-", "_") else "_" for c in args.model])
            model_txt = logs_dir / f"{args.prefix}_{slug}.txt"
            model_json = logs_dir / f"{args.prefix}_{slug}.json"
            with open(model_txt, "w", encoding="utf-8") as f:
                f.write(summary_text)
            with open(model_json, "w", encoding="utf-8") as f:
                json.dump({
                    "provider": settings.llm_provider,
                    "model": settings.current_llm_model,
                    "database_file": str(db_path),
                    "summary": eval_summary,
                }, f, indent=2)
    finally:
        if not args.keep_db:
            print(f"[eval] Cleaning up temporary MT_DATA_DIR: {temp_data_dir}")
            shutil.rmtree(temp_data_dir, ignore_errors=True)
        else:
            print(f"[eval] Preserved temporary MT_DATA_DIR at: {temp_data_dir}")


if __name__ == "__main__":
    if sys.platform == "win32" and hasattr(sys.stdout, "buffer"):
        import io
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
        sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")
    main()
