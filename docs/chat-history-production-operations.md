# Chat-history production operations checklist

Use this checklist with the architecture and migration details in
`tigergraph-chat-history.md`.

## Before deployment

- Confirm TigerGraph is 4.2.2 or newer and TLS, GSQL authentication, and
  REST++ authentication are enabled.
- Create distinct bootstrap, history-admin, maintenance, and health users.
- Create a separate knowledge-graph service user and confirm it has no role on
  `GraphRAGChatHistoryV2`.
- Store their secrets and the 32-byte-or-longer provisioning key in the
  deployment secret manager.
- Confirm the GraphRAG API manifest contains only the history health
  credential.
- Run bootstrap and inspect the role/query grant matrix and all six vertex row
  policies.
- Provision every normal TigerGraph user who needs chat history.
- Confirm knowledge-graph and MCP graph discovery exclude both history graph
  versions.

## Acceptance gates

- Alice cannot read, search, continue, delete, or directly address Bob's data.
- Revoking Alice's opaque role immediately removes access.
- A normal user cannot execute admin or maintenance queries.
- Admin can read feedback but cannot run retention.
- Maintenance can run purge/cleanup but cannot read feedback.
- Owner without `superuser` cannot read traces.
- Hard deletion leaves zero conversation, message, trace, step, and search
  records in an admin verification query.
- A 500-turn conversation contributes no more than 12 turns or 4,096 history
  tokens to an agent request.
- The fourth history-tool call, or an earlier aggregate token/message
  overflow, returns `history_budget_exhausted`.
- Search respects 8-term, 256-byte, 500-candidate, result, and two-second
  bounds.
- Compose fails clearly with absent required secrets; rendered Kubernetes API
  pods contain no bootstrap, provisioning, admin, or maintenance secret.
- Live production-validation JSON and JUnit artifacts are attached to the
  acceptance build.

## Scheduled work

- Run trace expiry, 90-day inactive-conversation purge, and orphan cleanup
  daily with the maintenance identity.
- Alert on failed or unusually large deletion batches.
- Rotate health and privileged credentials on the organization's normal
  secret-rotation schedule.
- Profile indexed search at the expected production message volume.
- Review role grants and row-policy assignments after every TigerGraph
  upgrade.

## Rollout and rollback

- Pause writes and verify a V1 export before migration.
- Do not dual-write.
- Validate counts and deterministic hashes before switching API traffic.
- Revoke the old shared runtime role and remove its secret immediately after
  cutover validation.
- Keep V1 inaccessible only for the agreed rollback window.
- Stop V2 writes before rollback; export any V2-only data that must be
  preserved.
