-- Bind the session decision to the reviewed GoTrue release.
-- A version change must fail closed until independently attested.
-- The provider policy remains disabled unless an operator enables it.
-- Upstream release tag v2.200.0 resolves to commit 2732acc2ae3ded09b71f5964decc631b8a2fe6bb.
--
-- Reject null assurance levels even outside MFA step-up.
-- OAuth client sessions remain unsupported.
-- Require finite attestation times and the exact configuration below.
-- Do not populate provider settings from the migration.
-- Recheck deployed Auth before granting access to private media.
--
begin;
create or replace function public.private_media_session_is_live(p_user_id uuid, p_session_id uuid)
returns boolean
language plpgsql
volatile
security definer
set search_path = ''
set row_security = off
as $$
declare
  v_now timestamptz := pg_catalog.clock_timestamp();
  v_live boolean;
begin
  if p_user_id is null or p_session_id is null
     or p_user_id = '00000000-0000-0000-0000-000000000000'::uuid
     or p_session_id = '00000000-0000-0000-0000-000000000000'::uuid then
    return false;
  end if;

  if not exists (
    select 1 from public.private_media_provider_policy as p
    where p.singleton and p.enabled
      and p.auth_version = 'v2.200.0'
      and p.auth_source_commit = '2732acc2ae3ded09b71f5964decc631b8a2fe6bb'
      and p.timebox_seconds = 0 and p.inactivity_timeout_seconds = 0
      and p.single_per_user is false and p.allow_low_aal_seconds = 900
      and p.refresh_rotation_enabled is true
      and p.refresh_reuse_interval_seconds = 10 and p.refresh_allow_reuse is false
      and p.refresh_token_algorithm_version in (0, 1, 2)
      and p.refresh_token_upgrade_percentage between 0 and 100
      and pg_catalog.isfinite(p.verified_at) and pg_catalog.isfinite(p.verified_until)
      and p.verified_at <= v_now and p.verified_until > v_now
      and p.verified_until > p.verified_at
  ) then
    return false;
  end if;

  select (
    u.instance_id = '00000000-0000-0000-0000-000000000000'::uuid
    and u.deleted_at is null
    and (u.banned_until is null or (pg_catalog.isfinite(u.banned_until) and u.banned_until <= v_now))
    and u.aud = 'authenticated' and u.role = 'authenticated'
    and u.is_anonymous is false
    and pg_catalog.isfinite(s.created_at) and s.created_at <= v_now
    and (s.not_after is null or (pg_catalog.isfinite(s.not_after) and s.not_after > v_now))
    -- Tightened per supabase/auth#2792 (v2.200.0): reject legacy sessions with null aal.
    and s.aal in ('aal1', 'aal2')
    -- GoTrue v2.200.0 CheckValidity and HighestPossibleAAL. RLS filtering
    -- must raise rather than make a verified factor look absent.
    and (
      s.aal = 'aal2'
      or v_now <= s.created_at + interval '900 seconds'
      or not exists (
        select 1 from auth.mfa_factors as f
        where f.user_id = s.user_id and f.status = 'verified'
      )
    )
    -- OAuth-client sessions need additional client/grant validation; unsupported here.
    and s.oauth_client_id is null and s.scopes is null
    and case
      when s.refresh_token_counter is null and s.refresh_token_hmac_key is null then
        exists (
          select 1 from auth.refresh_tokens as r
          where r.session_id = s.id and r.user_id::text = p_user_id::text
            and r.instance_id = '00000000-0000-0000-0000-000000000000'::uuid
            and r.revoked is false
        )
      when s.refresh_token_counter is not null and s.refresh_token_hmac_key is not null then
        -- V2 and upgraded sessions need no active legacy row. This is not key validation.
        s.refresh_token_counter >= 0 and s.refresh_token_counter < 9223372036854775807
          and pg_catalog.length(s.refresh_token_hmac_key) > 0
      else false
    end
  ) into v_live
  from auth.sessions as s
  join auth.users as u on u.id = s.user_id
  where s.id = p_session_id and s.user_id = p_user_id;

  return v_live is true;
exception when others then
  -- Missing/changed schema, privilege failures and unreadable state never authorize media.
  return false;
end;
$$;
alter function public.private_media_session_is_live(uuid, uuid) owner to postgres;
revoke all on function public.private_media_session_is_live(uuid, uuid) from public, anon, authenticated;
grant execute on function public.private_media_session_is_live(uuid, uuid) to service_role;

comment on function public.private_media_session_is_live(uuid, uuid) is
  'Service-only provider revocation-state check for the explicitly attested Auth v2.200.0 policy (rejecting null aal per supabase/auth#2792). Disabled until binding; does not authenticate a JWT, prove refresh-token usability, detect external version/config drift, or replace app media/session revocation.';

commit;
