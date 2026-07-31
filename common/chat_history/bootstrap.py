"""Production bootstrap for ``GraphRAGChatHistoryV2``."""

from __future__ import annotations

import argparse
import logging
import os
import re
from pathlib import Path
from typing import Any

from pyTigerGraph import TigerGraphConnection

from common.db.connection_utils import normalize_restpp_url
from common.db.query_install import install_query_set
from common.db.query_sets import CHAT_HISTORY_QUERIES, with_gsql
from common.db.schema_utils import gsql_output_error

from .settings import HistorySettings, load_database_config

logger = logging.getLogger(__name__)

_REPO_ROOT = Path(__file__).resolve().parents[2]
_SCHEMA_PATH = (
    _REPO_ROOT / "common" / "gsql" / "chat_history" / "ChatHistory_Schema.gsql"
)

USER_ROLE = "GraphRAGChatHistoryUser"
ADMIN_ROLE = "GraphRAGChatHistoryAdmin"
MAINTENANCE_ROLE = "GraphRAGChatHistoryMaintenance"
HEALTH_ROLE = "GraphRAGChatHistoryHealth"

_USER_QUERIES = {
    "Chat_Get_Current_Identity",
    "Chat_Begin_Turn",
    "Chat_Complete_Turn",
    "Chat_List_My_Conversations",
    "Chat_Get_My_Conversation",
    "Chat_Get_My_Recent_Context",
    "Chat_Search_My_Messages",
    "Chat_Get_My_Feedback",
    "Chat_Update_My_Feedback",
    "Chat_Delete_My_Conversation",
    "Chat_Get_My_Trace",
}
_ADMIN_QUERIES = {
    "Chat_Get_All_Feedback_Admin",
    "Chat_Verify_Purge_Admin",
    "Chat_Provision_User_Admin",
}
_MAINTENANCE_QUERIES = {
    "Chat_Expire_Traces_Maintenance",
    "Chat_Purge_Inactive_Conversations_Maintenance",
    "Chat_Cleanup_Orphans_Maintenance",
    "Chat_Import_Legacy_Message",
    "Chat_Import_Legacy_Trace",
}
_HEALTH_QUERIES = {"Chat_History_Health"}

_VERTICES = (
    "ChatUser",
    "ChatConversation",
    "ChatMessage",
    "ChatSearchTerm",
    "ChatTrace",
    "ChatTraceStep",
)
_EDGES = (
    "OWNS_CONVERSATION",
    "OWNED_BY_USER",
    "HAS_MESSAGE",
    "MESSAGE_OF_CONVERSATION",
    "REPLIES_TO",
    "TERM_HAS_MESSAGE",
    "MESSAGE_HAS_TERM",
    "HAS_TRACE",
    "TRACE_OF_MESSAGE",
    "HAS_STEP",
    "STEP_OF_TRACE",
    "DEPENDS_ON",
)
_INSECURE_PASSWORDS = {"", "tigergraph", "password", "changeme", "admin"}
_ACCOUNT_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,127}$")


def _admin_connection(settings: HistorySettings) -> TigerGraphConnection:
    username = os.getenv("CHAT_HISTORY_BOOTSTRAP_USERNAME", "").strip()
    password = os.getenv("CHAT_HISTORY_BOOTSTRAP_PASSWORD", "")
    if not username or password.lower() in _INSECURE_PASSWORDS:
        raise RuntimeError(
            "A non-default CHAT_HISTORY_BOOTSTRAP_USERNAME/password is required"
        )
    db_config = load_database_config()
    kwargs: dict[str, Any] = {
        "host": db_config["hostname"],
        "graphname": settings.graph_name,
        "restppPort": db_config.get("restppPort", "9000"),
        "gsPort": db_config.get("gsPort", "14240"),
        "username": username,
        "password": password,
    }
    conn = normalize_restpp_url(TigerGraphConnection(**kwargs))
    conn.customizeHeader(
        timeout=max(settings.timeout_seconds, 60) * 1000,
        responseSize=5_000_000,
    )
    return conn


def _render_for_graph(text: str, graph_name: str) -> str:
    return text.replace("GraphRAGChatHistoryV2", graph_name)


def _graph_names(conn: TigerGraphConnection) -> set[str]:
    return {
        str(item.get("graphName"))
        for item in conn.listGraphs()
        if isinstance(item, dict) and item.get("graphName")
    }


