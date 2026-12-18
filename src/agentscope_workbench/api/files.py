# -*- coding: utf-8 -*-
"""Workbench 自有文件存储 API（/wb/v1/files）。

文件元数据落 SQL（wb_file_records），字节由 FileStore 写入本地目录；
接口按 org_id + user_id 隔离，删除为软删（仅置状态为 deleted）。
"""
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status

from agentscope.app.deps import get_current_user_id

from ..contracts import CreateFileRequest, FileListResponse, FileRecordResponse
from ..db.runtime import get_workbench_db
from ..security import DEFAULT_ORG_ID, identity_from_headers
from ..services.files import FileService, FileTooLargeError, FileValidationError

files_router = APIRouter(tags=["workbench-files"])


def _org_id(request: Request) -> str:
    """从 token/请求头解析组织 ID，缺失时回退默认组织。"""
    identity = identity_from_headers(request.headers)
    return str(identity["org_id"]) if identity else DEFAULT_ORG_ID


@files_router.post(
    "/files",
    response_model=FileRecordResponse,
    status_code=status.HTTP_201_CREATED,
    summary="上传工作台文件（base64）",
)
async def upload_file(
    request: Request,
    body: CreateFileRequest,
    user_id: str = Depends(get_current_user_id),
    db=Depends(get_workbench_db),
) -> FileRecordResponse:
    """校验文件名/base64/大小后写入对象存储并返回元数据。"""
    if not body.filename.strip():
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="filename_required",
        )
    service = FileService(db)
    try:
        record = await service.upload(
            _org_id(request),
            user_id,
            body.filename,
            body.content_base64,
            body.mime_type,
        )
    except FileValidationError as exc:
        # base64 非法等输入问题返回 422
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
    except FileTooLargeError as exc:
        # 超过 10MB 上限返回 413
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=str(exc),
        ) from exc
    return FileRecordResponse.model_validate(record)


@files_router.get("/files", response_model=FileListResponse, summary="列出工作台文件")
async def list_files(
    request: Request,
    user_id: str = Depends(get_current_user_id),
    db=Depends(get_workbench_db),
) -> FileListResponse:
    """只返回当前用户未删除的文件元数据。"""
    items = await FileService(db).list(_org_id(request), user_id)
    return FileListResponse(items=items)


@files_router.get(
    "/files/{file_id}",
    response_model=FileRecordResponse,
    summary="获取文件元数据",
)
async def get_file(
    file_id: str,
    request: Request,
    user_id: str = Depends(get_current_user_id),
    db=Depends(get_workbench_db),
) -> FileRecordResponse:
    """读取元数据；不存在或已删除统一返回 404。"""
    record = await FileService(db).get(_org_id(request), user_id, file_id)
    if record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="file_not_found")
    return FileRecordResponse.model_validate(record)


@files_router.get("/files/{file_id}/download", summary="下载文件字节")
async def download_file(
    file_id: str,
    request: Request,
    user_id: str = Depends(get_current_user_id),
    db=Depends(get_workbench_db),
) -> Response:
    """按元数据 mime_type 返回字节，并强制 attachment 文件名编码。"""
    result = await FileService(db).read(_org_id(request), user_id, file_id)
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
    summary="软删除工作台文件",
)
async def delete_file(
    file_id: str,
    request: Request,
    user_id: str = Depends(get_current_user_id),
    db=Depends(get_workbench_db),
) -> None:
    """仅标记 deleted 状态，字节保留以供后续清理策略处理。"""
    deleted = await FileService(db).delete(_org_id(request), user_id, file_id)
    if not deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="file_not_found")
