-- Phase 1 records a request/fence and evidence still needed. It grants no authority
-- to remove an account, delete objects, or mark a writer or provider generation settled.
begin;

-- Fail rather than reuse a pre-existing or privileged role. Do not grant membership
-- to API roles. The two fixed-SQL functions below are its only execution surface.
create role peso_deletion_phase1 nologin nosuperuser nocreatedb nocreaterole
  noinherit noreplication nobypassrls;
grant usage on schema public to peso_deletion_phase1;
grant execute on function public.begin_private_media_owner_deletion(uuid) to peso_deletion_phase1;
grant select(user_id,deleting_at), insert(user_id), update(deleting_at)
  on public.private_media_owners to peso_deletion_phase1;
grant select(user_id,revoked_at), update(revoked_at)
  on public.private_media_grants to peso_deletion_phase1;
create policy deletion_phase1_owner_read on public.private_media_owners
  for select to peso_deletion_phase1 using (true);
create policy deletion_phase1_owner_insert on public.private_media_owners
  for insert to peso_deletion_phase1 with check (deleting_at is null);
create policy deletion_phase1_owner_fence on public.private_media_owners
  for update to peso_deletion_phase1 using (true) with check (deleting_at is not null);
create policy deletion_phase1_grant_read on public.private_media_grants
  for select to peso_deletion_phase1 using (true);
create policy deletion_phase1_grant_revoke on public.private_media_grants
  for update to peso_deletion_phase1 using (revoked_at is null) with check (revoked_at is not null);

-- The raw token, identity details and media bytes are never stored here. The
-- receipt itself is a durable pending-work record. The fence is not a settlement.
create table public.account_deletion_receipts (
  receipt_id uuid primary key default pg_catalog.gen_random_uuid(),
  user_id uuid not null unique references public.private_media_owners(user_id),
  request_id uuid not null unique check(request_id <> '00000000-0000-0000-0000-000000000000'::uuid),
  status_verifier text not null unique check(status_verifier ~ '^[0-9a-f]{64}$'),
  fenced_at timestamptz not null check(pg_catalog.isfinite(fenced_at)),
  accepted_at timestamptz not null default pg_catalog.clock_timestamp()
);

-- Ledger/attempt is an application identity, NOT a provider generation! Existing
-- writer evidence is never modified. This is a snapshot of the three *known*
-- ledgers, not a completeness claim about legacy/direct paths or active storage.
create table public.account_deletion_manifest (
  receipt_id uuid not null references public.account_deletion_receipts(receipt_id),
  ledger text not null check(ledger in ('source','generated','avatar')),
  attempt_id uuid not null,
  purpose text not null,
  provider text not null,
  bucket text not null,
  storage_path text not null,
  primary key(receipt_id,ledger,attempt_id)
);

-- Append-only nonterminal observations (set union). They cannot claim
-- quiescence, erase bytes, demote unknown work to harmless orphan, or complete a
-- receipt. A later reconciler must verify separate identity-bound evidence first.
create table public.account_deletion_observations (
  receipt_id uuid not null,
  ledger text not null,
  attempt_id uuid not null,
  kind text not null check(kind in
    ('writer_unverified','access_unverified','delete_inconclusive','provider_uncertain')),
  recorded_at timestamptz not null default pg_catalog.clock_timestamp(),
  primary key(receipt_id,ledger,attempt_id,kind),
  foreign key(receipt_id,ledger,attempt_id) references public.account_deletion_manifest(receipt_id,ledger,attempt_id)
);

alter table public.account_deletion_receipts enable row level security;
alter table public.account_deletion_manifest enable row level security;
alter table public.account_deletion_observations enable row level security;
revoke all on public.account_deletion_receipts, public.account_deletion_manifest,
  public.account_deletion_observations from public,anon,authenticated,service_role;
grant select on public.account_deletion_receipts, public.account_deletion_manifest,
  public.account_deletion_observations to service_role,peso_deletion_phase1;
grant insert(user_id,request_id,status_verifier,fenced_at) on public.account_deletion_receipts to peso_deletion_phase1;
grant insert(receipt_id,ledger,attempt_id,purpose,provider,bucket,storage_path)
  on public.account_deletion_manifest to peso_deletion_phase1;
grant insert(receipt_id,ledger,attempt_id,kind) on public.account_deletion_observations to peso_deletion_phase1;
create policy deletion_phase1_receipt_read on public.account_deletion_receipts
  for select to service_role,peso_deletion_phase1 using (true);
create policy deletion_phase1_manifest_read on public.account_deletion_manifest
  for select to service_role,peso_deletion_phase1 using (true);
create policy deletion_phase1_observation_read on public.account_deletion_observations
  for select to service_role,peso_deletion_phase1 using (true);
create policy deletion_phase1_receipt_insert on public.account_deletion_receipts
  for insert to peso_deletion_phase1 with check (true);
create policy deletion_phase1_manifest_insert on public.account_deletion_manifest
  for insert to peso_deletion_phase1 with check (true);
create policy deletion_phase1_observation_insert on public.account_deletion_observations
  for insert to peso_deletion_phase1 with check (true);

grant select(user_id,attempt_id,provider,bucket,storage_path) on public.private_media_write_attempts,
  public.private_media_avatar_writes to peso_deletion_phase1;
grant select(user_id,attempt_id,purpose,provider,bucket,storage_path)
  on public.private_media_generated_writes to peso_deletion_phase1;
create policy deletion_phase1_source_read on public.private_media_write_attempts
  for select to peso_deletion_phase1 using (true);
