"""Optional worker-only replication to a private Supabase Storage bucket."""

import hashlib
from uuid import UUID

import httpx

from app.core.config import Settings


async def archive(
    s: Settings,
    client: httpx.AsyncClient,
    path: str,
    data: bytes,
    mime: str,
    digest: str,
) -> None:
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError("Original failed integrity check")
    if not s.storage_url and not s.storage_key and not s.storage_jwt:
        return
    if not s.storage_url or not s.storage_key or not s.storage_jwt:
        raise ValueError("Incomplete storage configuration")
    parts = path.split("/")
    if len(parts) != 3 or any(str(UUID(part)) != part for part in parts):
        raise ValueError("Unexpected storage path")
    key = s.storage_key.get_secret_value()
    url = s.storage_url.rstrip("/") + "/storage/v1/object/everwood-originals/" + path
    headers = {
        "apikey": key,
        "Authorization": "Bearer " + s.storage_jwt.get_secret_value(),
        "Content-Type": mime,
        "x-upsert": "true",
    }
    response = await client.post(url, headers=headers, content=data, timeout=30)
    response.raise_for_status()
