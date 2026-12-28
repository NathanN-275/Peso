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

-- The API can disappear after committing the fence and before its first Storage call.
-- Both the direct service RPC and the receipt definer must leave durable work.
grant insert (user_id, bucket) on public.account_deletion_reconciliation_queue to peso_deletion_phase1;
create policy account_deletion_reconciliation_fence_insert
  on public.account_deletion_reconciliation_queue for insert to peso_deletion_phase1
  with check (exists (select 1 from public.private_media_owners o
    where o.user_id = account_deletion_reconciliation_queue.user_id and o.deleting_at is not null));

create function public.queue_fenced_owner_storage()
returns trigger language plpgsql security invoker set search_path = ''
as $$
begin
  insert into public.account_deletion_reconciliation_queue (user_id, bucket)
    values (new.user_id, 'videos'), (new.user_id, 'profile-avatars'), (new.user_id, 'saved-lift-exports');
  return new;
end;
$$;
revoke all on function public.queue_fenced_owner_storage() from public, anon, authenticated;
create trigger queue_fenced_owner_storage after update of deleting_at on public.private_media_owners
  for each row when (old.deleting_at is null and new.deleting_at is not null)
  execute function public.queue_fenced_owner_storage();

-- Replayed fences do not update the owner row.
insert into public.account_deletion_reconciliation_queue (user_id, bucket)
  select o.user_id, b.bucket from public.private_media_owners o
  cross join (values ('videos'), ('profile-avatars'), ('saved-lift-exports')) as b(bucket)
  where o.deleting_at is not null;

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
      and settlement_kind is not null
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
      and settlement_kind is not null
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
      and settlement_kind is not null
      and settlement_kind in ('deleted_verified', 'orphan_reconciled', 'manual_disposition')
      and provider_receipt_ref is not null
      and pg_catalog.btrim(provider_receipt_ref) <> ''
      and pg_catalog.length(provider_receipt_ref) <= 300
    )
  );

-- Column-scoped settlement grants; triggers enforce one-way NULL -> non-NULL transitions.
grant update (settled_at, settlement_kind, provider_receipt_ref)
  on public.private_media_write_attempts to service_role;
grant update (settled_at, settlement_kind, provider_receipt_ref)
  on public.private_media_generated_writes to service_role;
grant update (settled_at, settlement_kind, provider_receipt_ref)
  on public.private_media_avatar_writes to service_role;

-- Update immutable-row guard triggers to allow one-way settlement while keeping
-- all identity/publication columns immutable and forbidding clearing or overwrite.
create or replace function public.guard_private_media_write_attempt()
returns trigger language plpgsql security invoker set search_path=''
as $$
declare v_r public.upload_reservations%rowtype;
begin
  if tg_op='DELETE' then
    raise exception 'External-write evidence must be retained.' using errcode='55000';
  elsif tg_op='INSERT' then
    if new.state<>'dispatching' or new.observed_at is not null or new.video_id is not null
       or new.settled_at is not null or new.settlement_kind is not null or new.provider_receipt_ref is not null
       or not pg_catalog.isfinite(new.created_at) then
      raise exception 'An external write must begin pending.' using errcode='55000';
    end if;
    perform public.assert_active_private_media_owner(new.user_id);
    select r.* into v_r from public.upload_reservations r where r.id=new.reservation_id for update nowait;
    if not found or v_r.user_id is distinct from new.user_id
       or v_r.blob_path is distinct from new.storage_path or v_r.content_type is distinct from new.content_type
       or v_r.state<>'issued' or v_r.video_id is not null
       or v_r.blob_deleted_at is not null or v_r.cleanup_confirmed_at is not null
       or new.size_bytes>v_r.requested_bytes or not pg_catalog.isfinite(v_r.expires_at)
       or v_r.expires_at<=pg_catalog.clock_timestamp()
       or exists(select 1 from public.videos v where v.upload_reservation_id=new.reservation_id
         or v.storage_path=new.storage_path or v.original_storage_path=new.storage_path)
       or exists(select 1 from public.video_deletion_outbox o where new.storage_path=any(o.storage_paths)) then
      raise exception 'Source reservation is unavailable for dispatch.' using errcode='55000';
    end if;
  else
    if (pg_catalog.to_jsonb(new)-array['video_id','state','observed_at','settled_at','settlement_kind','provider_receipt_ref'])
       is distinct from (pg_catalog.to_jsonb(old)-array['video_id','state','observed_at','settled_at','settlement_kind','provider_receipt_ref']) then
      raise exception 'External-write identity is immutable.' using errcode='55000';
    end if;
    if new.video_id is distinct from old.video_id then
      if old.video_id is not null or new.video_id is null or new.state is distinct from old.state
         or new.observed_at is distinct from old.observed_at
         or not exists(select 1 from public.videos v where v.id=new.video_id
           and v.user_id=new.user_id and v.upload_reservation_id=new.reservation_id
           and v.storage_path=new.storage_path) then
        raise exception 'Source video association is immutable and must match publication.' using errcode='55000';
      end if;
    elsif not ((new.state=old.state and new.observed_at is not distinct from old.observed_at)
         or (old.state='dispatching' and new.state='succeeded' and new.observed_at is not null
             and pg_catalog.isfinite(new.observed_at) and new.observed_at>=new.created_at
             and new.observed_at<=pg_catalog.clock_timestamp())) then
      raise exception 'An external write cannot clear or reopen its observed outcome.' using errcode='55000';
    end if;
    if new.settled_at is distinct from old.settled_at
       or new.settlement_kind is distinct from old.settlement_kind
       or new.provider_receipt_ref is distinct from old.provider_receipt_ref then
      if old.settled_at is not null or old.settlement_kind is not null or old.provider_receipt_ref is not null
         or new.settled_at is null or not pg_catalog.isfinite(new.settled_at)
         or new.settled_at<new.created_at or new.settled_at>pg_catalog.clock_timestamp()
         or new.settlement_kind is null
         or new.settlement_kind not in ('deleted_verified','orphan_reconciled','manual_disposition')
         or new.provider_receipt_ref is null or pg_catalog.btrim(new.provider_receipt_ref)='' then
        raise exception 'External-write settlement is one-way and requires verified evidence.' using errcode='55000';
      end if;
    end if;
  end if;
  return new;