def _gsql(conn: TigerGraphConnection, command: str) -> str:
    try:
        output = conn.gsql(command)
    except Exception as exc:
        response = getattr(exc, "response", None)
        response_text = ""
        if response is not None:
            response_text = str(getattr(response, "text", "") or "").strip()
        detail = re.sub(r"\s+", " ", response_text)[:2_000]
        if detail:
            raise RuntimeError(f"GSQL request failed: {detail}") from exc
        raise RuntimeError(f"GSQL request failed: {exc}") from exc
    error = gsql_output_error(output)
    if error:
        raise RuntimeError(error)
    return output


def _validate_environment(
    conn: TigerGraphConnection, settings: HistorySettings
) -> None:
    db_config = load_database_config()
    host = str(db_config.get("hostname") or "")
    allow_insecure_dev = (
        os.getenv("CHAT_HISTORY_ALLOW_INSECURE_DEVELOPMENT", "false").lower() == "true"
    )
    if not host.startswith("https://") and not allow_insecure_dev:
        raise RuntimeError(
            "TigerGraph TLS is required; set "
            "CHAT_HISTORY_ALLOW_INSECURE_DEVELOPMENT=true only for localhost"
        )
    for name in (
        "TIGERGRAPH_GSQL_AUTH_ENABLED",
        "TIGERGRAPH_RESTPP_AUTH_ENABLED",
    ):
        if os.getenv(name, "").lower() != "true":
            raise RuntimeError(f"{name}=true is required")

    users = {
        "bootstrap": os.getenv("CHAT_HISTORY_BOOTSTRAP_USERNAME", "").strip(),
        "admin": os.getenv("CHAT_HISTORY_ADMIN_USERNAME", "").strip(),
        "maintenance": os.getenv("CHAT_HISTORY_MAINTENANCE_USERNAME", "").strip(),
        "health": os.getenv("CHAT_HISTORY_HEALTH_USERNAME", "").strip(),
    }
    if any(not value for value in users.values()):
        raise RuntimeError(
            "Distinct bootstrap, admin, maintenance, and health users are required"
        )
    if len(set(users.values())) != len(users):
        raise RuntimeError(
            "Bootstrap, admin, maintenance, and health users must be distinct"
        )
    invalid_users = [
        purpose
        for purpose, username in users.items()
        if not _ACCOUNT_NAME.fullmatch(username)
    ]
    if invalid_users:
        raise RuntimeError(
            "History service usernames must contain only letters, digits, "
            "and underscores and cannot begin with a digit"
        )
    for purpose in ("ADMIN", "MAINTENANCE", "HEALTH"):
        password = os.getenv(f"CHAT_HISTORY_{purpose}_PASSWORD", "")
        token = os.getenv(f"CHAT_HISTORY_{purpose}_TOKEN", "")
        if not token and password.lower() in _INSECURE_PASSWORDS:
            raise RuntimeError(
                f"CHAT_HISTORY_{purpose}_PASSWORD must not be a default password"
            )

    version_responses: list[str] = []
    for raw in (True, False):
        try:
            version_responses.append(str(conn.getVersion(raw=raw)))
        except Exception as exc:  # noqa: BLE001 - connector errors vary by version.
            logger.debug("TigerGraph version endpoint failed (raw=%s): %s", raw, exc)
    version_text = "\n".join(version_responses)
    match = re.search(r"\b(\d+)\.(\d+)\.(\d+)\b", version_text)
    if not match or tuple(map(int, match.groups())) < (4, 2, 2):
        compact_version = re.sub(r"\s+", " ", version_text).strip()[:500]
        raise RuntimeError(
            "TigerGraph 4.2.2 or newer is required; version response was "
            f"{compact_version!r}"
        )


def _ensure_schema(conn: TigerGraphConnection, settings: HistorySettings) -> None:
    if settings.graph_name in _graph_names(conn):
        listing = _gsql(conn, f"USE GRAPH {settings.graph_name}\nls")
        if "- VERTEX ChatSearchTerm" not in listing:
            raise RuntimeError(
                f"{settings.graph_name} exists but is not the V2 history schema"
            )
        return
    schema = _render_for_graph(
        _SCHEMA_PATH.read_text(encoding="utf-8"), settings.graph_name
    )
    _gsql(conn, schema)


