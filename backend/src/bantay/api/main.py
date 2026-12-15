"""FastAPI application for the synthetic-only BANTAY vertical slice."""

from __future__ import annotations

import re
from collections.abc import Generator
from uuid import uuid4

from fastapi import Depends, FastAPI, Header, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from bantay.authorization.service import AuditPersistenceError, authorize_and_record
from bantay.config import Settings
from bantay.database import build_engine, build_session_factory
from bantay.models import SyntheticRecord

ACTOR_ID_PATTERN = re.compile(r"^synthetic-[a-z0-9-]{1,52}$")
SOURCE_ID_PATTERN = re.compile(r"^SYN-SOURCE-[A-Z0-9-]{1,32}$")


class SyntheticRecordAccessRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    matter_id: str = Field(pattern=r"^SYN-MATTER-[A-Z0-9-]{1,32}$", max_length=64)
    record_id: str = Field(pattern=r"^SYN-RECORD-[A-Z0-9-]{1,32}$", max_length=64)
    source_id: str = Field(pattern=SOURCE_ID_PATTERN, max_length=64)
    requested_fields: list[str] = Field(max_length=3)
    purpose_code: str = Field(pattern=r"^SYNTHETIC_[A-Z0-9_]{1,80}$", max_length=96)
    legal_basis_reference: str = Field(pattern=r"^SYNTHETIC_[A-Z0-9_]{1,80}$", max_length=96)


class SyntheticRecordResponse(BaseModel):
    fields: dict[str, str]
    is_synthetic: bool


def create_app(
    *,
    settings: Settings | None = None,
    session_factory: sessionmaker[Session] | None = None,
) -> FastAPI:
    current_settings = settings or Settings.from_environment()
    engine = build_engine(current_settings.database_url) if session_factory is None else None
    factory = session_factory or build_session_factory(engine)  # type: ignore[arg-type]
    app = FastAPI(
        title="BANTAY Synthetic API",
        version="0.1.0",
        description="Synthetic-only development interface. Not an operational system.",
    )
    app.state.session_factory = factory
    app.state.engine = engine
    app.state.settings = current_settings
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
        allow_credentials=False,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type", "X-Synthetic-Actor"],
    )

    def get_session() -> Generator[Session]:
        with factory() as session:
            yield session

    @app.get("/healthz", tags=["system"])
    def health_check(session: Session = Depends(get_session)) -> dict[str, str]:
        try:
            session.execute(text("SELECT 1"))
        except SQLAlchemyError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Database is not ready.",
            ) from exc
        return {
            "status": "ok",
            "environment": current_settings.environment,
            "database": "ready",
        }

    @app.post(
        "/api/v1/synthetic/records/access",
        response_model=SyntheticRecordResponse,
        tags=["synthetic-only"],
    )
    def access_synthetic_record(
        payload: SyntheticRecordAccessRequest,
        x_synthetic_actor: str | None = Header(default=None, alias="X-Synthetic-Actor"),
        session: Session = Depends(get_session),
    ) -> SyntheticRecordResponse:
        if not current_settings.synthetic_mode:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Synthetic identity adapter is disabled outside synthetic mode.",
            )
        actor_id = (
            x_synthetic_actor
            if x_synthetic_actor is not None and ACTOR_ID_PATTERN.fullmatch(x_synthetic_actor)
            else None
        )
        correlation_id = str(uuid4())
        try:
            decision_id, result = authorize_and_record(
                session,
                environment=current_settings.environment,
                actor_id=actor_id,
                matter_id=payload.matter_id,
                resource_id=payload.record_id,
                source_id=payload.source_id,
                requested_fields=tuple(payload.requested_fields),
                purpose_code=payload.purpose_code,
                legal_basis_reference=payload.legal_basis_reference,
                correlation_id=correlation_id,
            )
        except AuditPersistenceError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Authorization audit is unavailable; the operation was not performed.",
            ) from exc
        if not result.allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "code": "authorization_denied",
                    "message": "The requested synthetic operation is not authorized.",
                    "decision_id": decision_id,
                },
            )
        record = session.scalar(
            select(SyntheticRecord).where(
                SyntheticRecord.record_id == payload.record_id,
                SyntheticRecord.matter_id == payload.matter_id,
                SyntheticRecord.source_id == payload.source_id,
                SyntheticRecord.is_synthetic.is_(True),
            )
        )
        if record is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Synthetic record not found.",
            )
        available_values = {
            "record_id": record.record_id,
            "title": record.title,
            "content": record.content,
        }
        return SyntheticRecordResponse(
            fields={field: available_values[field] for field in payload.requested_fields},
            is_synthetic=record.is_synthetic,
        )

    return app


app = create_app()