end;
$$;

create or replace function public.guard_private_media_generated_write()
returns trigger language plpgsql security invoker set search_path=''
as $$
begin
  if tg_op='DELETE' then
    raise exception 'Generated-write evidence must be retained.' using errcode='55000';
  elsif tg_op='INSERT' then
    if new.state is distinct from 'dispatching' or new.observed_at is not null
       or new.published_at is not null or new.cache_expires_at is not null
       or new.settled_at is not null or new.settlement_kind is not null or new.provider_receipt_ref is not null
       or not pg_catalog.isfinite(new.created_at) then
      raise exception 'A generated write must begin pending.' using errcode='55000';
    end if;
    perform public.assert_private_media_generated_write(new);
    perform public.assert_private_media_generated_capacity(new);
  else
    if (pg_catalog.to_jsonb(new)-array['state','observed_at','published_at','cache_expires_at','settled_at','settlement_kind','provider_receipt_ref'])
       is distinct from (pg_catalog.to_jsonb(old)-array['state','observed_at','published_at','cache_expires_at','settled_at','settlement_kind','provider_receipt_ref']) then
      raise exception 'Generated-write identity is immutable.' using errcode='55000';
    end if;
    if not ((new.state=old.state and new.observed_at is not distinct from old.observed_at)
       or (old.state='dispatching' and new.state='succeeded' and new.observed_at is not null
           and pg_catalog.isfinite(new.observed_at) and new.observed_at>=new.created_at
           and new.observed_at<=pg_catalog.clock_timestamp())) then
      raise exception 'A generated write cannot clear or reopen its observed outcome.' using errcode='55000';
    end if;
    if new.published_at is distinct from old.published_at or new.cache_expires_at is distinct from old.cache_expires_at then
      if old.published_at is not null or old.cache_expires_at is not null
         or old.state is distinct from 'succeeded' or new.state is distinct from old.state
         or new.observed_at is distinct from old.observed_at or new.published_at is null
         or not pg_catalog.isfinite(new.published_at) or new.published_at<new.created_at
         or new.published_at>pg_catalog.clock_timestamp() or new.cache_expires_at is null
         or not pg_catalog.isfinite(new.cache_expires_at) or new.cache_expires_at<=pg_catalog.clock_timestamp() then
        raise exception 'Export publication cannot clear, extend or combine an outcome.' using errcode='55000';
      end if;
      if new.purpose='archive' then
        perform public.assert_private_media_archive_write(new);
      else
        perform public.assert_private_media_export_write(new);
      end if;
    end if;
    if new.settled_at is distinct from old.settled_at
       or new.settlement_kind is distinct from old.settlement_kind
       or new.provider_receipt_ref is distinct from old.provider_receipt_ref then
      if old.settled_at is not null or old.settlement_kind is not null or old.provider_receipt_ref is not null
         or new.settled_at is null or not pg_catalog.isfinite(new.settled_at)
         or new.settled_at<new.created_at or new.settled_at>pg_catalog.clock_timestamp()
         or new.settlement_kind is null
         or new.settlement_kind not in ('deleted_verified','orphan_reconciled','manual_disposition')
         or new.provider_receipt_ref is null or pg_catalog.btrim(new.provider_receipt_ref)='' then
        raise exception 'Generated-write settlement is one-way and requires verified evidence.' using errcode='55000';
      end if;
    end if;
  end if;
  return new;
