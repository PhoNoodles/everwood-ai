-- A committed corpus has a unique revision within a KB. Use database time
-- only for expiry, never for invalidation (two writes can share a timestamp).
alter table public.knowledge_bases add column revision bigint not null default 0;

create function rag.advance_revision() returns trigger
language plpgsql set search_path='' as $$
begin
 if new.revision is distinct from old.revision or
    (new.is_active,new.audience,new.model_id,new.retrieval,new.tenant_id)
    is distinct from
    (old.is_active,old.audience,old.model_id,old.retrieval,old.tenant_id) then
   new.revision:=old.revision+1;
 end if;
 return new;
end $$;
create trigger advance_revision before update on public.knowledge_bases
 for each row execute function rag.advance_revision();

-- Workers may publish documents but cannot directly update KB settings.
create function rag.invalidate_document() returns trigger
language plpgsql security definer set search_path='' as $$
begin
 if tg_op='UPDATE' and
    (new.knowledge_base_id,new.active_version_id,new.is_published,new.withdrawn_at)
    is not distinct from
    (old.knowledge_base_id,old.active_version_id,old.is_published,old.withdrawn_at)
 then return null; end if;
 if tg_op<>'INSERT' and old.is_published then
   update public.knowledge_bases set revision=revision+1
   where id=old.knowledge_base_id;
 end if;
 if tg_op<>'DELETE' and new.is_published and
    (tg_op='INSERT' or not old.is_published or
     new.knowledge_base_id is distinct from old.knowledge_base_id) then
   update public.knowledge_bases set revision=revision+1
   where id=new.knowledge_base_id;
 end if;
 return null;
end $$;
create trigger invalidate_document after insert or update or delete on public.documents
 for each row execute function rag.invalidate_document();

create function rag.invalidate_version() returns trigger
language plpgsql security definer set search_path='' as $$
begin
 update public.knowledge_bases k set revision=k.revision+1
 from public.documents d where d.knowledge_base_id=k.id and d.is_published
 and d.active_version_id=new.id;
 return null;
end $$;
create trigger invalidate_version after update of processing_status,file_name
 on public.document_versions for each row
 when ((old.processing_status,old.file_name) is distinct from
       (new.processing_status,new.file_name))
 execute function rag.invalidate_version();

revoke all on function rag.advance_revision(),rag.invalidate_document(),
 rag.invalidate_version() from public,anon,authenticated,service_role;
