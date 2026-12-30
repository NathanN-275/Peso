-- DISPOSABLE PG17 TEST FIXTURE ONLY, outside the 52 reviewed active migrations.
-- Run only after the phase-one candidate. There is no Auth or provider action.
begin;
create role peso_deletion_phase3 nologin nosuperuser nocreatedb nocreaterole noinherit noreplication nobypassrls;
create role peso_deletion_adapter_caller nologin nosuperuser nocreatedb nocreaterole noinherit noreplication nobypassrls;
create schema peso_deletion_fixture;
revoke all on schema peso_deletion_fixture from public,anon,authenticated,service_role;
grant usage on schema peso_deletion_fixture to peso_deletion_phase3,peso_deletion_adapter_caller;
grant usage on schema public to peso_deletion_phase3;

create table peso_deletion_fixture.preparations (
  request_id uuid primary key check(request_id <> '00000000-0000-0000-0000-000000000000'::uuid),
  user_id uuid not null check(user_id <> '00000000-0000-0000-0000-000000000000'::uuid),
  status_verifier text not null unique check(status_verifier ~ '^[0-9a-f]{64}$'),
  issued_at timestamptz not null check(pg_catalog.isfinite(issued_at))
);
alter table peso_deletion_fixture.preparations enable row level security;
revoke all on peso_deletion_fixture.preparations from public,anon,authenticated,service_role,peso_deletion_adapter_caller;
grant select,insert(user_id,request_id,status_verifier,issued_at) on peso_deletion_fixture.preparations to peso_deletion_phase3;
create policy phase3_prepare_read on peso_deletion_fixture.preparations for select to peso_deletion_phase3 using (true);
create policy phase3_prepare_insert on peso_deletion_fixture.preparations for insert to peso_deletion_phase3 with check (true);

grant select(user_id,request_id,status_verifier,receipt_id,accepted_at)
  on public.account_deletion_receipts to peso_deletion_phase3;
create policy phase3_receipt_read on public.account_deletion_receipts for select to peso_deletion_phase3 using (true);
grant execute on function public.accept_account_deletion(uuid,uuid,text) to peso_deletion_phase3;

create function peso_deletion_fixture.prepare_binding(
  p_user uuid,p_request uuid,p_verifier text,p_issued timestamptz)
returns void language plpgsql volatile security definer set search_path='' set lock_timeout='2s' as $$
declare v_now timestamptz := pg_catalog.clock_timestamp();
begin
  -- Reject malformed parameters before an INSERT constraint can echo its failing row.
  if p_user is null or p_user='00000000-0000-0000-0000-000000000000'::uuid
      or p_request is null or p_request='00000000-0000-0000-0000-000000000000'::uuid
      or p_verifier is null or p_verifier !~ '^[0-9a-f]{64}$'
      or p_issued is null or not pg_catalog.isfinite(p_issued) or p_issued>v_now
      or p_issued<=v_now-interval '5 minutes' then
    raise exception 'Preparation unavailable.' using errcode='22023';
  end if;
  insert into peso_deletion_fixture.preparations(user_id,request_id,status_verifier,issued_at)
    values(p_user,p_request,p_verifier,p_issued) on conflict do nothing;
  if not exists(select 1 from peso_deletion_fixture.preparations b where
       b.user_id=p_user and b.request_id=p_request and b.status_verifier=p_verifier and b.issued_at=p_issued) then
    raise exception 'Preparation unavailable.' using errcode='22023';
  end if;
end; $$;

create function peso_deletion_fixture.read_binding(p_verifier text)
returns table(user_id uuid,request_id uuid,status_verifier text,issued_at timestamptz)
language sql volatile security definer set search_path='' as $$
  select b.user_id,b.request_id,b.status_verifier,b.issued_at from peso_deletion_fixture.preparations b
  where b.status_verifier=p_verifier and b.issued_at<=pg_catalog.clock_timestamp()
    and b.issued_at>pg_catalog.clock_timestamp()-interval '24 hours';
$$;

