# Tidewater Logistics: Incident Response Runbook

Incidents are graded from SEV1 to SEV4. A SEV1 means that customers cannot create or track shipments. A SEV2 means that a major feature is degraded but a workaround exists. SEV3 and SEV4 are handled during office hours.

The on-call engineer must acknowledge a page within ten minutes. If nobody acknowledges, the pager escalates to the secondary engineer, and after another ten minutes to the head of platform.

For a SEV1, the first responder opens a dedicated chat channel and appoints an incident commander. The commander coordinates and does not debug. The status page must be updated at least every 30 minutes until the incident is resolved.

Rolling back is preferred over fixing forward. Any engineer may roll back a release without asking for approval. Database migrations are the exception, and need a second engineer to confirm.

If personal data may have been exposed, the data protection officer must be told immediately. The regulator has to be notified within 72 hours of the company becoming aware of the breach.

A written review is published within five working days of every SEV1 and SEV2. Reviews are blameless: they describe what the system allowed to happen, not who made a mistake. Follow-up actions are tracked to completion by the incident commander.

On-call engineers are paid 300 euros for each week of rotation, plus time off in lieu for any hours worked between 22:00 and 07:00.
