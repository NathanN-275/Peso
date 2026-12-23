# Investigate a verified upload on private staging

At `f5687ecc`, verification publishes a video. New job creation consumes the reservation. A verified upload with no job can therefore be legitimate accepted work. The reservation expiry controls upload timing. **Every verified row still counts toward admission capacity after that deadline.** Video expiry is a separate check.

## Take one aggregate snapshot

Use only an authorized, full-visibility staging session after independently matching project `iseqgaewjpjcxrndibep`. Run the whole block in a fresh session. Retain only the resulting aggregate and observation time. If privileges, row visibility or schema are uncertain, stop. A failed query provides no evidence.

```sql
begin transaction read only;
set local row_security = off;
set local statement_timeout = '5s';
set local lock_timeout = '1s';

select statement_timestamp() as observed_at,
       (select count(*) from public.analysis_jobs
        where status in ('queued','processing','retry_wait')) as active_jobs,
       (select count(*) from public.upload_reservations
        where state in ('issued','uploaded') and expires_at > statement_timestamp()) as live_upload_slots,
       count(*) as verified,
       count(*) filter (where r.expires_at <= statement_timestamp()) as past_upload_deadline,
       count(*) filter (where v.id is null or r.user_id is null
                        or v.user_id is distinct from r.user_id
                        or v.upload_reservation_id is distinct from r.id) as broken_video_link,
       count(*) filter (where v.expires_at <= statement_timestamp()
                        or not isfinite(v.expires_at)
                        or v.discarded_at is not null or v.storage_state = 'pruned'
                        or r.blob_deleted_at is not null or r.cleanup_confirmed_at is not null
                        or exists (select 1 from public.video_deletion_outbox d
                                   where d.video_id = r.video_id)) as retention_flags,
       count(*) filter (where exists (select 1 from public.analysis_jobs j
                                     where j.video_id = r.video_id)) as has_job_history,
       count(*) filter (where a.attempt_id is null) as no_source_receipt,
       count(*) filter (where a.state = 'dispatching') as unresolved_dispatch,
       count(*) filter (where a.attempt_id is not null and
                        (a.user_id is distinct from r.user_id
                         or a.storage_path is distinct from r.blob_path
                         or a.video_id is distinct from r.video_id)) as source_link_gap
from public.upload_reservations r
left join public.videos v on v.id = r.video_id
left join public.private_media_write_attempts a on a.reservation_id = r.id
where r.state = 'verified';

rollback;
```

## Interpret the counts

- The first two counts cover the whole project. Any active job blocks compute-only rehearsal. Live upload slots cover unexpired issued and uploaded reservations only. Independently verify all producer fences and [activation receipts](deployment/staging-activation-receipts.md).
- Remaining counts describe verified reservations and can overlap. A past upload deadline alone never clears one. A broken link, retention flag or existing job warrants reconciliation against publication, cleanup and job history before any intake.
- A missing source receipt can predate instrumentation. A dispatch without outcome or a missing or inconsistent association needs independent evidence. Even a successful source receipt cannot establish current object presence or deletion.
- Keep intake closed while any verified upload is unexplained. Preserve accepted work. Do not enqueue, replay, mark consumed, expire, delete or modify admission to clear a count. A zero snapshot cannot establish a [legacy or signed-upload drain](deployment/reservation-only-drain.md).

Schema references under `supabase/migrations/` include `20261029175000_owner_upload_publication_fence.sql` (publication), `20261029180203_owner_analysis_admission.sql` (job creation), `20261029211904_source_write_attempts.sql` (unique source receipt per reservation) and `20261030000756_avatar_write_attempts.sql` (capacity).
