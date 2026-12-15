-- The active pointer is retained during the recovery period.
alter table public.documents
  add column withdrawn_at timestamptz,
  add column purge_after timestamptz,
  add constraint withdrawal_hides_document check
    (withdrawn_at is null or (not is_published and not auto_publish));
create index expired_documents on public.documents(purge_after)
  where withdrawn_at is not null;
-- NULL means pre-migration archive status unknown. Resolve before erasure.
alter table public.document_versions add column archive_origin text;
alter table public.document_versions alter column archive_origin set default '';

create table rag.retention_events(
 tenant_id uuid not null, base_id uuid not null, document_id uuid not null,
 event text not null check(event in ('withdrawn','restored','purged')),
 happened_at timestamptz not null default clock_timestamp()
);
alter table rag.retention_events enable row level security;
revoke all on rag.retention_events from public,anon,authenticated,service_role;
grant select on rag.retention_events to everwood_api;
create policy admin_events on rag.retention_events for select to everwood_api
 using (tenant_id=rag.scope(true));

create function rag.record_lifecycle() returns trigger
language plpgsql security definer set search_path='' as $$
declare action text;
begin
 if tg_op='DELETE' then
   action:='purged';
 elsif new.withdrawn_at is distinct from old.withdrawn_at then
   action:=case when new.withdrawn_at is null then 'restored' else 'withdrawn' end;
 else
   return new;
 end if;
 insert into rag.retention_events(tenant_id,base_id,document_id,event)
 select tenant_id,old.knowledge_base_id,old.id,action from public.knowledge_bases
 where id=old.knowledge_base_id;
 return null;
end $$;
revoke all on function rag.record_lifecycle() from public,anon,authenticated,service_role;
create trigger document_history after update of withdrawn_at or delete
 on public.documents for each row execute function rag.record_lifecycle();

-- The only hard-delete capability available to the worker is time-gated.
create function rag.finish_purge(target uuid, deadline timestamptz)
returns boolean language plpgsql security definer set search_path='' as $$
begin
 perform 1 from public.documents where id=target and withdrawn_at is not null
   and withdrawn_at<=clock_timestamp()-interval '720 hours'
   and withdrawn_at=deadline for update;
 if not found then return false; end if;
 if exists(select from public.document_versions
           where document_id=target and archive_origin is distinct from '') then
   return false;
 end if;
 update public.documents set active_version_id=null where id=target;
 delete from public.document_versions where document_id=target;
 delete from public.documents where id=target;
 return true;
end $$;
revoke all on function rag.finish_purge(uuid,timestamptz)
 from public,anon,authenticated,service_role;
grant execute on function rag.finish_purge(uuid,timestamptz) to everwood_worker;