def _ensure_role(
    conn: TigerGraphConnection, graph: str, role: str, listing: str
) -> None:
    if role not in listing:
        _gsql(conn, f"CREATE ROLE {role} ON GRAPH {graph}")


def _ensure_roles_and_policies(
    conn: TigerGraphConnection, settings: HistorySettings
) -> None:
    graph = settings.graph_name
    listing = _gsql(conn, f"USE GRAPH {graph}\nSHOW ROLE")
    for role in (USER_ROLE, ADMIN_ROLE, MAINTENANCE_ROLE, HEALTH_ROLE):
        _ensure_role(conn, graph, role, listing)

    # TigerGraph 4.2 does not allow CREATE OR REPLACE FUNCTION while an
    # installed row policy references that function. A fully configured
    # policy set is already the desired idempotent state, so leave the
    # package/functions in place and continue with query installation/grants.
    policies = _gsql(conn, f"USE GRAPH {graph}\nSHOW ROW POLICY")
    if all(vertex in policies for vertex in _VERTICES):
        return

    try:
        _gsql(conn, "USE GLOBAL\nCREATE PACKAGE graphrag_history_security")
    except RuntimeError as exc:
        detail = str(exc).lower()
        # TigerGraph 4.2 may report an existing package as either an
        # "already exists" error or a generic "use a different name" error.
        if "exist" not in detail and "different name" not in detail:
            raise
    _gsql(
        conn,
        "USE GLOBAL\n"
        "CREATE OR REPLACE FUNCTION "
        "graphrag_history_security.owner_filter(STRING owner_role) "
        "RETURNS (BOOL) {\n"
        "  RETURN is_granted_to_current_roles(owner_role) "
        f'OR is_granted_to_current_roles("{ADMIN_ROLE}") '
        f'OR is_granted_to_current_roles("{MAINTENANCE_ROLE}") '
        'OR is_granted_to_current_roles("superuser");\n'
        "}",
    )
    _gsql(
        conn,
        "USE GLOBAL\n"
        "CREATE OR REPLACE FUNCTION "
        "graphrag_history_security.trace_filter(STRING owner_role) "
        "RETURNS (BOOL) {\n"
        "  RETURN is_granted_to_current_roles(owner_role) "
        f'OR is_granted_to_current_roles("{ADMIN_ROLE}") '
        f'OR is_granted_to_current_roles("{MAINTENANCE_ROLE}") '
        'OR is_granted_to_current_roles("superuser");\n'
        "}",
    )

    for vertex in _VERTICES:
        policy = (
            "graphrag_history_security.trace_filter"
            if vertex in {"ChatTrace", "ChatTraceStep"}
            else "graphrag_history_security.owner_filter"
        )
        _gsql(
            conn,
            f"USE GRAPH {graph}\nALTER VERTEX {vertex} IN GRAPH {graph} "
            f"SET ROW POLICY {policy} ON (owner_role)",
        )
    policies = _gsql(conn, f"USE GRAPH {graph}\nSHOW ROW POLICY")
    for vertex in _VERTICES:
        if vertex not in policies:
            raise RuntimeError(f"Missing row policy on {vertex}")


def _create_queries(conn: TigerGraphConnection, settings: HistorySettings) -> list[str]:
    names: list[str] = []
    for query_path in with_gsql(CHAT_HISTORY_QUERIES):
        path = _REPO_ROOT / query_path
        body = _render_for_graph(path.read_text(encoding="utf-8"), settings.graph_name)
        _gsql(
            conn,
            f"USE GRAPH {settings.graph_name}\nBEGIN\n{body}\nEND",
        )
        names.append(path.stem)
    return names


def _grant_queries(
    conn: TigerGraphConnection,
    graph: str,
    role: str,
    query_names: set[str],
) -> None:
    _gsql(
        conn,
        "GRANT EXECUTE ON QUERY "
        + ", ".join(sorted(query_names))
        + f" IN GRAPH {graph} TO {role}",
    )