create function peso_deletion_fixture.read_receipt(p_verifier text)
returns table(user_id uuid,request_id uuid,status_verifier text,receipt_id uuid,accepted_at timestamptz)
language sql volatile security definer set search_path='' as $$
  select r.user_id,r.request_id,r.status_verifier,r.receipt_id,r.accepted_at
    from peso_deletion_fixture.read_binding(p_verifier) b join public.account_deletion_receipts r
      on r.user_id=b.user_id and r.request_id=b.request_id and r.status_verifier=b.status_verifier
    where r.accepted_at>=b.issued_at and r.accepted_at<b.issued_at+interval '10 minutes'
      and r.accepted_at<=pg_catalog.clock_timestamp();
$$;

create function peso_deletion_fixture.accept_binding(p_user uuid,p_request uuid,p_verifier text,p_not_after timestamptz)
returns uuid language plpgsql volatile security definer set search_path='' set lock_timeout='2s' as $$
declare v_issued timestamptz; v_id uuid; v_now timestamptz; v_limit timestamptz;
begin
  if pg_catalog.current_setting('transaction_isolation') <> 'read committed' then
    raise exception 'Fresh transaction required.' using errcode='25000';
  end if;
  if p_not_after is null or not pg_catalog.isfinite(p_not_after)
      or p_not_after > pg_catalog.clock_timestamp() + interval '5 minutes' then
    raise exception 'Invalid authorization deadline.' using errcode='22023';
  end if;
  select b.issued_at into v_issued from peso_deletion_fixture.read_binding(p_verifier) b
    where b.user_id=p_user and b.request_id=p_request;
  if not found then raise exception 'Invalid preparation.' using errcode='22023'; end if;

  -- Exact, verified, independently committed receipt can be recovered even if
  -- confirmation has expired. This path performs SELECT only; another owner's or
  -- preparation's receipt never qualifies. The status capability still expires.
  select r.receipt_id into v_id from peso_deletion_fixture.read_receipt(p_verifier) r
    where r.user_id=p_user and r.request_id=p_request;
  if found then return v_id; end if;
  v_now := pg_catalog.clock_timestamp();
  v_limit := least(p_not_after,v_issued + interval '10 minutes');
  if v_now >= v_limit then raise exception 'Confirmation expired.' using errcode='22023'; end if;

  -- The Phase 1 function waits for/locks the owner, revokes grants, inserts the
  -- receipt and snapshots ledgers. NO subtransaction commits these writes.
  select a.receipt_id into strict v_id from public.accept_account_deletion(p_user,p_request,p_verifier) a;
  -- A raw phase-one replay alone is not sufficient: an inconsistent or
  -- out-of-window receipt remains unavailable at the adapter boundary.
  if not exists(select 1 from peso_deletion_fixture.read_receipt(p_verifier) r
      where r.user_id=p_user and r.request_id=p_request and r.receipt_id=v_id) then
    raise exception 'Receipt unavailable.' using errcode='22023';
  end if;
  -- Critical: wall clock, after the owner wait, manifest and uniqueness waits,
  -- not transaction_timestamp()/now(). Exception rolls back fence + receipt.
  if pg_catalog.clock_timestamp() >= v_limit then
    raise exception 'Confirmation expired.' using errcode='22023';
  end if;
  return v_id;
end; $$;

grant create on schema peso_deletion_fixture to peso_deletion_phase3;
alter function peso_deletion_fixture.prepare_binding(uuid,uuid,text,timestamptz) owner to peso_deletion_phase3;
alter function peso_deletion_fixture.read_binding(text) owner to peso_deletion_phase3;
alter function peso_deletion_fixture.read_receipt(text) owner to peso_deletion_phase3;
alter function peso_deletion_fixture.accept_binding(uuid,uuid,text,timestamptz) owner to peso_deletion_phase3;
revoke create on schema peso_deletion_fixture from peso_deletion_phase3;
revoke all on all functions in schema peso_deletion_fixture from public,anon,authenticated,service_role,peso_deletion_adapter_caller;
grant execute on function peso_deletion_fixture.prepare_binding(uuid,uuid,text,timestamptz),
  peso_deletion_fixture.read_binding(text),peso_deletion_fixture.read_receipt(text),
  peso_deletion_fixture.accept_binding(uuid,uuid,text,timestamptz) to peso_deletion_adapter_caller;
commit;
