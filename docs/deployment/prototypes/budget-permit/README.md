# Budget freshness permit | offline model only

This directory is a reference model, not a database migration, API change, executable GitHub workflow, or approved policy. The current scheduled monitor can stop new intake when it runs, but a skipped or missing run cannot expire an already-open admission row. The current collector also lacks complete all-in cost coverage. Keep hosted intake closed.

The model starts closed. An owner explicitly opens a bounded permit using fresh all-in estimates and a positive reserve under the $50 cap. Every new allocation consults the current durable permit under its capacity lock. A renewal can extend an active permit only, never reopen an expired permit or manually stopped intake. A current invalid sample fails closed. Cap the deadline by the oldest actual input timestamp, calendar cycle and campaign limit; collector arrival time cannot refresh stale evidence. Generation fencing rejects work launched before an operator stop. Earlier accepted completions continue under their normal identity, object, expiry and receipt constraints.

The **90-minute window is a prototype value**, not an approved requirement. Existing collector schedules hourly, but actual provider sample freshness, coverage, taxes/other charges, alert delivery and owner headroom need separate review. Bringing this into production requires staged migration/compatibility proof, least-privilege separation for collector vs owner stop/open, and tests on the exact source and avatar allocation locks without changing earlier completion paths. Do not grant a general direct table write to the billing runner or let a scheduling failure silently reopen intake.

Run in this directory: `python3 -B -m unittest -v`. No Docker, provider, database, credentials, or networking are used.
