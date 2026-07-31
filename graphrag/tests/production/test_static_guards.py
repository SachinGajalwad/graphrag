from __future__ import annotations

from pathlib import Path

import yaml

from common.db.query_sets import CHAT_HISTORY_QUERIES

ROOT = Path(__file__).resolve().parents[3]


def test_api_deployments_receive_no_privileged_history_secret():
    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    api = compose.split("\n  graphrag-ecc:\n", 1)[0]
    for forbidden in (
        "BOOTSTRAP",
        "ADMIN",
        "MAINTENANCE",
        "CHAT_HISTORY_TG_",
        "RUNTIME",
    ):
        assert forbidden not in api
    assert "CHAT_HISTORY_HEALTH_USERNAME" in api

    resources = list(
        yaml.safe_load_all(
            (ROOT / "docs" / "tutorials" / "graphrag-k8s.yml").read_text(
                encoding="utf-8"
            )
        )
    )
    deployment = next(
        resource
        for resource in resources
        if resource.get("kind") == "Deployment"
        and resource["metadata"]["name"] == "graphrag"
    )
    environment_names = {
        item["name"]
        for item in deployment["spec"]["template"]["spec"]["containers"][0]["env"]
    }
    assert {
        "CHAT_HISTORY_HEALTH_USERNAME",
        "CHAT_HISTORY_HEALTH_PASSWORD",
    } <= environment_names
    for forbidden in ("BOOTSTRAP", "ADMIN", "MAINTENANCE", "RUNTIME"):
        assert all(forbidden not in name for name in environment_names)


def test_bootstrap_uses_query_specific_and_type_scoped_grants():
    source = (ROOT / "common" / "chat_history" / "bootstrap.py").read_text(
        encoding="utf-8"
    )
    assert "GRANT EXECUTE ON QUERY" in source
    assert "GRANT READ, CREATE, UPDATE, DELETE ON VERTEX" in source
    assert "ALL DATA" not in source
    assert "CHAT_HISTORY_RUNTIME" not in source
    assert "CHAT_HISTORY_TG_" not in source


def test_compose_has_no_default_history_password():
    for path in (
        ROOT / "docker-compose.yml",
        ROOT / "docker-compose.savanna.yml",
    ):
        source = path.read_text(encoding="utf-8")
        assert "CHAT_HISTORY_RUNTIME" not in source
        assert "CHAT_HISTORY_TG_" not in source
        assert ":-tigergraph" not in source
        for purpose in ("BOOTSTRAP", "ADMIN", "MAINTENANCE", "HEALTH"):
            assert f'{purpose}_PASSWORD: "${{' in source
            assert f"{purpose}_PASSWORD:?Set" in source


def test_user_query_surface_has_no_identity_or_scope_arguments():
    query_dir = ROOT / "common" / "gsql" / "chat_history"
    privileged = {
        "Chat_History_Health",
        "Chat_Get_All_Feedback_Admin",
        "Chat_Verify_Purge_Admin",
        "Chat_Expire_Traces_Maintenance",
        "Chat_Purge_Inactive_Conversations_Maintenance",
        "Chat_Cleanup_Orphans_Maintenance",
        "Chat_Provision_User_Admin",
        "Chat_Import_Legacy_Message",
        "Chat_Import_Legacy_Trace",
    }
    for stem in CHAT_HISTORY_QUERIES:
        name = Path(stem).name
        if name in privileged:
            continue
        source = (query_dir / f"{name}.gsql").read_text(encoding="utf-8")
        assert "principal_id" not in source
        assert "owner_role," not in source.partition(") FOR GRAPH")[0]
        assert "scope_id," not in source.partition(") FOR GRAPH")[0]


def test_search_is_index_seeded_and_bounded():
    source = (
        ROOT / "common" / "gsql" / "chat_history" / "Chat_Search_My_Messages.gsql"
    ).read_text(encoding="utf-8")
    assert " LIKE " not in source
    assert "{ChatMessage.*}" not in source
    assert "{ChatSearchTerm.*}" in source
    assert "candidate_cap" in source
    assert "m.@matches == term_count" in source


def test_trace_and_privileged_queries_have_database_role_guards():
    query_dir = ROOT / "common" / "gsql" / "chat_history"
    expectations = {
        "Chat_Get_My_Trace.gsql": "superuser",
        "Chat_Get_All_Feedback_Admin.gsql": "GraphRAGChatHistoryAdmin",
        "Chat_Expire_Traces_Maintenance.gsql": "GraphRAGChatHistoryMaintenance",
        "Chat_Purge_Inactive_Conversations_Maintenance.gsql": "GraphRAGChatHistoryMaintenance",
        "Chat_Cleanup_Orphans_Maintenance.gsql": "GraphRAGChatHistoryMaintenance",
    }
    for filename, role in expectations.items():
        source = (query_dir / filename).read_text(encoding="utf-8")
        assert "is_granted_to_current_roles" in source
        assert role in source


def test_knowledge_graph_query_sets_do_not_include_history_queries():
    from common.db.query_sets import MIGRATION_QUERIES

    assert not set(CHAT_HISTORY_QUERIES) & set(MIGRATION_QUERIES)
