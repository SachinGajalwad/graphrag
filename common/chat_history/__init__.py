"""TigerGraph-backed, principal-scoped chat history persistence."""

from .models import (
    ConversationPage,
    HistoryMessage,
    TraceEnvelope,
    TraceStep,
)
from .principal import HistoryPrincipal
from .repository import (
    AdminHistoryRepository,
    HistoryConfigurationError,
    HistoryConflictError,
    HistoryNotFoundError,
    HistoryPayloadTooLargeError,
    HistoryRepositoryError,
    HistoryUnavailableError,
    MaintenanceHistoryRepository,
    PrincipalHistoryRepository,
    check_history_health,
    create_admin_history_repository,
    create_history_connection,
    create_history_repository,
    create_job_history_connection,
    create_maintenance_history_repository,
)

__all__ = [
    "AdminHistoryRepository",
    "ConversationPage",
    "HistoryConfigurationError",
    "HistoryConflictError",
    "HistoryMessage",
    "HistoryNotFoundError",
    "HistoryPayloadTooLargeError",
    "HistoryPrincipal",
    "HistoryRepositoryError",
    "HistoryUnavailableError",
    "MaintenanceHistoryRepository",
    "PrincipalHistoryRepository",
    "TraceEnvelope",
    "TraceStep",
    "check_history_health",
    "create_admin_history_repository",
    "create_history_connection",
    "create_history_repository",
    "create_job_history_connection",
    "create_maintenance_history_repository",
]
