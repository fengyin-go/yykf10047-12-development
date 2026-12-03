"""盲审授权接口：在通用资源路由之前注册，避免被 /api/{module}/{entry_id} 抢先匹配。"""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Header, HTTPException, Query
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from urllib.parse import quote

from app.services import blind_review as service

router = APIRouter(prefix="/api/review/blind", tags=["盲审授权"])


class AssignPayload(BaseModel):
    reviewer: str = Field(min_length=1)


class ReassignPayload(BaseModel):
    reviewer: str = Field(min_length=1)
    acting_credential: str = Field(min_length=1)
    new_attachment: str | None = None


class OpinionPayload(BaseModel):
    content: str = ""
    receipt: str | None = None


class ConsumePayload(BaseModel):
    opinion_ids: list[int] = Field(default_factory=list)


def _fail(error: service.BlindReviewError) -> HTTPException:
    return HTTPException(
        status_code=error.status_code, detail={"message": error.message, "revoked": error.revoked}
    )


def _call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except service.BlindReviewError as error:
        raise _fail(error) from error


@router.get("/manuscripts/lookup")
def lookup_manuscript(
    number: str = Query(alias="number", min_length=1),
    project: str | None = Query(default=None),
) -> dict:
    """按编号查稿件；编号跨项目重复时必须同时给出项目，否则拒绝猜测。"""
    return _call(service.find_manuscript, number, project)


@router.get("/manuscripts")
def list_manuscripts() -> dict:
    return _call(service.list_manuscripts)


@router.get("/manuscripts/{manuscript_id}")
def get_manuscript(manuscript_id: int) -> dict:
    return _call(service.get_manuscript, manuscript_id)


@router.get("/manuscripts/{manuscript_id}/material")
def read_material(
    manuscript_id: int,
    token: str | None = Header(default=None, alias="X-Blind-Credential"),
    credential: str | None = Query(default=None),
) -> dict:
    return _call(service.read_material, manuscript_id, token or credential)


@router.get("/manuscripts/{manuscript_id}/attachment")
def download_attachment(
    manuscript_id: int,
    token: str | None = Header(default=None, alias="X-Blind-Credential"),
    credential: str | None = Query(default=None),
) -> PlainTextResponse:
    filename, content, headers = _call(
        service.read_attachment, manuscript_id, token or credential
    )
    disposition = (
        "attachment; filename=R6-review.txt; "
        f"filename*=UTF-8''{quote(filename, safe='')}"
    )
    return PlainTextResponse(
        content,
        media_type="text/plain; charset=utf-8",
        headers={**headers, "Content-Disposition": disposition},
    )


@router.post("/manuscripts/{manuscript_id}/assign")
def assign(manuscript_id: int, payload: AssignPayload) -> dict:
    return _call(service.assign, manuscript_id, payload.reviewer)


@router.post("/manuscripts/{manuscript_id}/reassign")
def reassign(manuscript_id: int, payload: ReassignPayload) -> dict:
    return _call(
        service.reassign,
        manuscript_id,
        payload.reviewer,
        payload.acting_credential,
        new_attachment=payload.new_attachment,
    )


@router.post("/manuscripts/{manuscript_id}/opinions")
def submit_opinion(
    manuscript_id: int,
    payload: OpinionPayload,
    token: str | None = Header(default=None, alias="X-Blind-Credential"),
    credential: str | None = Query(default=None),
) -> dict:
    return _call(
        service.submit_opinion,
        manuscript_id,
        payload.content,
        credential=token or credential,
        receipt=payload.receipt,
    )


@router.get("/credentials")
def list_credentials() -> dict:
    return _call(service.list_credentials)


@router.get("/credentials/status")
def credential_status(
    token: str | None = Header(default=None, alias="X-Blind-Credential"),
    credential: str | None = Query(default=None),
) -> dict:
    """旧页面复查：凭证即使已收回也返回状态说明，而不是沉默。"""
    return _call(service.credential_status, token or credential)


@router.get("/rounds")
def list_rounds(manuscript_id: int | None = Query(default=None)) -> dict:
    return _call(service.list_rounds, manuscript_id)


@router.get("/opinions")
def list_opinions(
    manuscript_id: int | None = Query(default=None),
    conclusion_id: int | None = Query(default=None),
) -> dict:
    return _call(
        service.list_opinions,
        manuscript_id=manuscript_id,
        conclusion_id=conclusion_id,
    )


@router.get("/conclusions/{conclusion_id}/pending")
def conclusion_pending(conclusion_id: int) -> dict:
    return _call(service.conclusion_pending, conclusion_id)


@router.post("/conclusions/{conclusion_id}/consume")
def consume_opinions(conclusion_id: int, payload: ConsumePayload) -> dict:
    return _call(service.consume_opinions, conclusion_id, payload.opinion_ids)
