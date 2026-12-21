# Production recovery verification receipt | blank review specimen

This is a blank checklist, not backup or restore evidence. The reported protected drive is a possible destination, not proof that Peso can be restored. No device, archive, provider or key was accessed.

## Receipt A: independently confirm the encrypted copy

Record privately (do not commit values): run label, pinned release SHA, exact database/project labels, verified full-freeze time in UTC and approval deadline; protected drive and second device labels; trusted export receipt's encrypted SHA-256 and size; independent fresh reading from the drive (not a previous copy or the source Mac); second-device unlock independent of the source Mac; authenticated decryption result and inner archive hash matched; six logical SQL dump checks, inventory and actual object/byte counts; UTC completion and elapsed time. Stop if any observation is from the wrong project, relies on credentials available only on the source Mac, differs from the independent manifest, or requires creating an unapproved plaintext copy. Keep paths, keys, meaningful hashes and archive contents private.

The existing archive copy checking tooling only checks the supplied data and inventory. It does not prove encrypted custody, source identity, fresh second-device access, or restoration. A successful independent read is not proof that the backup can be restored.

## Receipt B: prove restoration on a separately approved isolated target

Verify the source SHA and same archived bytes, target isolation, no production access or public ingress, and outbound writers disabled. Restore the database, Auth identity/grants/RLS/default privileges, required provider settings, and Storage objects. Independently read object hashes and test owner access plus non-owner denial. Record UTC, duration and rollback status; stop on target drift, any incomplete inventory, or lack of an approved compatible rollback. Record separately whether the result is a disposable rehearsal or evidence tied to this exact production recovery point.

Before scheduling cutover, record Nathan’s maximum interruption, tolerated data loss (recommend none for accepted writes), and named authority for containment, recovery, and reopening. Before preview, independently verify the exact fresh copy and that the approved isolated restore path applies to that recovery point. Record separately any rehearsal and any restore of that exact copy; never claim the first proves the second.

Before apply, reserve measured time for apply, readback, and safe containment inside the approved window. If apply is partial or its outcome is unknown, do not reopen writers, restart the old API, or retry to meet the deadline. Escalate before expiry under a separately approved, time-bounded containment plan. A containment decision does not extend migration freshness or authorize another apply.

Before cutover, measure the approved export/copy/second-device verification and required checks against the shorter of full-freeze + 60 minutes and the approved deadline. Reserve explicit time to stop safely. Complete the long signed/resumable drains before starting this freshness clock; never infer terminal work from a timer or lack of traffic. Never treat this checklist as permission to freeze, create/read a protected backup, restore, apply migrations, or deploy.
