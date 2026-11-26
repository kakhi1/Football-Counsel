"""
Football Counsel — 5-Stage Multi-Agent Forecasting & Match Intelligence Package
"""

from agents.model_router import (
    TIER_LITE,
    TIER_FLASH,
    TIER_PRO,
    generate_tiered_completion,
    get_primary_model_name,
)
from agents.quant_engine import (
    compute_signal_profile,
    compute_dynamic_ratings_from_matches,
    build_dixon_coles_matrix,
    forecast_match_ensemble,
    compute_rps,
    compute_brier_score,
    compute_log_loss,
    run_walk_forward_audit,
)
from agents.subagents import (
    SignalExtractionAgent,
    QuantForecastAgent,
    TacticalMatchupAgent,
    PreMatchContextAgent,
    CalibrationValidatorAgent,
)
from agents.orchestrator import (
    HeadOfAnalyticsOrchestrator,
    log_forecast_to_ledger,
    ensure_prediction_ledger_table,
)
from agents.tracer import (
    TRACE_OFF,
    TRACE_SUMMARY,
    TRACE_VERBOSE,
    TraceSession,
    trace_session,
    trace_step,
    trace_event,
    set_trace_level,
    get_active_session,
    parse_trace_level,
)

__all__ = [
    "TIER_LITE",
    "TIER_FLASH",
    "TIER_PRO",
    "generate_tiered_completion",
    "get_primary_model_name",
    "compute_signal_profile",
    "compute_dynamic_ratings_from_matches",
    "build_dixon_coles_matrix",
    "forecast_match_ensemble",
    "compute_rps",
    "compute_brier_score",
    "compute_log_loss",
    "run_walk_forward_audit",
    "SignalExtractionAgent",
    "QuantForecastAgent",
    "TacticalMatchupAgent",
    "PreMatchContextAgent",
    "CalibrationValidatorAgent",
    "HeadOfAnalyticsOrchestrator",
    "log_forecast_to_ledger",
    "ensure_prediction_ledger_table",
    "TRACE_OFF",
    "TRACE_SUMMARY",
    "TRACE_VERBOSE",
    "TraceSession",
    "trace_session",
    "trace_step",
    "trace_event",
    "set_trace_level",
    "get_active_session",
    "parse_trace_level",
]
