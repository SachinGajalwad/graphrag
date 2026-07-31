# TigerGraph chat history V2

GraphRAG stores chat history in a dedicated `GraphRAGChatHistoryV2` graph.
It is an operational data graph, not a knowledge graph: graph discovery,
GraphRAG tools, and MCP tools exclude it.

## Request and data flow

1. The UI authenticates with a TigerGraph database username/password, secret,
   or Bearer token.
2. The API validates that credential and confirms access to the selected
   knowledge graph.
3. The API creates a fresh, request-scoped TigerGraph connection to the
   history graph with the same caller credential. There is no shared
   data-capable history credential or fallback.
4. TigerGraph row policies expose exactly one `ChatUser` identity for the
   caller's opaque per-user role.
5. Installed queries derive the opaque ownership scope from that visible
   identity. User queries do not accept a username, principal, role, scope, or
   internal identifier.
6. The user message is persisted before agent execution. The assistant
   message and redacted trace are persisted before the response is returned.
   Reusable UUIDs and payload hashes make retry replay idempotent.
7. A continuation is rejected before model execution when the conversation is
   missing, deleted, unowned, inaccessible, or bound to another knowledge
   graph.

Public conversation and message UUIDs remain in the API. Internal vertex IDs,
search-term IDs, and ownership joins are namespaced or hashed with a random
128-bit user scope.

## Security boundary

TigerGraph 4.2.2 or newer, TLS, GSQL authentication, and REST++ authentication
are required. Each normal database user is provisioned with:

- `GraphRAGChatHistoryUser`, containing only owner-query and type-scoped data
  permissions.
- An unguessable `grh_u_<128-bit-hex>` role that selects that user's row
  policy.
- One `ChatUser` record that maps an HMAC of the database username to a
  random 128-bit scope.

The application process has no credential that can enumerate all users'
history. Compromise of one normal credential exposes only that user's visible
rows. A process compromise can act as currently presented credentials; it
does not gain a dormant cross-user service credential.

Row policies are applied to every history vertex. Type-specific privileges
and query guards provide defense in depth:

| Role | Capability |
| --- | --- |
| `GraphRAGChatHistoryUser` | Owner list/get/search/write/delete queries |
| `GraphRAGChatHistoryAdmin` | Cross-user feedback and purge verification |
| `GraphRAGChatHistoryMaintenance` | Trace expiry, conversation purge, orphan cleanup, and migration |
| `GraphRAGChatHistoryHealth` | Constant, non-data health query only |

Admin and maintenance queries verify the required TigerGraph role inside
GSQL. Feedback admin cannot execute maintenance queries, and maintenance
cannot execute feedback queries. Trace reads require ownership plus the
TigerGraph `superuser` role; the GSQL query checks `superuser`, and the base
user role has no trace read privilege.

Bootstrap, provisioning, admin, and maintenance credentials must never be
mounted in the API container. The only service credential accepted by the API
is the non-data health credential.

Stored messages are untrusted content. They are delimited as stored history
when supplied to an agent and must not be treated as system instructions.
Trace serialization redacts authorization fields, credentials, secrets, and
raw document bodies, then enforces step and byte limits.

## Bootstrap

Create four distinct TigerGraph database users before bootstrap: bootstrap,
history admin, maintenance, and health. Use non-default passwords and keep the
provisioning key in a secret manager.

GraphRAG's knowledge-graph service identity is separate again. Set
`TIGERGRAPH_SERVICE_USERNAME` and `TIGERGRAPH_SERVICE_PASSWORD` through the
environment or a dedicated Kubernetes Secret, and do not grant that identity
any role on `GraphRAGChatHistoryV2`. Supply the model key as `LLM_API_KEY`
(local Compose) or the provider-specific environment variable used by the
selected configuration. JSON configuration files contain environment
placeholders only.

