# Incident library

`analyze` links each finding to up to two public postmortems that describe a similar
mechanism. The links help explain *why* a rule exists. They are context only:

- They never decide whether a finding exists or how severe it is. Rules do that alone.
- They do not mean the analysed system will fail the same way.
- Only entries marked `verified: true` are shown.

Browse the library with `outagedna incidents list` and `outagedna incidents show <id>`.
Entries live in `src/outagedna/incidents/data/`, one YAML file per incident, named
`<id>.yaml`.

## Matching

A finding matches an incident when the finding's `pattern` (`retry_storm`, `spof`,
`missing_timeout`, `missing_circuit_breaker`) is in the incident's `patterns`. Incidents
that list the finding's rule id under `outagedna_rules` come first, then the most recent.
At most two are attached (`MAX_REFERENCES`).

The library has no `missing_timeout` or `missing_circuit_breaker` entries yet, so T rules
show no links. That is deliberate: an entry is added only when a primary source supports it.

## Rules for entries

1. **Primary source only.** The link must be the affected organisation's own postmortem or
   status-page incident report, not press coverage or a third-party summary.
2. **Our own words.** `mechanism`, `contributing_factors` and `mitigations_reported`
   summarise the source; do not copy it. State only what the source states, and do not add
   numbers, causes or remediations it does not give.
3. **Link rules conservatively.** List a rule id under `outagedna_rules` only when the rule
   checks configuration for the same kind of weakness the source describes. Leave it empty
   when the fit is only by pattern.
4. **Verification.** `verified: true` needs `verified_by` and `verified_on`. Set it after
   reading the source and checking every statement in the entry against it.

## Current entries

| id | Organisation | Pattern | Source |
| --- | --- | --- | --- |
| `aws-dynamodb-2015-09` | Amazon Web Services | retry_storm | [postmortem](https://aws.amazon.com/message/5467D2/) |
| `aws-s3-2017-02` | Amazon Web Services | spof | [postmortem](https://aws.amazon.com/message/41926/) |
| `slack-2021-01` | Slack | spof | [postmortem](https://slack.engineering/slacks-outage-on-january-4th-2021/) |
| `roblox-2021-10` | Roblox | spof | [postmortem](https://about.roblox.com/newsroom/2022/01/roblox-return-to-service-10-28-10-31-2021) |
| `aws-us-east-1-2021-12` | Amazon Web Services | retry_storm | [postmortem](https://aws.amazon.com/message/12721/) |
| `gcp-service-control-2025-06` | Google Cloud | retry_storm | [status report](https://status.cloud.google.com/incidents/ow5i3PPK96RduMcb1SsW) |

The initial entries were checked against each source on 2026-12-18 with an automated check
(`verified_by: automated-check`). If an entry misstates its source, please [open an issue](https://github.com/nishanth773/outagedna/issues).
