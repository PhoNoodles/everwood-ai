create extension if not exists vector with schema extensions;
create schema rag;
revoke all on schema rag from public, anon, authenticated, service_role;
create role everwood_api login noinherit nobypassrls;
create role everwood_worker login noinherit nobypassrls;
grant usage on schema rag, public, extensions to everwood_api, everwood_worker;

create table rag.credentials (
 digest text primary key check(length(digest)=64),
 tenant_id uuid not null references public.tenants,
 admin boolean not null default false,
 user_id uuid,
 revoked boolean not null default false,
 foreign key(user_id,tenant_id) references public.tenant_memberships on delete cascade
);
revoke all on rag.credentials from public, anon, authenticated, service_role;
create function rag.scope(require_admin boolean default false) returns uuid
language sql stable security definer set search_path='' as $$
 select c.tenant_id from rag.credentials c join public.tenants t on t.id=c.tenant_id
 left join public.tenant_memberships m on (m.user_id,m.tenant_id)=(c.user_id,c.tenant_id)
 where c.digest=current_setting('rag.digest',true) and not c.revoked and t.is_active
 and (not require_admin or c.admin)
 and (c.user_id is null or (m.user_id is not null and
      (not c.admin or m.role in ('owner','admin'))))
$$;
revoke all on function rag.scope(boolean) from public,anon,authenticated,service_role;
grant execute on function rag.scope(boolean) to everwood_api;

create table rag.models (
 id uuid primary key default gen_random_uuid(),
 spec jsonb not null unique,
 dimensions integer generated always as ((spec->>'dimensions')::integer) stored not null,
 unique(id,dimensions), check(dimensions between 1 and 16000)
);
alter table public.knowledge_bases
 add column model_id uuid references rag.models,
 add column target_id uuid references rag.models,
 add column previous_id uuid references rag.models,
 add column retrieval jsonb not null default '{}',
 add constraint distinct_models check(model_id<>target_id);
alter table public.documents add column auto_publish boolean not null default false;
alter table public.document_versions add column pipeline jsonb not null default '{}';
create table rag.originals (
 version_id uuid primary key references public.document_versions on delete cascade,
 content bytea not null
);
create table rag.chunks (
 id uuid primary key default gen_random_uuid(),
 version_id uuid not null references public.document_versions on delete cascade,
 ordinal integer not null check(ordinal>=0),
 page integer check(page>0), body text not null check(length(body)>0),
 terms tsvector generated always as (to_tsvector('english',body)) stored,
 unique(version_id,ordinal)
);
create table rag.embeddings (
 chunk_id uuid references rag.chunks on delete cascade,
 model_id uuid not null,
 embedding extensions.vector not null,
 dimensions integer generated always as (extensions.vector_dims(embedding)) stored,
 primary key(chunk_id,model_id),
 foreign key(model_id,dimensions) references rag.models(id,dimensions),
 check(extensions.vector_norm(embedding)>0)
);
create table rag.jobs (
 id uuid primary key default gen_random_uuid(),
 version_id uuid not null references public.document_versions on delete cascade,
 model_id uuid not null references rag.models,
 kind text not null check(kind in ('ingest','backfill')),
 priority integer not null default 10,
 state text not null default 'queued' check(state in ('queued','leased','done','failed')),
 available_at timestamptz not null default now(),
 fence bigint not null default 0, attempts integer not null default 0,
 completed integer not null default 0,total integer not null default 0,
 unique(version_id,model_id)
);
create index on rag.jobs(priority desc,available_at) where state in ('queued','leased');
create index on public.documents(knowledge_base_id);
create index on rag.chunks using gin(terms);
grant select on public.tenants to everwood_worker;
create policy worker_active on public.tenants for select to everwood_worker using(is_active);

do $$
declare rel text;
begin
 foreach rel in array array['public.knowledge_bases','public.documents',
 'public.document_versions','rag.originals','rag.models','rag.chunks',
 'rag.embeddings','rag.jobs'] loop
  execute format('alter table %s enable row level security',rel);
  execute format('grant select on %s to everwood_api, everwood_worker',rel);
  execute format('create policy worker on %s to everwood_worker using(true) with check(true)',rel);
 end loop;
end $$;
grant insert on rag.models,rag.originals to everwood_api;
grant insert,update on public.knowledge_bases, public.documents, public.document_versions,
 rag.jobs to everwood_api;
grant update on public.documents, public.document_versions,rag.jobs to everwood_worker;
grant update(id) on public.knowledge_bases to everwood_worker;
grant insert on rag.chunks,rag.embeddings to everwood_worker;

create policy models_read on rag.models for select to everwood_api using(rag.scope() is not null);
create policy models_new on rag.models for insert to everwood_api with check(rag.scope(true) is not null);
create policy kb_read on public.knowledge_bases for select to everwood_api using(
 tenant_id=rag.scope(true) or (tenant_id=rag.scope() and audience='customer' and is_active));
create policy kb_manage on public.knowledge_bases to everwood_api
 using(tenant_id=rag.scope(true)) with check(tenant_id=rag.scope(true));
create policy doc_read on public.documents for select to everwood_api using(
 is_published and exists(select from public.knowledge_bases k where k.id=knowledge_base_id));
create policy doc_manage on public.documents to everwood_api using(
 exists(select from public.knowledge_bases k where k.id=knowledge_base_id and k.tenant_id=rag.scope(true)));
create policy version_read on public.document_versions for select to everwood_api using(
 processing_status='ready' and exists(select from public.documents d
 where d.id=document_id and d.active_version_id=document_versions.id));
create policy version_manage on public.document_versions to everwood_api using(
 rag.scope(true) is not null and exists(select from public.documents d where d.id=document_id));
create policy chunk_read on rag.chunks for select to everwood_api using(
 exists(select from public.document_versions v where v.id=version_id));
create policy vector_read on rag.embeddings for select to everwood_api using(
 exists(select from rag.chunks c where c.id=chunk_id));
create policy jobs_manage on rag.jobs to everwood_api using(
 rag.scope(true) is not null and exists(select from public.document_versions v where v.id=version_id));
create policy original_new on rag.originals for insert to everwood_api with check(
 rag.scope(true) is not null and exists(select from public.document_versions v where v.id=version_id));
