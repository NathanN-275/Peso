-- Disposable synthetic PostgreSQL fixture only. Never promote or call against a hosted DB.
-- No real provider/worker credentials, external requests, Auth changes or receipt finalizer.
begin;
create schema peso_reconcile_fixture;
create role peso_reconcile_engine nologin noinherit nosuperuser nocreatedb nocreaterole noreplication nobypassrls;
create role peso_reconcile_caller nologin noinherit nosuperuser nocreatedb nocreaterole noreplication nobypassrls;
create role peso_reconcile_witness nologin noinherit nosuperuser nocreatedb nocreaterole noreplication nobypassrls;
revoke all on schema peso_reconcile_fixture from public,anon,authenticated,service_role;
grant usage on schema peso_reconcile_fixture to peso_reconcile_engine,peso_reconcile_caller,peso_reconcile_witness;
grant usage on schema public to peso_reconcile_engine;
grant select(receipt_id,user_id) on public.account_deletion_receipts to peso_reconcile_engine;
grant select(receipt_id,ledger,attempt_id,purpose,provider,bucket,storage_path)
  on public.account_deletion_manifest to peso_reconcile_engine;
create policy fixture_reconcile_receipt on public.account_deletion_receipts
  for select to peso_reconcile_engine using (true);
create policy fixture_reconcile_manifest on public.account_deletion_manifest
  for select to peso_reconcile_engine using (true);

create table peso_reconcile_fixture.items (
  item_id uuid primary key default pg_catalog.gen_random_uuid(), -- also the stable fake operation ID
  owner_id uuid not null, receipt_id uuid not null, ledger text not null, attempt_id uuid not null,
  provider text not null, bucket text not null, storage_path text not null, purpose text not null,
  unique(receipt_id,ledger,attempt_id),
  foreign key(receipt_id,ledger,attempt_id) references public.account_deletion_manifest(receipt_id,ledger,attempt_id),
  -- Only the independent fixture witness may bind this once; attempt UUID is NOT an object version.
  object_version text,
  epoch bigint not null default 0, worker_id uuid, lease_until timestamptz, claimed_at timestamptz,
  dispatched_at timestamptz, probe_id uuid, probe_epoch bigint, probe_after bigint, available_at timestamptz not null default pg_catalog.clock_timestamp(),
  state text not null default 'unresolved' check(state in ('unresolved','provider_followup_pending','active_removal_verified'))
);
create index reconcile_due on peso_reconcile_fixture.items(available_at,lease_until)
  where state <> 'active_removal_verified';
create index reconcile_owner_fair on peso_reconcile_fixture.items(owner_id,claimed_at desc);
-- Witness records are append-only. All observations are serialized on their immutable item row.
create table peso_reconcile_fixture.evidence (
  event_id bigint generated always as identity primary key,
  item_id uuid not null references peso_reconcile_fixture.items(item_id),
  object_version text not null,
  fact text not null check(fact in (
    'version_bound','writer_quiescent','access_drained','inventory_verified',
    'writer_unverified','access_unverified','inventory_unverified','generation_changed',
    'individual_removed','origin_absent_exact','possible_backing_orphan','response_uncertain','origin_present')),
  probe_epoch bigint, -- positive origin evidence must be obtained by a probe opened in this exact lease
  check ((fact='origin_absent_exact')=(probe_epoch is not null)),
  seen_at timestamptz not null default pg_catalog.clock_timestamp()
);
create index reconcile_item_evidence on peso_reconcile_fixture.evidence(item_id,event_id);
alter table peso_reconcile_fixture.items enable row level security;
alter table peso_reconcile_fixture.evidence enable row level security;
revoke all on all tables in schema peso_reconcile_fixture from public,anon,authenticated,service_role,peso_reconcile_caller,peso_reconcile_witness;
revoke all on all sequences in schema peso_reconcile_fixture from public,anon,authenticated,service_role,peso_reconcile_caller,peso_reconcile_witness;
grant select,insert(owner_id,receipt_id,ledger,attempt_id,provider,bucket,storage_path,purpose),
  update(object_version,epoch,worker_id,lease_until,claimed_at,dispatched_at,probe_id,probe_epoch,probe_after,available_at,state)
  on peso_reconcile_fixture.items to peso_reconcile_engine;
grant select, insert(item_id,object_version,fact,probe_epoch) on peso_reconcile_fixture.evidence to peso_reconcile_engine;
grant usage on all sequences in schema peso_reconcile_fixture to peso_reconcile_engine;
create policy reconcile_item_access on peso_reconcile_fixture.items for all to peso_reconcile_engine using(true) with check(true);
create policy reconcile_witness_read on peso_reconcile_fixture.evidence for select to peso_reconcile_engine using(true);
create policy reconcile_witness_insert on peso_reconcile_fixture.evidence for insert to peso_reconcile_engine with check(true);

