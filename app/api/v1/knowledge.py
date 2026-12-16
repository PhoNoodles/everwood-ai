from collections.abc import AsyncIterator
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from psycopg.errors import UniqueViolation
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

from app.providers.models import Space
from app.repositories.database import Access, Connection, Row, one
from app.repositories.usage import api_account

router = APIRouter(prefix="/bases", tags=["knowledge"])
bearer = HTTPBearer()


async def authenticate(
    request: Request, auth: Annotated[HTTPAuthorizationCredentials, Depends(bearer)]
) -> Access:
    if not request.app.state.pool:
        raise HTTPException(503, "Database unavailable")
    access = Access(request.app.state.pool, auth.credentials)
    async with access.transaction() as (db, tenant):
        row = await one(
            db,
            """select rag.bound_base() as base,
                        rag.scope(true) is not null as admin""",
        )
    expected = request.headers.getlist("x-ai-tenant")
    base = row["base"]
    if base is None:
        if expected:
            raise HTTPException(403, "Bound credential required")
        return access
    route = request.scope["route"]
    documents = route.endpoint.__module__ == "app.api.v1.documents" and route.name in {
        "upload",
        "status",
        "publication",
        "withdraw",
        "restore",
        "history",
    }
    permitted = documents if row["admin"] else route.name == "grounded_chat"
    if (
        not permitted
        or expected != [str(tenant)]
        or request.path_params.get("base") != str(base)
    ):
        raise HTTPException(403, "Access denied")
    access.bound = True
    return access


async def authorized(
    request: Request, access: Annotated[Access, Depends(authenticate)]
) -> AsyncIterator[Access]:
    name = request.scope["route"].name
    if name in ("usage", "metrics"):
        yield access
        return
    operation = {
        "grounded_chat": "chat",
        "search": "search",
        "upload": "upload",
        "switch": "migration",
    }.get(name, "manage")
    async with api_account(access, operation):
        yield access


type Identity = Annotated[Access, Depends(authorized, scope="function")]


class BaseInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    name: str = Field(min_length=1, max_length=100)
    audience: Literal["customer", "internal"] = "internal"


async def register(db: Connection, space: Space) -> UUID:
    spec = Jsonb(space.model_dump())
    await db.execute(
        "insert into rag.models(spec) values(%s) on conflict do nothing", (spec,)
    )
    return UUID(
        str((await one(db, "select id from rag.models where spec=%s", (spec,)))["id"])
    )


@router.post("", status_code=201)
async def create_base(body: BaseInput, request: Request, access: Identity) -> Row:
    try:
        async with access.transaction(admin=True) as (db, tenant):
            settings = request.app.state.settings
            if settings.embedding_provider == "gemini" and not (
                settings.hosted_synthetic and settings.gemini_key
            ):
                raise HTTPException(503, "Hosted embedding is disabled")
            model = await register(db, Space.configured(settings))
            return await one(
                db,
                """insert into knowledge_bases(tenant_id,name,audience,model_id)
            values(%s,%s,%s,%s) returning id,name,audience,model_id""",
                (tenant, body.name, body.audience, model),
            )
    except UniqueViolation:
        raise HTTPException(409, "Name already exists") from None


@router.get("")
async def list_bases(access: Identity) -> list[Row]:
    async with access.transaction() as (db, tenant):
        return await (
            await db.execute(
                """select id,name,audience,is_active from knowledge_bases
        where tenant_id=%s order by name""",
                (tenant,),
            )
        ).fetchall()


@router.patch("/{base}")
async def activate(base: UUID, active: bool, access: Identity) -> Row:
    async with access.transaction(admin=True) as (db, tenant):
        return await one(
            db,
            """update knowledge_bases set is_active=%s
        where id=%s and tenant_id=%s returning id,is_active""",
            (active, base, tenant),
        )
