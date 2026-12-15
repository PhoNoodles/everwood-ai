-- Default tenant budgets are inserted lazily by reserve_usage.
create table rag.limits (
 tenant_id uuid primary key references public.tenants,
 api_rpm int not null default 120 check(api_rpm>0),
 api_daily int not null default 5000 check(api_daily>0),
 api_concurrent int not null default 8 check(api_concurrent>0),
 job_rpm int not null default 60 check(job_rpm>0),
 job_daily int not null default 5000 check(job_daily>0),
 job_concurrent int not null default 2 check(job_concurrent>0),
 inference_rpm int not null default 120 check(inference_rpm>0),
 inference_daily int not null default 5000 check(inference_daily>0),
 inference_concurrent int not null default 6 check(inference_concurrent>0)
);
create table rag.provider_limits(
 provider text primary key, rpm int not null check(rpm>0),
 capacity int not null check(capacity>0),
 worker_rpm int not null check(worker_rpm between 0 and rpm),
 worker_capacity int not null check(worker_capacity between 0 and capacity),
 blocked_until timestamptz
);
insert into rag.provider_limits values
 ('gemini',12,5,4,2,null),('groq',8,4,0,0,null),('ollama',600,16,300,8,null);
create table rag.usage_events(
 id uuid primary key default gen_random_uuid(),
 tenant_id uuid not null references public.tenants,
 kind text not null check(kind in ('api','job','inference')),
 operation text not null check(operation in
 ('chat','search','manage','upload','direct','ingest','backfill',
 'embed_query','embed_documents','generate','migration')),
 provider text references rag.provider_limits, model text,
 background boolean not null, retry boolean not null,
 started timestamptz not null, expires timestamptz not null, finished timestamptz,
 outcome text not null check(outcome in ('running','ok','failed','limited','throttled')),
 input_tokens bigint check(input_tokens>=0), output_tokens bigint check(output_tokens>=0),
 check((kind='inference')=(provider is not null and model is not null))
);
create index on rag.usage_events(tenant_id,kind,started desc);
create index on rag.usage_events(provider,started desc) where provider is not null;
alter table rag.usage_events enable row level security;
alter table rag.provider_limits enable row level security;
alter table rag.limits enable row level security;
revoke all on rag.usage_events,rag.provider_limits,rag.limits
 from public,anon,authenticated,service_role;
grant select on rag.usage_events,rag.limits to everwood_api;
create policy read_usage on rag.usage_events for select to everwood_api
 using (tenant_id=rag.scope(true));
create policy read_limits on rag.limits for select to everwood_api
 using (tenant_id=rag.scope(true));

create function rag.reserve_usage(t uuid,op text,p text,m text,retried boolean)
returns table(ticket uuid,wait_seconds int,reason text)
language plpgsql security definer set search_path='' as $$
declare
 bg boolean:=session_user='everwood_worker';
 category text:=case when p is not null then 'inference'
                     when bg then 'job' else 'api' end;
 lim rag.limits%rowtype;
 shared rag.provider_limits%rowtype;
 stamp timestamptz;
 midnight timestamptz;
 per_min int; per_day int; simultaneous int;
 recent int; daily int; inflight int; workers int; active_workers int;
begin
 if not bg and (session_user<>'everwood_api' or t is distinct from rag.scope()) then
   raise insufficient_privilege;
 end if;
 if p is not null then
   select * into strict shared from rag.provider_limits where provider=p for update;
 end if;
 insert into rag.limits(tenant_id) values(t) on conflict do nothing;
 select * into strict lim from rag.limits where tenant_id=t for update;
 stamp:=clock_timestamp();
 midnight:=date_trunc('day',stamp,'UTC');
 if category='api' then
   per_min:=lim.api_rpm; per_day:=lim.api_daily; simultaneous:=lim.api_concurrent;
 elsif category='job' then
   per_min:=lim.job_rpm; per_day:=lim.job_daily; simultaneous:=lim.job_concurrent;
 else
   per_min:=lim.inference_rpm; per_day:=lim.inference_daily;
   simultaneous:=lim.inference_concurrent;
 end if;
 select count(*) filter(where started>stamp-interval '60 seconds'),
        count(*) filter(where started>=midnight),
        count(*) filter(where outcome='running' and expires>stamp)
 into recent,daily,inflight from rag.usage_events
 where tenant_id=t and kind=category and outcome<>'limited'
 and started>=least(midnight,stamp-interval '4 minutes');
 wait_seconds:=0;
 if daily>=per_day then
   wait_seconds:=ceil(extract(epoch from midnight+interval '24 hours'-stamp));
   reason:='daily';
 elsif recent>=per_min then wait_seconds:=60; reason:='rate';
 elsif inflight>=simultaneous then wait_seconds:=1; reason:='capacity';
 end if;
 if p is not null and wait_seconds=0 then
   select count(*) filter(where started>stamp-interval '60 seconds'),
          count(*) filter(where outcome='running' and expires>stamp),
          count(*) filter(where background and started>stamp-interval '60 seconds'),
          count(*) filter(where background and outcome='running' and expires>stamp)
   into recent,inflight,workers,active_workers from rag.usage_events
   where provider=p and outcome<>'limited' and started>=stamp-interval '4 minutes';
   if shared.blocked_until>stamp then
     wait_seconds:=ceil(extract(epoch from shared.blocked_until-stamp));
     reason:='provider';
   elsif recent>=shared.rpm or (bg and workers>=shared.worker_rpm) then
     wait_seconds:=60; reason:='provider';
   elsif inflight>=shared.capacity or (bg and active_workers>=shared.worker_capacity) then
     wait_seconds:=1; reason:='provider';
   end if;
 end if;
 insert into rag.usage_events(tenant_id,kind,operation,provider,model,background,
   retry,started,expires,finished,outcome)
 values(t,category,op,p,m,bg,retried,stamp,stamp+interval '4 minutes',
   case when wait_seconds>0 then stamp end,
   case when wait_seconds>0 then 'limited' else 'running' end)
 returning id into ticket;
 return next;
end $$;

create function rag.end_usage(t uuid,reservation uuid,result text,
 tokens_in bigint,tokens_out bigint,cooldown int)
returns void language plpgsql security definer set search_path='' as $$
declare source text;
begin
 if session_user<>'everwood_worker' and
    (session_user<>'everwood_api' or t is distinct from rag.scope()) then
    raise insufficient_privilege;
 end if;
 update rag.usage_events set finished=clock_timestamp(),outcome=result,
     input_tokens=tokens_in,output_tokens=tokens_out
 where id=reservation and tenant_id=t and outcome='running'
 and background=(session_user='everwood_worker')
 and result in ('ok','failed','throttled') returning provider into source;
 if source is not null and cooldown>0 then
   update rag.provider_limits set blocked_until=greatest(blocked_until,
     clock_timestamp()+make_interval(secs=>least(cooldown,86400)))
   where provider=source;
 end if;
end $$;
revoke all on function rag.reserve_usage(uuid,text,text,text,boolean),
 rag.end_usage(uuid,uuid,text,bigint,bigint,int) from public,anon,authenticated,service_role;
grant execute on function rag.reserve_usage(uuid,text,text,text,boolean),
 rag.end_usage(uuid,uuid,text,bigint,bigint,int) to everwood_api,everwood_worker;