create function peso_reconcile_fixture.seed_one() returns boolean language plpgsql volatile security definer
set search_path='' set lock_timeout='2s' as $$
begin
  insert into peso_reconcile_fixture.items(owner_id,receipt_id,ledger,attempt_id,provider,bucket,storage_path,purpose)
    select r.user_id,m.receipt_id,m.ledger,m.attempt_id,m.provider,m.bucket,m.storage_path,m.purpose
    from public.account_deletion_receipts r join public.account_deletion_manifest m using(receipt_id)
    where not exists(select 1 from peso_reconcile_fixture.items i where
      (i.receipt_id,i.ledger,i.attempt_id)=(m.receipt_id,m.ledger,m.attempt_id))
    order by m.receipt_id,m.ledger,m.attempt_id limit 1 on conflict do nothing;
  return found;
end; $$;

create function peso_reconcile_fixture.claim_one(p_worker uuid)
returns table(item_id uuid,owner_id uuid,receipt_id uuid,ledger text,attempt_id uuid,
              provider text,bucket text,storage_path text,object_version text,epoch bigint)
language plpgsql volatile security definer set search_path='' set lock_timeout='2s' as $$
declare pick uuid;
begin
  if p_worker is null or p_worker='00000000-0000-0000-0000-000000000000'::uuid then return; end if;
  select i.item_id into pick from peso_reconcile_fixture.items i
    where i.state<>'active_removal_verified' and i.available_at<=pg_catalog.clock_timestamp()
      and (i.lease_until is null or i.lease_until<=pg_catalog.clock_timestamp())
    order by (select max(j.claimed_at) from peso_reconcile_fixture.items j where j.owner_id=i.owner_id)
      nulls first,i.available_at,i.item_id for update of i skip locked limit 1;
  if not found then return; end if;
  return query update peso_reconcile_fixture.items i set epoch=i.epoch+1,worker_id=p_worker,probe_id=null,probe_epoch=null,probe_after=null,
    claimed_at=pg_catalog.clock_timestamp(),lease_until=pg_catalog.clock_timestamp()+interval '5 seconds'
    where i.item_id=pick returning i.item_id,i.owner_id,i.receipt_id,i.ledger,i.attempt_id,
      i.provider,i.bucket,i.storage_path,i.object_version,i.epoch;
end; $$;

-- Witness is independent of the worker role. It supplies synthetic attestations only, not raw
-- HTTP responses. A future implementation must establish their actual provenance independently.
create function peso_reconcile_fixture.observe(
  p_item uuid,p_owner uuid,p_receipt uuid,p_ledger text,p_attempt uuid,
  p_provider text,p_bucket text,p_path text,p_version text,p_fact text,p_probe uuid default null)
returns boolean language plpgsql volatile security definer set search_path='' set lock_timeout='2s' as $$
declare i peso_reconcile_fixture.items%rowtype;
begin
  select x.* into i from peso_reconcile_fixture.items x where x.item_id=p_item for update;
  if not found or (i.owner_id,i.receipt_id,i.ledger,i.attempt_id,i.provider,i.bucket,i.storage_path)
     is distinct from (p_owner,p_receipt,p_ledger,p_attempt,p_provider,p_bucket,p_path)
     or p_fact is null or p_fact not in ('version_bound','writer_quiescent','access_drained','inventory_verified',
       'writer_unverified','access_unverified','inventory_unverified','generation_changed','individual_removed',
       'origin_absent_exact','possible_backing_orphan','response_uncertain','origin_present')
     or p_version is null or p_version !~ '^[A-Za-z0-9._:-]{1,160}$'
     or p_version=i.attempt_id::text or (i.object_version is not null and i.object_version<>p_version)
     or (i.object_version is null and p_fact<>'version_bound') then return false; end if;
  if p_fact in ('individual_removed','origin_absent_exact','possible_backing_orphan','response_uncertain','origin_present')
     and i.dispatched_at is null then return false; end if;
  if p_fact='origin_absent_exact' then
    -- The independent fake witness must START a new probe under THIS live lease
    -- after the latest individual result. Late prior-lease replies cannot be restamped as fresh.
    if p_probe is null or i.probe_id is distinct from p_probe or i.probe_epoch is distinct from i.epoch
       or i.lease_until is null or i.lease_until<=pg_catalog.clock_timestamp()
       or i.probe_after is distinct from (select max(e.event_id) from peso_reconcile_fixture.evidence e where e.item_id=p_item)
       then return false; end if;
    update peso_reconcile_fixture.items set probe_id=null,probe_after=null,probe_epoch=null where item_id=p_item;
  elsif p_probe is not null then return false; end if;
  if i.object_version is null then
    update peso_reconcile_fixture.items set object_version=p_version where item_id=p_item;
  end if;
  insert into peso_reconcile_fixture.evidence(item_id,object_version,fact,probe_epoch)
    values(p_item,p_version,p_fact,case when p_fact='origin_absent_exact' then i.epoch else null end);
  if p_fact in ('writer_unverified','access_unverified','inventory_unverified','generation_changed',
                'response_uncertain','origin_present','possible_backing_orphan') then
    update peso_reconcile_fixture.items set state='unresolved' where item_id=p_item;
  end if;
  return true;