end;
$$;

create or replace function public.guard_private_media_avatar_write()
returns trigger language plpgsql security invoker set search_path=''
as $$ declare v_capacity public.private_media_generated_writes%rowtype; begin
  if tg_op='DELETE' then raise exception 'Avatar write evidence must be retained.' using errcode='55000'; end if;
  if tg_op='INSERT' then
    if new.state is distinct from 'dispatching' or new.observed_at is not null or new.published_at is not null
       or new.published_username is not null or new.published_display_name is not null
       or new.settled_at is not null or new.settlement_kind is not null or new.provider_receipt_ref is not null
       or not pg_catalog.isfinite(new.created_at) or new.created_at>pg_catalog.clock_timestamp() then
      raise exception 'Avatar writes must begin pending.' using errcode='55000'; end if;
    perform public.assert_private_media_avatar_write(new);
    if not exists(select 1 from public.upload_admission_control c where c.id=1 and c.enabled) then
      raise exception 'New media uploads are paused.' using errcode='P0002'; end if;
    v_capacity.user_id:=new.user_id;v_capacity.size_bytes:=new.size_bytes;
    v_capacity.max_user_bytes:=new.max_user_bytes;v_capacity.max_global_bytes:=new.max_global_bytes;
    perform public.assert_private_media_generated_capacity(v_capacity);
  else
    if (pg_catalog.to_jsonb(new)-array['state','observed_at','published_at','published_username','published_display_name','settled_at','settlement_kind','provider_receipt_ref'])
      is distinct from (pg_catalog.to_jsonb(old)-array['state','observed_at','published_at','published_username','published_display_name','settled_at','settlement_kind','provider_receipt_ref']) then
      raise exception 'Avatar write identity is immutable.' using errcode='55000'; end if;
    if not ((new.state=old.state and new.observed_at is not distinct from old.observed_at)
      or (old.state='dispatching' and new.state='succeeded' and new.observed_at is not null
        and pg_catalog.isfinite(new.observed_at) and new.observed_at>=new.created_at
        and new.observed_at<=pg_catalog.clock_timestamp())) then
      raise exception 'Avatar outcome cannot clear or reopen.' using errcode='55000'; end if;
    if new.published_at is distinct from old.published_at
       or new.published_username is distinct from old.published_username
       or new.published_display_name is distinct from old.published_display_name then
      if old.published_at is not null or old.state is distinct from 'succeeded' or new.state is distinct from old.state
         or new.observed_at is distinct from old.observed_at or new.published_at is null
         or not pg_catalog.isfinite(new.published_at) or new.published_at<new.observed_at
         or new.published_at>pg_catalog.clock_timestamp() then
        raise exception 'Avatar publication cannot clear, rebind or combine outcomes.' using errcode='55000'; end if;
      perform public.assert_private_media_avatar_write(new);
    end if;
    if new.settled_at is distinct from old.settled_at
       or new.settlement_kind is distinct from old.settlement_kind
       or new.provider_receipt_ref is distinct from old.provider_receipt_ref then
      if old.settled_at is not null or old.settlement_kind is not null or old.provider_receipt_ref is not null
         or new.settled_at is null or not pg_catalog.isfinite(new.settled_at)
         or new.settled_at<new.created_at or new.settled_at>pg_catalog.clock_timestamp()
         or new.settlement_kind is null
         or new.settlement_kind not in ('deleted_verified','orphan_reconciled','manual_disposition')
         or new.provider_receipt_ref is null or pg_catalog.btrim(new.provider_receipt_ref)='' then
        raise exception 'Avatar write settlement is one-way and requires verified evidence.' using errcode='55000';
      end if;
    end if;
  end if;
  return new;
end; $$;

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