create policy deletion_phase1_generated_read on public.private_media_generated_writes
  for select to peso_deletion_phase1 using (true);
create policy deletion_phase1_avatar_read on public.private_media_avatar_writes
  for select to peso_deletion_phase1 using (true);

create function public.accept_account_deletion(p_user_id uuid,p_request_id uuid,p_status_verifier text)
returns table(receipt_id uuid,replayed boolean)
language plpgsql volatile security definer set search_path = '' set lock_timeout = '2s'
as $$
declare
  v_fenced timestamptz;
  v_receipt public.account_deletion_receipts%rowtype;
begin
  -- A waiting owner lock cannot refresh a REPEATABLE READ / SERIALIZABLE
  -- snapshot of a writer that merely locked (did not update) the owner row.
  if pg_catalog.current_setting('transaction_isolation') <> 'read committed' then
    raise exception 'A fresh read-committed transaction is required.' using errcode='25000';
  end if;
  if p_user_id is null or p_request_id is null or p_status_verifier is null
     or p_user_id='00000000-0000-0000-0000-000000000000'::uuid
     or p_request_id='00000000-0000-0000-0000-000000000000'::uuid
     or p_status_verifier !~ '^[0-9a-f]{64}$' then
    raise exception 'Invalid deletion request.' using errcode='22023';
  end if;
  -- The existing fence locks the owner, serializes grants and new tracked
  -- writers, and survives Auth deletion. No network operation in this txn.
  select b.deleting_at into strict v_fenced from public.begin_private_media_owner_deletion(p_user_id) b;
  select r.* into v_receipt from public.account_deletion_receipts r where r.user_id=p_user_id;
  if found then
    if v_receipt.request_id is distinct from p_request_id
       or v_receipt.status_verifier is distinct from p_status_verifier then
      raise exception 'Deletion request conflicts with an existing request.' using errcode='22023';
    end if;
    return query select v_receipt.receipt_id,true;
    return;
  end if;

  begin
    insert into public.account_deletion_receipts(user_id,request_id,status_verifier,fenced_at)
      values(p_user_id,p_request_id,p_status_verifier,v_fenced) returning * into v_receipt;
  exception when unique_violation then
    raise exception 'Deletion request conflicts with an existing request.' using errcode='22023';
  end;

  -- A new statement snapshot after the fence sees admitted attempts committed
  -- before the waiter obtained the lock. Identity fields are immutable; do not
  -- lock ledger rows (late provider observations are allowed and are NOT proof).
  insert into public.account_deletion_manifest(receipt_id,ledger,attempt_id,purpose,provider,bucket,storage_path)
    select v_receipt.receipt_id,s.ledger,s.attempt_id,s.purpose,s.provider,s.bucket,s.storage_path
    from (
      select 'source'::text ledger,a.attempt_id,'source'::text purpose,a.provider,a.bucket,a.storage_path
        from public.private_media_write_attempts a where a.user_id=p_user_id
      union all
      select 'generated',g.attempt_id,g.purpose,g.provider,g.bucket,g.storage_path
        from public.private_media_generated_writes g where g.user_id=p_user_id
      union all
      select 'avatar',a.attempt_id,'avatar',a.provider,a.bucket,a.storage_path
        from public.private_media_avatar_writes a where a.user_id=p_user_id
    ) s order by s.ledger,s.attempt_id;
  return query select v_receipt.receipt_id,false;
end;
$$;

create function public.record_account_deletion_observation(
  p_user_id uuid,p_receipt_id uuid,p_ledger text,p_attempt_id uuid,p_kind text)
returns void language plpgsql volatile security definer set search_path = '' set lock_timeout = '2s'
as $$
begin
  -- No acceptance path and no new admissions: receipt and manifest are
  -- immutable, so a scoped append does not need to reacquire the owner fence.
  if p_kind is null or p_kind not in ('writer_unverified','access_unverified','delete_inconclusive','provider_uncertain')
     or not exists (
      select 1 from public.account_deletion_receipts r join public.account_deletion_manifest m using(receipt_id)
      where r.user_id=p_user_id and m.receipt_id=p_receipt_id and m.ledger=p_ledger and m.attempt_id=p_attempt_id
    ) then
    raise exception 'Invalid unresolved observation.' using errcode='22023';
  end if;
  insert into public.account_deletion_observations(receipt_id,ledger,attempt_id,kind)
    values(p_receipt_id,p_ledger,p_attempt_id,p_kind) on conflict do nothing;
end;
$$;

-- Hand off after creation so the functions NEVER execute as migration owner.
-- All transactional grants below are revoked before the first caller can see them.
-- PostgreSQL 17 requires SET permission for a non-superuser ownership transfer.
grant peso_deletion_phase1 to current_user with inherit true, set true;
grant create on schema public to peso_deletion_phase1;
alter function public.accept_account_deletion(uuid,uuid,text) owner to peso_deletion_phase1;
alter function public.record_account_deletion_observation(uuid,uuid,text,uuid,text) owner to peso_deletion_phase1;
revoke create on schema public from peso_deletion_phase1;
revoke all on function public.accept_account_deletion(uuid,uuid,text),
  public.record_account_deletion_observation(uuid,uuid,text,uuid,text) from public,anon,authenticated,service_role;
grant execute on function public.accept_account_deletion(uuid,uuid,text),
  public.record_account_deletion_observation(uuid,uuid,text,uuid,text) to service_role;

revoke peso_deletion_phase1 from current_user;
commit;