end; $$;

-- Durable independent prerequisites. Unexpected/traversal keys and unsupported providers never dispatch.
-- A later contradictory quiescence/access/inventory attestation is never auto-overridden in this slice.
create function peso_reconcile_fixture.prereqs(p_item uuid) returns boolean language sql stable
set search_path='' as $$
  select exists(select 1 from peso_reconcile_fixture.items i join peso_reconcile_fixture.evidence e
     on e.item_id=i.item_id and e.object_version=i.object_version
   where i.item_id=p_item and i.provider='supabase' and i.object_version is not null
     and ((i.ledger='source' and i.bucket='videos') or (i.ledger='avatar' and i.bucket='profile-avatars')
       or (i.ledger='generated' and i.bucket=case when i.purpose='archive' then 'saved-lift-exports' else 'videos' end))
     and pg_catalog.length(i.storage_path)<=1024 and pg_catalog.split_part(i.storage_path,'/',1)=i.owner_id::text
     and i.storage_path ~ '^[A-Za-z0-9._-]+(/[A-Za-z0-9._-]+)+$' and i.storage_path !~ '(^|/)[.]{1,2}(/|$)'
   group by i.item_id having count(distinct e.fact) filter(where e.fact in
     ('version_bound','writer_quiescent','access_drained','inventory_verified'))=4
     and count(*) filter(where e.fact in ('writer_unverified','access_unverified','inventory_unverified','generation_changed'))=0);
$$;

create function peso_reconcile_fixture.begin_action(p_item uuid,p_worker uuid,p_epoch bigint)
returns text language plpgsql volatile security definer set search_path='' set lock_timeout='2s' as $$
declare i peso_reconcile_fixture.items%rowtype;
begin
  select x.* into i from peso_reconcile_fixture.items x where x.item_id=p_item for update;
  if not found or p_worker is null or p_epoch is null or i.worker_id is distinct from p_worker
    or i.epoch<>p_epoch or i.lease_until is null or i.lease_until<=pg_catalog.clock_timestamp() then return 'stale'; end if;
  if not peso_reconcile_fixture.prereqs(p_item) then return 'hold'; end if;
  -- Re-read the database clock AFTER evidence checks; it may have expired during that work.
  if i.lease_until<=pg_catalog.clock_timestamp() then return 'stale'; end if;
  if i.dispatched_at is not null then return 'recover'; end if;
  update peso_reconcile_fixture.items set dispatched_at=pg_catalog.clock_timestamp() where item_id=p_item and lease_until>pg_catalog.clock_timestamp();
  if not found then return 'stale'; end if;
  return 'dispatch';
end; $$;

-- Witness opens a fresh conditional read BEFORE issuing its synthetic origin probe.
-- A later individual result, adverse event, lease expiry or replacement invalidates the ticket.
create function peso_reconcile_fixture.start_probe(p_item uuid,p_epoch bigint)
returns uuid language plpgsql volatile security definer set search_path='' set lock_timeout='2s' as $$
declare i peso_reconcile_fixture.items%rowtype; e_id bigint; e_fact text; token uuid;
begin
  select x.* into i from peso_reconcile_fixture.items x where x.item_id=p_item for update;
  if not found or p_epoch is null or i.epoch<>p_epoch or i.dispatched_at is null
     or i.lease_until is null or i.lease_until<=pg_catalog.clock_timestamp() or not peso_reconcile_fixture.prereqs(p_item)
     then return null; end if;
  select e.event_id,e.fact into e_id,e_fact from peso_reconcile_fixture.evidence e
    where e.item_id=p_item and e.object_version=i.object_version
    order by e.event_id desc limit 1;
  if not found or e_fact not in ('individual_removed','possible_backing_orphan','origin_absent_exact') then return null; end if;
  token := pg_catalog.gen_random_uuid();
  update peso_reconcile_fixture.items set probe_id=token,probe_epoch=p_epoch,probe_after=e_id
    where item_id=p_item and lease_until>pg_catalog.clock_timestamp();
  if not found then return null; end if;
  return token;
