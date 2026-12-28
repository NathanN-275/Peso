-- Local review only. Test after the owner admission and Option B candidates in disposable PG17.
begin;
set local lock_timeout = '2s';

-- Existing access tokens can outlive the deletion request. Only expose the caller's decision.
create function peso_private.account_is_active()
returns boolean language sql stable security definer set search_path = ''
as $$
  select exists (
    select 1 from public.private_media_owners o
    where o.user_id = auth.uid() and o.deleting_at is null
  )
$$;
alter function peso_private.account_is_active() owner to postgres;
revoke all on function peso_private.account_is_active() from public, anon, authenticated, service_role;
grant execute on function peso_private.account_is_active() to authenticated;

create policy active_account_required on public.profiles as restrictive for all to authenticated
  using ((select peso_private.account_is_active()));
create policy active_account_required on public.videos as restrictive for all to authenticated
  using ((select peso_private.account_is_active()));
create policy active_account_required on public.analysis_results as restrictive for all to authenticated
  using ((select peso_private.account_is_active()));
create policy active_account_required on storage.objects as restrictive for all to authenticated
  using (bucket_id not in ('videos', 'profile-avatars', 'saved-lift-exports')
         or (select peso_private.account_is_active()));

commit;