def _grant_type_privileges(
    conn: TigerGraphConnection, settings: HistorySettings
) -> None:
    graph = settings.graph_name
    normal_vertices = ", ".join(_VERTICES[:4])
    trace_vertices = ", ".join(_VERTICES[4:])
    all_vertices = ", ".join(_VERTICES)
    all_edges = ", ".join(_EDGES)
    _gsql(
        conn,
        f"GRANT READ, CREATE, UPDATE, DELETE ON VERTEX {normal_vertices} "
        f"IN GRAPH {graph} TO {USER_ROLE}",
    )
    # TigerGraph treats INSERT as an upsert, so CREATE requires UPDATE on all
    # attributes; UPDATE and DELETE in turn depend on READ at the same scope.
    # The owner row policy remains the cross-user isolation boundary, and the
    # trace retrieval query additionally enforces the superuser role.
    _gsql(
        conn,
        f"GRANT READ, CREATE, UPDATE, DELETE ON VERTEX {trace_vertices} "
        f"IN GRAPH {graph} TO {USER_ROLE}",
    )
    _gsql(
        conn,
        f"GRANT READ, CREATE, DELETE ON EDGE {all_edges} "
        f"IN GRAPH {graph} TO {USER_ROLE}",
    )
    _gsql(
        conn,
        f"GRANT READ, CREATE, UPDATE, DELETE ON VERTEX {all_vertices} "
        f"IN GRAPH {graph} TO {ADMIN_ROLE}, {MAINTENANCE_ROLE}",
    )
    _gsql(
        conn,
        f"GRANT READ, CREATE, DELETE ON EDGE {all_edges} "
        f"IN GRAPH {graph} TO {ADMIN_ROLE}, {MAINTENANCE_ROLE}",
    )


def _assign_service_roles(
    conn: TigerGraphConnection, settings: HistorySettings
) -> None:
    graph = settings.graph_name
    assignments = {
        ADMIN_ROLE: os.environ["CHAT_HISTORY_ADMIN_USERNAME"],
        MAINTENANCE_ROLE: os.environ["CHAT_HISTORY_MAINTENANCE_USERNAME"],
        HEALTH_ROLE: os.environ["CHAT_HISTORY_HEALTH_USERNAME"],
    }
    for role, username in assignments.items():
        _gsql(
            conn,
            f"GRANT ROLE {role} ON GRAPH {graph} TO {username}",
        )


def bootstrap_history_graph(
    *,
    connection: TigerGraphConnection | None = None,
    settings: HistorySettings | None = None,
    validate_environment: bool = True,
) -> dict[str, Any]:
    settings = settings or HistorySettings.from_env()
    conn = connection or _admin_connection(settings)
    if validate_environment:
        logger.info("Validating TigerGraph version, authentication, and service users")
        _validate_environment(conn, settings)
    conn.graphname = settings.graph_name
    logger.info("Creating or validating history schema %s", settings.graph_name)
    _ensure_schema(conn, settings)
    logger.info("Creating roles and applying row policies")
    _ensure_roles_and_policies(conn, settings)
    logger.info("Creating history queries")
    query_names = _create_queries(conn, settings)
    logger.info("Installing %d history queries", len(query_names))
    install_query_set(conn, query_names, force=True)
    logger.info("Granting query-specific privileges")
    _grant_queries(conn, settings.graph_name, USER_ROLE, _USER_QUERIES)
    _grant_queries(conn, settings.graph_name, ADMIN_ROLE, _ADMIN_QUERIES)
    _grant_queries(
        conn,
        settings.graph_name,
        MAINTENANCE_ROLE,
        _MAINTENANCE_QUERIES,
    )
    _grant_queries(conn, settings.graph_name, HEALTH_ROLE, _HEALTH_QUERIES)
    logger.info("Granting type-scoped data privileges")
    _grant_type_privileges(conn, settings)
    logger.info("Assigning isolated service roles")
    _assign_service_roles(conn, settings)
    return {
        "graph": settings.graph_name,
        "queries": query_names,
        "roles": [
            USER_ROLE,
            ADMIN_ROLE,
            MAINTENANCE_ROLE,
            HEALTH_ROLE,
        ],
        "row_policies": list(_VERTICES),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Bootstrap TigerGraph chat history V2")
    parser.add_argument(
        "--skip-environment-validation",
        action="store_true",
        help="Test-only: skip TLS/auth/version/account validation",
    )
    args = parser.parse_args()
    logging.basicConfig(level=os.getenv("LOGLEVEL", "INFO"))
    print(
        bootstrap_history_graph(
            validate_environment=not args.skip_environment_validation
        )
    )


if __name__ == "__main__":
    main()
