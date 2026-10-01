"""Application configuration loaded from environment variables."""
import os
from functools import lru_cache

from dotenv import load_dotenv

load_dotenv()


class Settings:
    def __init__(self) -> None:
        self.encryption_key: str = os.getenv("ENCRYPTION_KEY", "")
        self.sqlite_path: str = os.getenv("SQLITE_PATH", "app.db")
        self.allowed_origins: list[str] = [
            o.strip() for o in os.getenv("ALLOWED_ORIGINS", "http://localhost:3000").split(",") if o.strip()
        ]
        # Set only by the packaged Windows host.  Web/Docker deployments keep
        # the existing API contract and do not require this local bearer token.
        self.desktop_token: str = os.getenv("VSB_DESKTOP_TOKEN", "")
        self.desktop_frontend_dir: str = os.getenv("VSB_FRONTEND_DIR", "")
        self.safe_mode: bool = os.getenv("VSB_SAFE_MODE", "false").lower() in {
            "1", "true", "yes", "on",
        }
        self.roadmap_features_default_enabled: bool = os.getenv(
            "VSB_ROADMAP_FEATURES_DEFAULT_ENABLED", "false"
        ).lower() in {"1", "true", "yes", "on"}
        self.daily_workspace_v3_enabled: bool = os.getenv(
            "DAILY_WORKSPACE_V3_ENABLED", "false"
        ).lower() in {"1", "true", "yes", "on"}
        self.result_workbench_enabled: bool = os.getenv(
            "RESULT_WORKBENCH_ENABLED", "false"
        ).lower() in {"1", "true", "yes", "on"}
        self.query_parameters_enabled: bool = os.getenv(
            "QUERY_PARAMETERS_ENABLED", "false"
        ).lower() in {"1", "true", "yes", "on"}
        self.query_accuracy_gate_enabled: bool = os.getenv(
            "QUERY_ACCURACY_GATE_ENABLED", "false"
        ).lower() in {"1", "true", "yes", "on"}
        self.query_accuracy_observation_enabled: bool = os.getenv(
            "QUERY_ACCURACY_OBSERVATION_ENABLED", "false"
        ).lower() in {"1", "true", "yes", "on"}
        self.query_accuracy_exact_timeout_seconds: int = max(
            1,
            min(
                30,
                int(os.getenv(
                    "QUERY_ACCURACY_EXACT_TIMEOUT_SECONDS", "30"
                )),
            ),
        )
        self.query_accuracy_workers: int = max(
            1,
            min(
                4,
                int(os.getenv("QUERY_ACCURACY_WORKERS", "2")),
            ),
        )
        self.query_performance_lab_enabled: bool = os.getenv(
            "QUERY_PERFORMANCE_LAB_ENABLED", "false"
        ).lower() in {"1", "true", "yes", "on"}
        self.query_history_v2_enabled: bool = os.getenv(
            "QUERY_HISTORY_V2_ENABLED", "false"
        ).lower() in {"1", "true", "yes", "on"}
        self.query_automation_enabled: bool = os.getenv(
            "QUERY_AUTOMATION_ENABLED", "false"
        ).lower() in {"1", "true", "yes", "on"}
        self.query_automation_production_enabled: bool = os.getenv(
            "QUERY_AUTOMATION_PRODUCTION_ENABLED", "false"
        ).lower() in {"1", "true", "yes", "on"}
        self.automation_output_dir: str = os.getenv(
            "AUTOMATION_OUTPUT_DIR", "automation-exports"
        )
        self.global_navigation_enabled: bool = os.getenv(
            "GLOBAL_NAVIGATION_ENABLED", "false"
        ).lower() in {"1", "true", "yes", "on"}
        self.team_query_library_enabled: bool = os.getenv(
            "TEAM_QUERY_LIBRARY_ENABLED", "false"
        ).lower() in {"1", "true", "yes", "on"}
        self.team_identity_mode: str = os.getenv(
            "TEAM_IDENTITY_MODE", "none"
        ).strip().lower()
        self.team_library_draft_delete_retention_days: int = max(
            1,
            min(
                3_650,
                int(os.getenv(
                    "TEAM_LIBRARY_DRAFT_DELETE_RETENTION_DAYS", "30"
                )),
            ),
        )
        self.team_library_published_delete_retention_days: int = max(
            self.team_library_draft_delete_retention_days,
            min(
                3_650,
                int(os.getenv(
                    "TEAM_LIBRARY_PUBLISHED_DELETE_RETENTION_DAYS", "365"
                )),
            ),
        )
        self.team_library_team_delete_retention_days: int = max(
            1,
            min(
                3_650,
                int(os.getenv(
                    "TEAM_LIBRARY_TEAM_DELETE_RETENTION_DAYS", "365"
                )),
            ),
        )
        self.team_library_audit_retention_days: int = max(
            30,
            min(
                3_650,
                int(os.getenv(
                    "TEAM_LIBRARY_AUDIT_RETENTION_DAYS", "365"
                )),
            ),
        )
        self.complex_visual_sql_enabled: bool = os.getenv(
            "COMPLEX_VISUAL_SQL_ENABLED", "false"
        ).lower() in {"1", "true", "yes", "on"}
        self.sp_regression_testing_enabled: bool = os.getenv(
            "SP_REGRESSION_TESTING_ENABLED", "false"
        ).lower() in {"1", "true", "yes", "on"}
        self.sp_regression_value_assertions_enabled: bool = os.getenv(
            "SP_REGRESSION_VALUE_ASSERTIONS_ENABLED", "false"
        ).lower() in {"1", "true", "yes", "on"}
        self.query_performance_actual_plan_enabled: bool = os.getenv(
            "QUERY_PERFORMANCE_ACTUAL_PLAN_ENABLED", "false"
        ).lower() in {"1", "true", "yes", "on"}
        self.query_performance_max_plan_bytes: int = max(
            64_000,
            min(
                100_000_000,
                int(os.getenv(
                    "QUERY_PERFORMANCE_MAX_PLAN_BYTES", "10485760"
                )),
            ),
        )
        self.query_performance_max_operators: int = max(
            100,
            min(
                1_000_000,
                int(os.getenv(
                    "QUERY_PERFORMANCE_MAX_OPERATORS", "100000"
                )),
            ),
        )
        self.query_performance_estimated_timeout_seconds: int = max(
            1,
            min(
                60,
                int(os.getenv(
                    "QUERY_PERFORMANCE_ESTIMATED_TIMEOUT_SECONDS", "15"
                )),
            ),
        )
        self.query_performance_actual_timeout_seconds: int = max(
            1,
            min(
                300,
                int(os.getenv(
                    "QUERY_PERFORMANCE_ACTUAL_TIMEOUT_SECONDS", "60"
                )),
            ),
        )
        self.query_performance_query_store_days: int = max(
            1,
            min(
                365,
                int(os.getenv(
                    "QUERY_PERFORMANCE_QUERY_STORE_DAYS", "30"
                )),
            ),
        )
        self.query_performance_max_intervals: int = max(
            1,
            min(
                10_000,
                int(os.getenv(
                    "QUERY_PERFORMANCE_MAX_INTERVALS", "1000"
                )),
            ),
        )
        self.query_performance_history_retention_days: int = max(
            1,
            min(
                365,
                int(os.getenv(
                    "QUERY_PERFORMANCE_HISTORY_RETENTION_DAYS", "30"
                )),
            ),
        )
        self.query_performance_history_max_runs: int = max(
            1,
            min(
                1_000,
                int(os.getenv(
                    "QUERY_PERFORMANCE_HISTORY_MAX_RUNS", "200"
                )),
            ),
        )
        self.workspace_max_payload_bytes: int = max(
            64_000,
            min(
                2_500_000,
                int(os.getenv("WORKSPACE_MAX_PAYLOAD_BYTES", "2500000")),
            ),
        )
        self.workspace_max_retained: int = max(
            1, min(500, int(os.getenv("WORKSPACE_MAX_RETAINED", "500")))
        )
        self.workspace_checkpoint_retention: int = max(
            1, min(100, int(os.getenv("WORKSPACE_CHECKPOINT_RETENTION", "20")))
        )
        self.max_query_rows: int = int(os.getenv("MAX_QUERY_ROWS", "1000"))
        self.query_timeout_seconds: int = int(os.getenv("QUERY_TIMEOUT_SECONDS", "30"))
        self.max_query_result_bytes: int = int(
            os.getenv("MAX_QUERY_RESULT_BYTES", "5000000")
        )
        self.max_query_cell_bytes: int = int(
            os.getenv("MAX_QUERY_CELL_BYTES", "500000")
        )
        self.max_query_cells: int = int(os.getenv("MAX_QUERY_CELLS", "100000"))
        self.result_export_dir: str = os.getenv(
            "RESULT_EXPORT_DIR", "./data/result-exports"
        )
        self.result_export_max_rows: int = max(
            1, min(100_000, int(os.getenv("RESULT_EXPORT_MAX_ROWS", "100000")))
        )
        self.result_export_max_bytes: int = max(
            1_000_000,
            min(
                500_000_000,
                int(os.getenv("RESULT_EXPORT_MAX_BYTES", "52428800")),
            ),
        )
        self.sp_viewer_v2_enabled: bool = os.getenv("SP_VIEWER_V2", "false").lower() in {
            "1", "true", "yes", "on",
        }
        self.tsql_parser_url: str = os.getenv(
            "TSQL_PARSER_URL", "http://127.0.0.1:8010"
        ).rstrip("/")
        self.query_parser_timeout_seconds: int = int(
            os.getenv("QUERY_PARSER_TIMEOUT_SECONDS", "10")
        )
        self.sp_viewer_parser_timeout_seconds: int = int(
            os.getenv("SP_VIEWER_PARSER_TIMEOUT_SECONDS", "10")
        )
        self.sp_viewer_cache_ttl_seconds: int = int(
            os.getenv("SP_VIEWER_CACHE_TTL_SECONDS", "300")
        )
        self.sp_viewer_cache_size: int = int(os.getenv("SP_VIEWER_CACHE_SIZE", "128"))
        self.sp_profiler_enabled: bool = os.getenv(
            "SP_PROFILER_ENABLED", "true"
        ).lower() in {"1", "true", "yes", "on"}
        self.sp_profiler_allow_commit: bool = os.getenv(
            "SP_PROFILER_ALLOW_COMMIT", "false"
        ).lower() in {"1", "true", "yes", "on"}
        self.sp_profiler_allow_terminate: bool = os.getenv(
            "SP_PROFILER_ALLOW_TERMINATE", "false"
        ).lower() in {"1", "true", "yes", "on"}
        self.sp_profiler_admin_principals: list[str] = [
            value.strip().casefold()
            for value in os.getenv("PROFILER_ADMIN_PRINCIPALS", "").split(",")
            if value.strip()
        ]
        self.sp_profiler_max_execution_seconds: int = max(
            1, min(86_400, int(os.getenv("SP_PROFILER_MAX_EXECUTION_SECONDS", "300")))
        )
        self.sp_profiler_history_retention_days: int = max(
            1, int(os.getenv("SP_PROFILER_HISTORY_RETENTION_DAYS", "30"))
        )
        self.sp_profiler_history_max_runs: int = max(
            1, int(os.getenv("SP_PROFILER_HISTORY_MAX_RUNS", "200"))
        )
        self.sp_profiler_max_statements: int = max(
            100, int(os.getenv("SP_PROFILER_MAX_STATEMENTS", "100000"))
        )
        self.sp_profiler_max_plan_bytes: int = max(
            64_000, int(os.getenv("SP_PROFILER_MAX_PLAN_BYTES", "10485760"))
        )
        self.sp_profiler_sample_interval_ms: int = max(
            100, min(5_000, int(os.getenv("SP_PROFILER_SAMPLE_INTERVAL_MS", "250")))
        )
        self.sp_profiler_workers: int = max(
            1, min(4, int(os.getenv("SP_PROFILER_WORKERS", "2")))
        )
        self.schema_explorer_enabled: bool = os.getenv(
            "SCHEMA_EXPLORER_ENABLED", "false"
        ).lower() in {"1", "true", "yes", "on"}
        self.schema_explorer_cache_ttl_seconds: int = int(
            os.getenv("SCHEMA_EXPLORER_CACHE_TTL_SECONDS", "300")
        )
        self.schema_explorer_snapshot_retention: int = int(
            os.getenv("SCHEMA_EXPLORER_SNAPSHOT_RETENTION", "20")
        )
        self.schema_explorer_snapshot_retention_days: int = int(
            os.getenv("SCHEMA_EXPLORER_SNAPSHOT_RETENTION_DAYS", "30")
        )
        self.schema_explorer_max_graph_nodes: int = int(
            os.getenv("SCHEMA_EXPLORER_MAX_GRAPH_NODES", "500")
        )
        self.schema_explorer_max_graph_edges: int = int(
            os.getenv("SCHEMA_EXPLORER_MAX_GRAPH_EDGES", "1500")
        )
        self.schema_explorer_initial_graph_nodes: int = int(
            os.getenv("SCHEMA_EXPLORER_INITIAL_GRAPH_NODES", "13")
        )
        self.schema_explorer_max_expand_nodes: int = int(
            os.getenv("SCHEMA_EXPLORER_MAX_EXPAND_NODES", "100")
        )
        self.schema_explorer_refresh_timeout_seconds: int = int(
            os.getenv("SCHEMA_EXPLORER_REFRESH_TIMEOUT_SECONDS", "120")
        )
        self.schema_explorer_profiling_enabled: bool = os.getenv(
            "SCHEMA_EXPLORER_PROFILING_ENABLED", "false"
        ).lower() in {"1", "true", "yes", "on"}
        self.schema_explorer_sample_values_enabled: bool = os.getenv(
            "SCHEMA_EXPLORER_SAMPLE_VALUES_ENABLED", "false"
        ).lower() in {"1", "true", "yes", "on"}
        self.schema_explorer_profile_timeout_seconds: int = int(
            os.getenv("SCHEMA_EXPLORER_PROFILE_TIMEOUT_SECONDS", "5")
        )
        self.schema_explorer_profile_sample_rows: int = int(
            os.getenv("SCHEMA_EXPLORER_PROFILE_SAMPLE_ROWS", "10000")
        )
        self.schema_explorer_search_rate_per_minute: int = int(
            os.getenv("SCHEMA_EXPLORER_SEARCH_RATE_PER_MINUTE", "120")
        )
        self.schema_explorer_export_rate_per_minute: int = int(
            os.getenv("SCHEMA_EXPLORER_EXPORT_RATE_PER_MINUTE", "10")
        )
        self.schema_explorer_profile_rate_per_five_minutes: int = int(
            os.getenv("SCHEMA_EXPLORER_PROFILE_RATE_PER_FIVE_MINUTES", "5")
        )
        self.schema_explorer_refresh_rate_per_five_minutes: int = int(
            os.getenv("SCHEMA_EXPLORER_REFRESH_RATE_PER_FIVE_MINUTES", "2")
        )
        self.schema_explorer_sharing_enabled: bool = os.getenv(
            "SCHEMA_EXPLORER_SHARING_ENABLED", "true"
        ).lower() in {"1", "true", "yes", "on"}
        self.schema_explorer_telemetry_enabled: bool = os.getenv(
            "SCHEMA_EXPLORER_TELEMETRY_ENABLED", "true"
        ).lower() in {"1", "true", "yes", "on"}
        self.schema_explorer_sensitive_patterns: list[str] = [
            value.strip().lower()
            for value in os.getenv(
                "SCHEMA_EXPLORER_SENSITIVE_PATTERNS",
                "password,passwd,secret,token,api_key,apikey,ssn,national_insurance,credit_card,card_number,cvv,health,medical",
            ).split(",")
            if value.strip()
        ]
        self.ai_assistant_enabled: bool = os.getenv(
            "AI_ASSISTANT_ENABLED", "false"
        ).lower() in {"1", "true", "yes", "on"}
        self.ai_grounded_assistant_enabled: bool = os.getenv(
            "AI_GROUNDED_ASSISTANT_ENABLED", "false"
        ).lower() in {"1", "true", "yes", "on"}
        self.ai_read_query_enabled: bool = os.getenv(
            "AI_READ_QUERY_ENABLED", "false"
        ).lower() in {"1", "true", "yes", "on"}
        self.ai_grounding_max_characters: int = max(
            20_000, int(os.getenv("AI_GROUNDING_MAX_CHARACTERS", "200000"))
        )
        self.ai_grounding_max_tool_rounds: int = max(
            1, min(6, int(os.getenv("AI_GROUNDING_MAX_TOOL_ROUNDS", "6")))
        )
        self.ai_read_query_timeout_seconds: int = max(
            1, int(os.getenv("AI_READ_QUERY_TIMEOUT_SECONDS", "15"))
        )
        self.ai_read_query_max_rows: int = max(
            1, min(1000, int(os.getenv("AI_READ_QUERY_MAX_ROWS", "200")))
        )
        self.ai_read_query_max_result_bytes: int = max(
            10_000, int(os.getenv("AI_READ_QUERY_MAX_RESULT_BYTES", "1000000"))
        )
        self.ai_read_query_share_max_rows: int = max(
            1, min(200, int(os.getenv("AI_READ_QUERY_SHARE_MAX_ROWS", "50")))
        )
        self.ai_read_query_share_max_bytes: int = max(
            1_000, int(os.getenv("AI_READ_QUERY_SHARE_MAX_BYTES", "100000"))
        )
        self.ai_read_query_approval_seconds: int = max(
            30, min(3600, int(os.getenv("AI_READ_QUERY_APPROVAL_SECONDS", "300")))
        )
        self.ai_history_retention_days: int = max(
            1, int(os.getenv("AI_HISTORY_RETENTION_DAYS", "30"))
        )
        self.ai_max_concurrent_per_principal: int = max(
            1, int(os.getenv("AI_MAX_CONCURRENT_PER_PRINCIPAL", "1"))
        )
        self.ai_rate_limit_per_minute: int = max(
            1, int(os.getenv("AI_RATE_LIMIT_PER_MINUTE", "10"))
        )
        self.ai_daily_request_limit: int = max(
            1, int(os.getenv("AI_DAILY_REQUEST_LIMIT", "200"))
        )
        self.ai_request_timeout_seconds: int = max(
            10, int(os.getenv("AI_REQUEST_TIMEOUT_SECONDS", "90"))
        )
        self.ai_allowed_custom_hosts: list[str] = [
            value.strip().casefold()
            for value in os.getenv("AI_ALLOWED_CUSTOM_HOSTS", "").split(",")
            if value.strip()
        ]
        self.openai_api_key: str = os.getenv("OPENAI_API_KEY", "")
        self.openai_base_url: str = os.getenv(
            "OPENAI_BASE_URL", "https://api.openai.com/v1"
        ).rstrip("/")
        self.anthropic_api_key: str = os.getenv("ANTHROPIC_API_KEY", "")
        self.anthropic_base_url: str = os.getenv(
            "ANTHROPIC_BASE_URL", "https://api.anthropic.com"
        ).rstrip("/")
        self.gemini_api_key: str = os.getenv(
            "GEMINI_API_KEY", os.getenv("GOOGLE_API_KEY", "")
        )
        self.gemini_base_url: str = os.getenv("GEMINI_BASE_URL", "").rstrip("/")
        self.github_models_token: str = os.getenv(
            "GITHUB_MODELS_TOKEN", os.getenv("GITHUB_TOKEN", "")
        )
        self.github_models_endpoint: str = os.getenv(
            "GITHUB_MODELS_ENDPOINT", "https://models.github.ai/inference"
        ).rstrip("/")
        self.meta_api_key: str = os.getenv("META_API_KEY", "")
        self.meta_api_base_url: str = os.getenv(
            "META_API_BASE_URL", "https://api.llama.com/compat/v1"
        ).rstrip("/")
        self.azure_openai_api_key: str = os.getenv("AZURE_OPENAI_API_KEY", "")
        self.azure_openai_endpoint: str = os.getenv(
            "AZURE_OPENAI_ENDPOINT", ""
        ).rstrip("/")
        self.azure_openai_deployment: str = os.getenv(
            "AZURE_OPENAI_DEPLOYMENT", ""
        )
        self.azure_openai_api_version: str = os.getenv(
            "AZURE_OPENAI_API_VERSION", ""
        )
        self.observability_enabled: bool = os.getenv(
            "OBSERVABILITY_ENABLED", "true"
        ).lower() in {"1", "true", "yes", "on"}
        self.observability_raw_retention_days: int = max(
            1, int(os.getenv("OBSERVABILITY_RAW_RETENTION_DAYS", "90"))
        )
        self.observability_aggregate_retention_days: int = max(
            self.observability_raw_retention_days,
            int(os.getenv("OBSERVABILITY_AGGREGATE_RETENTION_DAYS", "400")),
        )
        self.background_task_workers: int = max(
            1, min(4, int(os.getenv("BACKGROUND_TASK_WORKERS", "2")))
        )
        self.query_run_ttl_seconds: int = max(
            60, int(os.getenv("QUERY_RUN_TTL_SECONDS", "300"))
        )
        self.query_run_page_size: int = max(
            10, min(500, int(os.getenv("QUERY_RUN_PAGE_SIZE", "100")))
        )
        self.large_database_object_threshold: int = max(
            100, int(os.getenv("LARGE_DATABASE_OBJECT_THRESHOLD", "1000"))
        )
        self.large_database_column_threshold: int = max(
            1000, int(os.getenv("LARGE_DATABASE_COLUMN_THRESHOLD", "20000"))
        )
        self.catalogue_page_size: int = max(
            25, min(500, int(os.getenv("CATALOGUE_PAGE_SIZE", "100")))
        )
        self.app_version: str = os.getenv("VSB_APP_VERSION", "1.0.0")
        self.backup_directory: str = os.getenv("VSB_BACKUP_DIRECTORY", "")
        self.managed_backup_enabled: bool = os.getenv(
            "VSB_MANAGED_BACKUP_ENABLED",
            "true" if self.desktop_token else "false",
        ).lower() in {"1", "true", "yes", "on"}
        self.update_feed_url: str = os.getenv("VSB_UPDATE_FEED_URL", "")
        self.update_publisher: str = os.getenv(
            "VSB_UPDATE_PUBLISHER", "Visual SQL Builder Team"
        )

        if not self.encryption_key:
            raise RuntimeError(
                "ENCRYPTION_KEY is not set. Generate one with:\n"
                '  python -c "import base64,secrets; print(base64.urlsafe_b64encode(secrets.token_bytes(32)).decode())"'
            )


@lru_cache
def get_settings() -> Settings:
    return Settings()