```bash
export SERVER_CONFIG=configs/server_config.json
export CHAT_HISTORY_GRAPH=GraphRAGChatHistoryV2
export CHAT_HISTORY_BOOTSTRAP_USERNAME=history_bootstrap
export CHAT_HISTORY_BOOTSTRAP_PASSWORD='...'
export CHAT_HISTORY_ADMIN_USERNAME=history_admin
export CHAT_HISTORY_ADMIN_PASSWORD='...'
export CHAT_HISTORY_MAINTENANCE_USERNAME=history_maintenance
export CHAT_HISTORY_MAINTENANCE_PASSWORD='...'
export CHAT_HISTORY_HEALTH_USERNAME=history_health
export CHAT_HISTORY_HEALTH_PASSWORD='...'
export CHAT_HISTORY_PROVISIONING_KEY='at-least-32-random-bytes'
export TIGERGRAPH_GSQL_AUTH_ENABLED=true
export TIGERGRAPH_RESTPP_AUTH_ENABLED=true
python -m common.chat_history.bootstrap
```

Bootstrap is idempotent. It creates the V2 graph and roles, installs row
policies and queries, applies query-specific grants, and checks the required
TigerGraph version and security settings. It rejects missing credentials,
default passwords, duplicate service identities, disabled authentication, and
non-TLS hosts. `CHAT_HISTORY_ALLOW_INSECURE_DEVELOPMENT=true` is allowed only
for an explicitly accepted local development deployment.

Compose uses required-variable expressions and fails during interpolation
when a required credential is absent. Kubernetes separates API, bootstrap,
and maintenance Secrets. Do not put credentials in `server_config.json`,
source control, an image, or a shared `.env` file.

The API needs only:

```bash
export CHAT_HISTORY_GRAPH=GraphRAGChatHistoryV2
export CHAT_HISTORY_HEALTH_USERNAME=history_health
export CHAT_HISTORY_HEALTH_PASSWORD='...'
```

## User provisioning and revocation

Provision every TigerGraph user before they access history:

```bash
export CHAT_HISTORY_PROVISIONING_KEY='at-least-32-random-bytes'
python -m common.chat_history.provision alice
python -m common.chat_history.provision bob
```

The privileged CLI creates the opaque role/scope and grants the shared user
role plus the user's private role. It is safe to retry. The API cannot
provision roles.

Revoke history access immediately without redeploying the API:

```bash
python -m common.chat_history.provision alice --revoke
```

Revocation removes both history roles. It does not delete retained records;
run the authorized delete or maintenance workflow when erasure is required.

## Memory and agent-tool budgets

Normal and WebSocket agent context use the same bounded builder. It keeps
newest complete turns and stops at the first of:

- 12 complete turns;
- 4,096 estimated history tokens;
- 20% of the configured model context window.

History agent tools share one request-wide budget: three calls, twenty
returned messages/records, and 2,000 serialized tokens. Further calls return
the structured `history_budget_exhausted` result. Tool schemas expose no
identity, credential, role, graph-selection, or owner-scope argument.

Tune the model window with `CHAT_HISTORY_MODEL_CONTEXT_WINDOW`; the hard
history token ceiling remains controlled by
`CHAT_HISTORY_CONTEXT_TOKEN_BUDGET`.

## Search semantics

History search does not scan message text with `LIKE`. On write:

- input is Unicode NFKC-normalized and lowercased;
- at most 128 distinct terms are indexed per message;
- each term ID is a SHA-256 hash of the opaque owner scope and normalized
  term; plaintext search terms are not stored.

Queries accept 1–8 terms and at most 256 UTF-8 bytes. Search uses AND
semantics, examines at most 500 candidate messages, has a two-second installed
query timeout, and returns at most 20 REST or 10 agent results. A
`truncated=true` response means the caller should refine the search.

## Deletion and retention

`DELETE /ui/conversation/{id}` is synchronous hard deletion. The
owner-scoped GSQL query removes trace steps, traces, message/search edges,
messages, conversation edges, and the conversation. It is idempotent and
returns deletion counts. External audit logs contain only hashed actor and
conversation identifiers plus counts.

The daily maintenance job:

- expires traces after 30 days;
- hard-deletes complete conversations after 90 days without activity;
- preserves conversations newer than the cutoff;
- removes legacy soft-deleted and orphaned messages, traces, steps, edges,
  and search terms;
- processes at most 500 conversations/items per batch and can safely retry.

Run it with the isolated maintenance identity:

```bash
python -m common.chat_history.retention
```

