# -*- coding: utf-8 -*-
"""Workbench-owned file store API (/wb/v1/files)."""
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status

from agentscope.app.deps import get_current_user_id, get_storage
from agentscope.app.storage import StorageBase

from ..contracts import CreateFileRequest, FileListResponse, FileRecordResponse
from ..security import DEFAULT_ORG_ID, identity_from_headers
from ..services.files import FileService, FileTooLargeError, FileValidationError

files_router = APIRouter(tags=["workbench-files"])


def _org_id(request: Request) -> str:
    identity = identity_from_headers(request.headers)
    return str(identity["org_id"]) if identity else DEFAULT_ORG_ID


@files_router.post(
    "/files",
    response_model=FileRecordResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Upload a workbench file (base64)",
)
async def upload_file(
    request: Request,
    body: CreateFileRequest,
    user_id: str = Depends(get_current_user_id),
    storage: StorageBase = Depends(get_storage),
) -> FileRecordResponse:
    if not body.filename.strip():
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="filename_required",
        )
    service = FileService(storage)
    try:
        record = await service.upload(
            _org_id(request),
            user_id,
            body.filename,
            body.content_base64,
            body.mime_type,
        )
    except FileValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    except FileTooLargeError as exc:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=str(exc),
        ) from exc
    return FileRecordResponse.model_validate(record)


@files_router.get("/files", response_model=FileListResponse, summary="List workbench files")
async def list_files(
    request: Request,
    user_id: str = Depends(get_current_user_id),
    storage: StorageBase = Depends(get_storage),
) -> FileListResponse:
    items = await FileService(storage).list(_org_id(request), user_id)
    return FileListResponse(items=items)


@files_router.get(
    "/files/{file_id}",
    response_model=FileRecordResponse,
    summary="Get workbench file metadata",
)
async def get_file(
    file_id: str,
    request: Request,
    user_id: str = Depends(get_current_user_id),
    storage: StorageBase = Depends(get_storage),
) -> FileRecordResponse:
    record = await FileService(storage).get(_org_id(request), user_id, file_id)
    if record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="file_not_found")
    return FileRecordResponse.model_validate(record)


@files_router.get("/files/{file_id}/download", summary="Download workbench file bytes")
async def download_file(
    file_id: str,
    request: Request,
    user_id: str = Depends(get_current_user_id),
    storage: StorageBase = Depends(get_storage),
) -> Response:
    result = await FileService(storage).read(_org_id(request), user_id, file_id)
    if result is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="file_not_found")
    record, data = result
    disposition = f"attachment; filename*=UTF-8''{quote(record['filename'])}"
    return Response(
        content=data,
        media_type=record["mime_type"],
        headers={"Content-Disposition": disposition},
    )


@files_router.delete(
    "/files/{file_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Soft delete a workbench file",
)
async def delete_file(
    file_id: str,
    request: Request,
    user_id: str = Depends(get_current_user_id),
    storage: StorageBase = Depends(get_storage),
) -> None:
    deleted = await FileService(storage).delete(_org_id(request), user_id, file_id)
    if not deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="file_not_found")
