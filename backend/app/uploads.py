"""Bounded reading of uploaded files (review 2026-11-09): never read more than the limit into memory."""
from fastapi import HTTPException, UploadFile

IMPORT_MAX_BYTES = 25 * 1024 * 1024  # spreadsheets, CSV, BCF zips, programme files


async def read_limited(file: UploadFile, limit: int = IMPORT_MAX_BYTES) -> bytes:
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(status_code=413, detail=f"The file is larger than {limit // (1024 * 1024)} MB")
    return data
