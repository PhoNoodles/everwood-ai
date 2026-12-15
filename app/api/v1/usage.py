from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Query

from app.api.v1.knowledge import Identity
from app.repositories.database import Row

router = APIRouter(tags=["operations"])


@router.get("/usage")
async def usage(
    access: Identity,
    days: Annotated[int, Query(ge=1, le=90)] = 7,
    bucket: Literal["hour", "day"] = "day",
) -> Row:
    start = datetime.now(UTC) - timedelta(days=days)
    async with access.transaction(admin=True) as (db, tenant):
        rows = await (
            await db.execute(
                """
            select date_trunc(%s,started,'UTC') as period,kind,operation,provider,
             model,background,
             case when outcome='running' and expires<=now() then 'expired'
               else outcome end as state,
             count(*) as events,count(*) filter(where retry) as retries,
             sum(input_tokens)::bigint as measured_input_tokens,
             sum(output_tokens)::bigint as measured_output_tokens,
             count(*) filter(where input_tokens is null and kind='inference'
                 and outcome<>'limited') as unknown_inputs,
             count(*) filter(where output_tokens is null and operation='generate'
                 and outcome<>'limited') as unknown_outputs,
             round(avg(extract(epoch from finished-started))*1000,2) as mean_ms
             from rag.usage_events where tenant_id=%s and started>=%s
             group by 1,2,3,4,5,6,7 order by 1,2,3""",
                (bucket, tenant, start),
            )
        ).fetchall()
        limits = await (
            await db.execute(
                """select to_jsonb(l)-'tenant_id' as config from rag.limits l
                   where tenant_id=%s""",
                (tenant,),
            )
        ).fetchone()
        return {
            "since": start,
            "bucket": bucket,
            "limits": limits["config"] if limits else None,
            "usage": rows,
        }