end; $$;

create function peso_reconcile_fixture.checkpoint(p_item uuid,p_worker uuid,p_epoch bigint)
returns text language plpgsql volatile security definer set search_path='' set lock_timeout='2s' as $$
declare i peso_reconcile_fixture.items%rowtype; outcome text := 'unresolved';
  success_event bigint; orphan_event bigint; absence_event bigint; uncertain_event bigint;
begin
  select x.* into i from peso_reconcile_fixture.items x where x.item_id=p_item for update;
  if not found or p_worker is null or p_epoch is null or i.worker_id is distinct from p_worker
    or i.epoch<>p_epoch or i.lease_until is null or i.lease_until<=pg_catalog.clock_timestamp() then return 'stale'; end if;
  if i.dispatched_at is not null and peso_reconcile_fixture.prereqs(p_item) then
    select coalesce(max(e.event_id) filter(where e.fact='individual_removed'),0),
           coalesce(max(e.event_id) filter(where e.fact='possible_backing_orphan'),0),
           coalesce(max(e.event_id) filter(where e.fact='origin_absent_exact' and e.probe_epoch=i.epoch and e.seen_at>=i.claimed_at
                       and e.seen_at>=pg_catalog.clock_timestamp()-interval '5 seconds'),0),
           coalesce(max(e.event_id) filter(where e.fact in ('response_uncertain','origin_present')),0)
      into success_event,orphan_event,absence_event,uncertain_event
      from peso_reconcile_fixture.evidence e where e.item_id=i.item_id and e.object_version=i.object_version;
    if orphan_event=0 and success_event>uncertain_event and absence_event>success_event then
      outcome := 'active_removal_verified';
    -- Active-store evidence cannot resolve a known possible backing orphan. This prototype
    -- has no physical-disposition witness; never drop this follow-up as verified active work.
    elsif orphan_event>0 and greatest(orphan_event,success_event)>uncertain_event
          and absence_event>greatest(orphan_event,success_event) then
      outcome := 'provider_followup_pending';
    end if;
  end if;
  if i.lease_until<=pg_catalog.clock_timestamp() then return 'stale'; end if;
  update peso_reconcile_fixture.items set state=outcome,worker_id=null,lease_until=null,
    available_at=pg_catalog.clock_timestamp()+case when outcome='provider_followup_pending' then interval '1 day'
      else interval '1 second' * (least(3600,power(2,least(i.epoch,12))::integer)
        + pg_catalog.get_byte(pg_catalog.uuid_send(i.item_id),0)%5) end where item_id=p_item;
  return outcome;
end; $$;

grant create on schema peso_reconcile_fixture to peso_reconcile_engine;
alter function peso_reconcile_fixture.seed_one() owner to peso_reconcile_engine;
alter function peso_reconcile_fixture.claim_one(uuid) owner to peso_reconcile_engine;
alter function peso_reconcile_fixture.observe(uuid,uuid,uuid,text,uuid,text,text,text,text,text,uuid) owner to peso_reconcile_engine;
alter function peso_reconcile_fixture.start_probe(uuid,bigint) owner to peso_reconcile_engine;
alter function peso_reconcile_fixture.prereqs(uuid) owner to peso_reconcile_engine;
alter function peso_reconcile_fixture.begin_action(uuid,uuid,bigint) owner to peso_reconcile_engine;
alter function peso_reconcile_fixture.checkpoint(uuid,uuid,bigint) owner to peso_reconcile_engine;
revoke create on schema peso_reconcile_fixture from peso_reconcile_engine;
revoke all on all functions in schema peso_reconcile_fixture from public,anon,authenticated,service_role,peso_reconcile_caller,peso_reconcile_witness;
grant execute on function peso_reconcile_fixture.seed_one(),peso_reconcile_fixture.claim_one(uuid),
  peso_reconcile_fixture.begin_action(uuid,uuid,bigint),peso_reconcile_fixture.checkpoint(uuid,uuid,bigint)
  to peso_reconcile_caller;
grant execute on function peso_reconcile_fixture.start_probe(uuid,bigint),peso_reconcile_fixture.observe(uuid,uuid,uuid,text,uuid,text,text,text,text,text,uuid)
  to peso_reconcile_witness;
commit;