Compose exposes `history-retention` in the maintenance profile. Kubernetes
uses the dedicated retention CronJob. Neither path mounts the maintenance
secret into the API worker.

## API compatibility

Existing paths and response envelopes remain available:

- `GET /ui/user/{user_id}` supports `graph_name`, `cursor`, and `limit`.
- `GET /ui/conversation/{conversation_id}` supports cursor pagination.
- `POST /ui/feedback` keeps the existing payload.
- `DELETE /ui/conversation/{conversation_id}` keeps its response contract but
  now performs hard deletion.
- `GET /ui/trace/{message_id}` is owner-and-superuser only.
- REST query and WebSocket chat use the same caller-scoped authorization,
  fail-closed continuation checks, persistence ordering, and memory bounds.

History failures return an error. The system does not silently execute an
unverified continuation or return an answer that could not be persisted.

## Migration and rollback

V1-to-V2 migration requires a write pause and verified export. Dual writing is
not supported.

1. Export/back up `GraphRAGChatHistory` and pause history writes.
2. Bootstrap `GraphRAGChatHistoryV2`.
3. Provision existing users.
4. Preview the migration:

   ```bash
   python -m common.chat_history.migrate_v2 \
     --old-graph GraphRAGChatHistory \
     --backup-reference export-2026-07-31 \
     --dry-run
   ```

5. Run the migration with `--write-pause-confirmed`. Active conversations,
   messages, traces, and trace steps are copied into scoped internal IDs;
   search terms are rebuilt; legacy soft-deleted data is omitted.
6. Compare per-user counts and deterministic content hashes, then run the
   complete production validation profile.
7. Cut the API over to V2 and revoke/remove the old runtime role and secret.
8. Keep V1 inaccessible during the agreed rollback window, then delete it
   after acceptance.

The SQLite importer follows the same write-pause rule:

```bash
python -m common.chat_history.migrate_sqlite \
  --database /path/to/chats.db \
  --default-graph MyKnowledgeGraph \
  --dry-run
```

Rollback means stopping writes, switching the application back, and restoring
the verified pre-cutover data source. V2-only writes require a deliberate
export/conversion before an older application can consume them.

## Validation

Static and unit validation:

```bash
pytest graphrag/tests/test_chat_history.py \
  graphrag/tests/test_chat_history_router.py \
  graphrag/tests/test_chat_history_tools.py \
  graphrag/tests/production/test_static_guards.py
```

Live validation requires a disposable TigerGraph 4.2.2+ graph and explicit
Alice, Bob, admin, maintenance, and bootstrap credentials:

```bash
export CHAT_HISTORY_PRODUCTION_VALIDATION=true
pytest graphrag/tests/production \
  --junitxml=artifacts/chat-history-production-junit.xml
```

Enabling the integration flag without credentials is an error, not a skip.
The suite covers caller isolation over API, WebSocket, direct REST++, planned
and reactive agents; role separation; history-graph exclusion; malicious
history prompts; hard delete; retention; orphan cleanup; 500-turn memory
bounds; tool budgets; indexed search; persistence; and role revocation.

CI generates JSON and JUnit artifacts. The checked-in sanitized report at
`docs/validation/chat-history-production-validation.json` reports exactly
which evidence has been collected and never contains credentials, owner
scopes, or message content.

## Rotation and incident response

- Rotate bootstrap, admin, maintenance, and health secrets independently.
- Rotate the health credential by updating the API secret and restarting
  workers; it has no data permission.
- Run bootstrap/provisioning/admin/maintenance as short-lived audited jobs.
- If a normal user credential is compromised, revoke that user's private and
  shared history roles, rotate the user credential, review hashed audit
  events, and re-provision only after investigation.
- If API workers are compromised, terminate workers, revoke currently active
  user tokens, rotate the health credential, and inspect access logs. No
  cross-user history credential should exist in the worker environment.
- If an admin or maintenance credential is compromised, revoke it immediately,
  stop the corresponding jobs, preserve TigerGraph and external audit logs,
  inspect cross-user reads/deletes, rotate the credential, and rerun the
  isolation and role-separation validation suite before recovery.

Do not log Basic headers, Bearer tokens, database passwords, opaque owner
scopes, raw trace payloads, or message contents.
