-- LOCAL REVIEW CANDIDATE. Outside supabase/migrations; NOT authorized for hosted apply.
-- Run only after supabase/candidates/20261223000100_account_deletion_phase_one.sql
-- in a disposable PG17 database. Verify existing write-attempt UPDATE triggers allow
-- setting (settled_at, settlement_kind, provider_receipt_ref) before promoting to
-- supabase/migrations/ and updating config/web-mvp-migrations.json pins.
begin;
set local lock_timeout = '2s';

-- Option B reconciliation queue for accounts permanently fenced by
-- begin_private_media_owner_deletion(uuid) whose Storage sweep could not be
-- conclusively settled (e.g., partial bucket error or provider crash-window orphan).
create table public.account_deletion_reconciliation_queue (
  reconciliation_id uuid primary key default pg_catalog.gen_random_uuid(),
  receipt_id uuid references public.account_deletion_receipts(receipt_id),
  user_id uuid not null references public.private_media_owners(user_id),
  bucket text not null check (bucket in ('videos', 'profile-avatars', 'saved-lift-exports')),
  status text not null default 'pending_orphan_reconciliation'
    check (status in ('pending_orphan_reconciliation', 'reconciled', 'manual_review')),
  attempt_count integer not null default 0 check (attempt_count >= 0),
  last_error_code text check (last_error_code is null or pg_catalog.length(last_error_code) between 1 and 120),
  provider_receipt_ref text check (provider_receipt_ref is null or pg_catalog.length(provider_receipt_ref) between 1 and 300),
  created_at timestamptz not null default pg_catalog.clock_timestamp(),
  updated_at timestamptz not null default pg_catalog.clock_timestamp(),
  reconciled_at timestamptz,
  unique (user_id, bucket),
  check (
    (status = 'reconciled' and reconciled_at is not null and pg_catalog.isfinite(reconciled_at))
    or (status <> 'reconciled' and reconciled_at is null)
  )
);

create index account_deletion_reconciliation_status_idx
  on public.account_deletion_reconciliation_queue(status, updated_at);

alter table public.account_deletion_reconciliation_queue enable row level security;
revoke all on public.account_deletion_reconciliation_queue
  from public, anon, authenticated, service_role;
grant select, insert (receipt_id, user_id, bucket, status, last_error_code),
  update (status, attempt_count, last_error_code, provider_receipt_ref, updated_at, reconciled_at)
  on public.account_deletion_reconciliation_queue to service_role;

create policy account_deletion_reconciliation_service_read
  on public.account_deletion_reconciliation_queue
  for select to service_role using (true);
create policy account_deletion_reconciliation_service_insert
  on public.account_deletion_reconciliation_queue
  for insert to service_role with check (status = 'pending_orphan_reconciliation');
create policy account_deletion_reconciliation_service_update
  on public.account_deletion_reconciliation_queue
  for update to service_role using (true) with check (true);

-- Nullable settlement columns on the three immutable write-attempt ledgers.
-- Existing rows stay NULL (unsettled) until reconciled with verified evidence.
alter table public.private_media_write_attempts
  add column settled_at timestamptz,
  add column settlement_kind text,
  add column provider_receipt_ref text,
  add constraint private_media_write_attempts_settlement_check check (
    (settled_at is null and settlement_kind is null and provider_receipt_ref is null)
    or (
      settled_at is not null
      and pg_catalog.isfinite(settled_at)
      and settlement_kind in ('deleted_verified', 'orphan_reconciled', 'manual_disposition')
      and provider_receipt_ref is not null
      and pg_catalog.btrim(provider_receipt_ref) <> ''
      and pg_catalog.length(provider_receipt_ref) <= 300
    )
  );

alter table public.private_media_generated_writes
  add column settled_at timestamptz,
  add column settlement_kind text,
  add column provider_receipt_ref text,
  add constraint private_media_generated_writes_settlement_check check (
    (settled_at is null and settlement_kind is null and provider_receipt_ref is null)
    or (
      settled_at is not null
      and pg_catalog.isfinite(settled_at)
      and settlement_kind in ('deleted_verified', 'orphan_reconciled', 'manual_disposition')
      and provider_receipt_ref is not null
      and pg_catalog.btrim(provider_receipt_ref) <> ''
      and pg_catalog.length(provider_receipt_ref) <= 300
    )
  );

alter table public.private_media_avatar_writes
  add column settled_at timestamptz,
  add column settlement_kind text,
  add column provider_receipt_ref text,
  add constraint private_media_avatar_writes_settlement_check check (
    (settled_at is null and settlement_kind is null and provider_receipt_ref is null)
    or (
      settled_at is not null
      and pg_catalog.isfinite(settled_at)
      and settlement_kind in ('deleted_verified', 'orphan_reconciled', 'manual_disposition')
      and provider_receipt_ref is not null
      and pg_catalog.btrim(provider_receipt_ref) <> ''
      and pg_catalog.length(provider_receipt_ref) <= 300
    )
  );

create function public.enqueue_account_deletion_reconciliation(
  p_user_id uuid,
  p_bucket text,
  p_receipt_id uuid default null,
  p_error_code text default null
)
returns uuid
language plpgsql volatile security invoker set search_path = ''
as $$
declare
  v_id uuid;
begin
  if p_user_id is null or p_user_id = '00000000-0000-0000-0000-000000000000'::uuid then
    raise exception 'A nonzero owner is required.' using errcode = '22023';
  end if;
  if p_bucket is null or p_bucket not in ('videos', 'profile-avatars', 'saved-lift-exports') then
    raise exception 'Unsupported bucket for account deletion reconciliation.' using errcode = '22023';
  end if;
  if not exists (
    select 1 from public.private_media_owners o
    where o.user_id = p_user_id and o.deleting_at is not null
  ) then
    raise exception 'Owner must be permanently fenced before reconciliation.' using errcode = '55000';
  end if;

  insert into public.account_deletion_reconciliation_queue (
    receipt_id, user_id, bucket, status, last_error_code
  )
  values (
    p_receipt_id, p_user_id, p_bucket, 'pending_orphan_reconciliation',
    case when p_error_code is null then null else pg_catalog.left(p_error_code, 120) end
  )
  on conflict (user_id, bucket) do update set
    last_error_code = coalesce(excluded.last_error_code, public.account_deletion_reconciliation_queue.last_error_code),
    updated_at = pg_catalog.clock_timestamp()
  returning reconciliation_id into v_id;

  return v_id;
end;
$$;

revoke all on function public.enqueue_account_deletion_reconciliation(uuid, text, uuid, text)
  from public, anon, authenticated;
grant execute on function public.enqueue_account_deletion_reconciliation(uuid, text, uuid, text)
  to service_role;

commit;
