# Chat-history production validation

Ordinary unit runs execute `test_static_guards.py` only. Live validation is
enabled with `CHAT_HISTORY_PRODUCTION_VALIDATION=true` and must target a
disposable TigerGraph 4.2.2+ environment. If that flag is enabled without the
required Alice, Bob, admin, and maintenance credentials, pytest fails during
collection instead of silently skipping.

Run:

```bash
pytest graphrag/tests/production \
  --junitxml=artifacts/chat-history-production-junit.xml
```

The live profile deliberately creates and deletes history records and invokes
both agent modes. It also bulk-loads and removes a 100,000-message search
fixture and creates a 500-turn conversation, so allow enough time and storage.
Never point it at a production graph.

Sanitized REST/WebSocket outcomes and indexed-search timing are written to
`CHAT_HISTORY_VALIDATION_ARTIFACT_DIR` when configured. The artifacts contain
no credentials, opaque owner scopes, identifiers, or message content.
