-- Existing unbound credentials keep their original operator/development scope.
alter table public.knowledge_bases add constraint kb_tenant_binding unique(id,tenant_id);
alter table rag.credentials add column base_id uuid,
 add constraint credential_binding foreign key(base_id,tenant_id)
 references public.knowledge_bases(id,tenant_id) on delete cascade;

create function rag.bound_base() returns uuid
language sql stable security definer set search_path='' as $$
 select base_id from rag.credentials where digest=current_setting('rag.digest',true)
$$;
revoke all on function rag.bound_base() from public,anon,authenticated,service_role;
grant execute on function rag.bound_base() to everwood_api;

-- Additional restriction intersects existing tenant and audience policies.
create policy bound_base_only on public.knowledge_bases as restrictive
 for all to everwood_api using (
   (select rag.bound_base()) is null or
   (id=(select rag.bound_base()) and is_active and audience='customer')
 ) with check ((select rag.bound_base()) is null or
   (id=(select rag.bound_base()) and is_active and audience='customer'));

-- Revoke and issue a new binding instead of changing an in-flight key's scope.
create function rag.pin_binding() returns trigger
language plpgsql set search_path='' as $$
begin
 if old.base_id is distinct from new.base_id or
    (old.base_id is not null and
     (old.tenant_id,old.admin,old.user_id,old.digest) is distinct from
     (new.tenant_id,new.admin,new.user_id,new.digest)) then
    raise exception 'Issue a new credential to change scope';
 end if;
 return new;
end $$;
revoke all on function rag.pin_binding() from public,anon,authenticated,service_role;
create trigger pin_binding before update on rag.credentials
 for each row execute function rag.pin_binding();
