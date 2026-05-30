"""Streamlit dashboard for P2 restaurant timing analysis.

The dashboard reads CSV exports from run_manager_view.py. It makes workflow
step delay the primary operational lens and keeps planned timeline lateness as
supporting schedule-impact context.
"""

from __future__ import annotations

import json
import math
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

import pandas as pd
import streamlit as st

try:
    import plotly.graph_objects as go
    from plotly.subplots import make_subplots
except ImportError:  # pragma: no cover - Streamlit fallback is enough locally.
    go = None
    make_subplots = None


PROJECT_DIR = Path(__file__).resolve().parent
OUTPUT_DIR = PROJECT_DIR / "outputs"

OUTPUT_FILES = {
    "delivery_case_file": OUTPUT_DIR / "p2_step_timing_loss_delivery_case_file.csv",
    "workflow_ledger": OUTPUT_DIR / "p2_workflow_step_timing_ledger.csv",
    "workflow_ledger_sample": OUTPUT_DIR / "p2_workflow_step_timing_ledger_sample.csv",
    "workflow_group_rollup": OUTPUT_DIR / "p2_workflow_step_timing_group_rollup.csv",
    "workflow_step_rollup": OUTPUT_DIR / "p2_workflow_step_timing_step_rollup.csv",
    "operator_drilldown": OUTPUT_DIR / "p2_step_timing_loss_operator_drilldown.csv",
    "operator_lookup": OUTPUT_DIR / "p2_fulfillment_operator_lookup.csv",
}

METADATA_PATH = OUTPUT_DIR / "p2_step_timing_loss_metadata.json"
REFRESH_LOG_PATH = OUTPUT_DIR / "dashboard_refresh.log"
SELECT_ALL_OPTION = "Select All"
GROUP_KEYS = [
    "partner_site_name",
    "partner_name",
    "loading_type_label",
    "order_placement_type_candidate",
]
CHART_FONT_SIZE = 16
CHART_TICK_FONT_SIZE = 15
CHART_AXIS_TITLE_FONT_SIZE = 17
CHART_LEGEND_FONT_SIZE = 15
CHART_HOVER_FONT_SIZE = 15
CHART_ANNOTATION_FONT_SIZE = 17


def apply_chart_readability(fig: go.Figure) -> go.Figure:
    fig.update_layout(
        font={"size": CHART_FONT_SIZE},
        legend={"font": {"size": CHART_LEGEND_FONT_SIZE}},
        hoverlabel={"font": {"size": CHART_HOVER_FONT_SIZE}},
    )
    fig.update_xaxes(
        tickfont={"size": CHART_TICK_FONT_SIZE},
        title_font={"size": CHART_AXIS_TITLE_FONT_SIZE},
    )
    fig.update_yaxes(
        tickfont={"size": CHART_TICK_FONT_SIZE},
        title_font={"size": CHART_AXIS_TITLE_FONT_SIZE},
    )
    fig.update_annotations(font_size=CHART_ANNOTATION_FONT_SIZE)
    return fig


def render_plotly_chart(fig: go.Figure, **kwargs: object) -> None:
    kwargs.setdefault("width", "stretch")
    st.plotly_chart(apply_chart_readability(fig), **kwargs)


def inject_dashboard_style() -> None:
    st.markdown(
        """
        <style>
        .block-container {
            max-width: 1500px;
            padding-top: 2.1rem;
            padding-bottom: 3rem;
        }
        h1 {
            font-size: 2rem !important;
            line-height: 1.14 !important;
            letter-spacing: 0 !important;
            margin-bottom: 0.35rem !important;
        }
        h2 {
            font-size: 1.45rem !important;
            line-height: 1.22 !important;
            letter-spacing: 0 !important;
            margin-top: 1.65rem !important;
            margin-bottom: 0.35rem !important;
        }
        h3 {
            font-size: 1.12rem !important;
            line-height: 1.25 !important;
            letter-spacing: 0 !important;
            margin-top: 1.25rem !important;
        }
        [data-testid="stCaptionContainer"] {
            color: #9ca3af;
        }
        [data-testid="stSidebar"] {
            background: #242633;
        }
        [data-testid="stSidebar"] h2,
        [data-testid="stSidebar"] h3 {
            font-size: 0.98rem !important;
            margin-top: 1rem !important;
        }
        [data-testid="stMetric"] {
            padding: 0.15rem 0 0.2rem 0;
        }
        [data-testid="stMetricLabel"] {
            color: #a8b0bf;
        }
        [data-testid="stMetricValue"] {
            letter-spacing: 0 !important;
        }
        [data-baseweb="tag"] {
            background-color: rgba(148, 163, 184, 0.24) !important;
            border: 1px solid rgba(148, 163, 184, 0.22) !important;
            color: #e5e7eb !important;
        }
        [data-baseweb="tag"] span {
            color: #e5e7eb !important;
        }
        [data-testid="stDataFrame"] {
            border-radius: 8px;
            overflow: hidden;
        }
        [data-testid="stAlert"] {
            border-radius: 8px;
        }
        div[data-testid="stExpander"] {
            border-radius: 8px;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def page_header(title: str, caption: str) -> None:
    st.title(title)
    st.caption(caption)


def page_header_with_debug_toggle(title: str, caption: str, key: str, help_text: str) -> bool:
    header_cols = st.columns([0.78, 0.22], vertical_alignment="top")
    with header_cols[0]:
        page_header(title, caption)
    with header_cols[1]:
        with st.container(horizontal=True, horizontal_alignment="right", vertical_alignment="top"):
            return bool(
                st.toggle(
                    "Advanced mode",
                    value=False,
                    key=key,
                    help=help_text,
                )
            )


def compact_table_height(row_count: int, max_height: int = 420, min_height: int = 135) -> int:
    return min(max_height, max(min_height, 38 * max(row_count, 1) + 54))

RUNNER_IDENTIFIER_SPECS = [
    {
        "role": "Pickup task claimed by user",
        "column": "task_partner_pickup_claimed_by_user_id",
        "related_timing_segment": "Partner prep complete -> runner on site",
        "note": "Best available task-owner clue for runner dispatch and arrival timing.",
    },
    {
        "role": "Pickup task completed by user",
        "column": "task_partner_pickup_completed_by_user_id",
        "related_timing_segment": "Runner on site -> runner pickup complete",
        "note": "Best available task-owner clue for pickup completion timing.",
    },
    {
        "role": "Pickup completed by user",
        "column": "pick_completed_by_user_id",
        "related_timing_segment": "Runner pickup complete",
        "note": "Delivery-intent pickup completion actor when populated.",
    },
    {
        "role": "Load task claimed by user",
        "column": "task_load_claimed_by_user_id",
        "related_timing_segment": "Loading option available -> loaded or summoned",
        "note": "Task-owner clue for load work when task data is populated.",
    },
    {
        "role": "Load task completed by user",
        "column": "task_load_completed_by_user_id",
        "related_timing_segment": "Loaded / load completed",
        "note": "Task-owner clue for load completion timing.",
    },
    {
        "role": "Load operator user",
        "column": "load_operator_user_id",
        "related_timing_segment": "Loading execution",
        "note": "Loading context from the delivery row; not necessarily the full runner identity.",
    },
    {
        "role": "Portal user",
        "column": "portal_user_id",
        "related_timing_segment": "Order placement context",
        "note": "Portal actor context when populated.",
    },
    {
        "role": "Prep completed by user",
        "column": "prep_completed_by_user_id",
        "related_timing_segment": "Food marked ready",
        "note": "Prep completion actor context; not a runner assignment by itself.",
    },
]

CRITICAL_PATH_EVENT_SPECS = [
    {
        "event_name": "order_created",
        "event_label": "Order created",
        "column": "time_order_created_local",
        "sequence": 10,
    },
    {
        "event_name": "order_placing_started",
        "event_label": "Order placing started",
        "column": "time_order_placing_started_local",
        "sequence": 20,
    },
    {
        "event_name": "order_placing_completed",
        "event_label": "Order placing completed",
        "column": "time_order_placing_completed_local",
        "sequence": 30,
    },
    {
        "event_name": "pickup_started",
        "event_label": "Pickup started",
        "column": "time_partner_pickup_started_local",
        "sequence": 40,
    },
    {
        "event_name": "pickup_arrived",
        "event_label": "Pickup arrived",
        "column": "time_partner_pickup_arrived_local",
        "sequence": 50,
    },
    {
        "event_name": "pickup_completed",
        "event_label": "Pickup completed",
        "column": "time_partner_pickup_completed_local",
        "sequence": 60,
    },
    {
        "event_name": "ready_to_load",
        "event_label": "Ready to load",
        "column": "time_ready_to_load_candidate_local",
        "sequence": 70,
    },
    {
        "event_name": "prep_completed",
        "event_label": "Prep completed",
        "column": "time_prep_completed_local",
        "sequence": 80,
    },
    {
        "event_name": "load_started",
        "event_label": "Load started",
        "column": "time_load_started_local",
        "sequence": 90,
    },
    {
        "event_name": "began_preflight",
        "event_label": "Began preflight",
        "column": "time_began_preflight_local",
        "sequence": 100,
    },
    {
        "event_name": "launched",
        "event_label": "Launched",
        "column": "time_launched_local",
        "sequence": 110,
    },
    {
        "event_name": "load_completed",
        "event_label": "Load completed",
        "column": "time_load_completed_local",
        "sequence": 120,
    },
    {
        "event_name": "delivered",
        "event_label": "Delivered",
        "column": "time_delivered_local",
        "sequence": 130,
    },
]

DIAGNOSTIC_INTERVAL_SPECS = [
    {
        "interval_name": "order_created_to_prep_completed",
        "interval_label": "Order created -> prep completed",
        "start_event_name": "order_created",
        "end_event_name": "prep_completed",
        "start_column": "time_order_created_local",
        "end_column": "time_prep_completed_local",
        "critical_path_state_group": "Partner prep or readiness",
        "workflow_scope": "All order paths",
        "row_sequence": 10,
        "specificity_rank": 10,
        "assignment_note": "Broad parent interval; often overlaps pickup/on-site work.",
    },
    {
        "interval_name": "order_placing_started_to_completed",
        "interval_label": "Manual order placement",
        "start_event_name": "order_placing_started",
        "end_event_name": "order_placing_completed",
        "start_column": "time_order_placing_started_local",
        "end_column": "time_order_placing_completed_local",
        "critical_path_state_group": "Order intake or order placement",
        "workflow_scope": "Human API / Manual when timestamps exist",
        "row_sequence": 15,
        "specificity_rank": 70,
        "assignment_note": "Path-specific manual ordering interval; not present for all workflows.",
    },
    {
        "interval_name": "pickup_started_to_arrived",
        "interval_label": "Pickup started -> arrived",
        "start_event_name": "pickup_started",
        "end_event_name": "pickup_arrived",
        "start_column": "time_partner_pickup_started_local",
        "end_column": "time_partner_pickup_arrived_local",
        "critical_path_state_group": "Runner travel to partner",
        "workflow_scope": "All order paths when pickup task timestamps exist",
        "row_sequence": 20,
        "specificity_rank": 80,
        "assignment_note": "Runner travel / claim-to-arrival diagnostic interval.",
    },
    {
        "interval_name": "prep_completed_to_pickup_arrived",
        "interval_label": "Partner prep complete -> runner on site",
        "start_event_name": "prep_completed",
        "end_event_name": "pickup_arrived",
        "start_column": "time_prep_completed_local",
        "end_column": "time_partner_pickup_arrived_local",
        "critical_path_state_group": "Runner arrival after prep complete",
        "workflow_scope": "Runner workflows when prep completion and pickup arrival timestamps exist",
        "row_sequence": 25,
        "specificity_rank": 82,
        "assignment_note": "Matches the Tablet + Runner workflow step for prep-complete to runner-on-site timing.",
    },
    {
        "interval_name": "pickup_arrived_to_completed",
        "interval_label": "Pickup arrived -> completed",
        "start_event_name": "pickup_arrived",
        "end_event_name": "pickup_completed",
        "start_column": "time_partner_pickup_arrived_local",
        "end_column": "time_partner_pickup_completed_local",
        "critical_path_state_group": "Pickup handoff or on-site wait",
        "workflow_scope": "All order paths when pickup task timestamps exist",
        "row_sequence": 30,
        "specificity_rank": 90,
        "assignment_note": "On-site wait / handoff diagnostic interval.",
    },
    {
        "interval_name": "prep_completed_to_ready_to_load",
        "interval_label": "Prep complete -> loading option available",
        "start_event_name": "prep_completed",
        "end_event_name": "ready_to_load",
        "start_column": "time_prep_completed_local",
        "end_column": "time_ready_to_load_candidate_local",
        "critical_path_state_group": "Partner loading readiness",
        "workflow_scope": "Partner Loading processes when ready-to-load candidate exists",
        "row_sequence": 35,
        "specificity_rank": 91,
        "assignment_note": "Partner-loading slide interval; ready-to-load signal is still candidate business logic.",
    },
    {
        "interval_name": "ready_to_load_to_load_started",
        "interval_label": "Ready to load -> load started",
        "start_event_name": "ready_to_load",
        "end_event_name": "load_started",
        "start_column": "time_ready_to_load_candidate_local",
        "end_column": "time_load_started_local",
        "critical_path_state_group": "Loading readiness wait",
        "workflow_scope": "All loading types where ready-to-load candidate exists",
        "row_sequence": 40,
        "specificity_rank": 95,
        "assignment_note": "Ready-to-load signal is still candidate business logic.",
    },
    {
        "interval_name": "load_started_to_completed",
        "interval_label": "Load started -> completed",
        "start_event_name": "load_started",
        "end_event_name": "load_completed",
        "start_column": "time_load_started_local",
        "end_column": "time_load_completed_local",
        "critical_path_state_group": "Loading execution",
        "workflow_scope": "All loading types; can overlap launch in Drone Loading",
        "row_sequence": 50,
        "specificity_rank": 92,
        "assignment_note": "Drone Loading can legitimately overlap load, preflight, launch, and delivery timing.",
    },
    {
        "interval_name": "load_completed_to_launch",
        "interval_label": "Loaded -> takeoff [Kiosk]",
        "start_event_name": "load_completed",
        "end_event_name": "launched",
        "start_column": "time_load_completed_local",
        "end_column": "time_launched_local",
        "critical_path_state_group": "Loaded to takeoff",
        "workflow_scope": "Kiosk Portal timing target for loaded-to-takeoff.",
        "row_sequence": 55,
        "specificity_rank": 97,
        "assignment_note": "Matches the Kiosk loaded-to-takeoff workflow target from the timing slide.",
    },
    {
        "interval_name": "load_completed_to_zipping_point_pickup_end",
        "interval_label": "Loaded -> picked up [Zipping Point]",
        "start_event_name": "load_completed",
        "end_event_name": "zipping_point_pickup_end",
        "start_column": "time_load_completed_local",
        "end_column": "time_zipping_point_pickup_end_local",
        "critical_path_state_group": "Loaded to picked up",
        "workflow_scope": "Zipping Point timing target for loaded-to-picked-up.",
        "row_sequence": 55,
        "specificity_rank": 97,
        "assignment_note": "Matches the Zipping Point loaded-to-picked-up workflow target from the timing slide.",
    },
    {
        "interval_name": "preflight_to_launch",
        "interval_label": "Preflight -> launch",
        "start_event_name": "began_preflight",
        "end_event_name": "launched",
        "start_column": "time_began_preflight_local",
        "end_column": "time_launched_local",
        "critical_path_state_group": "Preflight or launch sequence",
        "workflow_scope": "Flight-side workflows when preflight timestamp exists",
        "row_sequence": 60,
        "specificity_rank": 96,
        "assignment_note": "Operational elapsed interval; separate from mart preflight ETA loss.",
    },
    {
        "interval_name": "launch_to_delivered",
        "interval_label": "Launch -> delivered",
        "start_event_name": "launched",
        "end_event_name": "delivered",
        "start_column": "time_launched_local",
        "end_column": "time_delivered_local",
        "critical_path_state_group": "Post-launch to delivery",
        "workflow_scope": "Delivered rows with launch timestamp",
        "row_sequence": 70,
        "specificity_rank": 94,
        "assignment_note": "Post-launch elapsed interval; can overlap late load completion in Drone Loading.",
    },
    {
        "interval_name": "zipping_point_pickup_start_to_end",
        "interval_label": "Zipping point pickup start -> end",
        "start_event_name": "zipping_point_pickup_start",
        "end_event_name": "zipping_point_pickup_end",
        "start_column": "time_zipping_point_pickup_start_local",
        "end_column": "time_zipping_point_pickup_end_local",
        "critical_path_state_group": "Zipping point loading",
        "workflow_scope": "Zipping Point when timestamps exist",
        "row_sequence": 45,
        "specificity_rank": 98,
        "assignment_note": "Path-specific interval; included only when both timestamps are present.",
    },
]

INTERVAL_SPEC_BY_NAME = {spec["interval_name"]: spec for spec in DIAGNOSTIC_INTERVAL_SPECS}
EVENT_LABEL_BY_NAME = {spec["event_name"]: spec["event_label"] for spec in CRITICAL_PATH_EVENT_SPECS}

FIELD_GLOSSARY = {
    "partner_site_name": (
        "Restaurant location",
        "The specific restaurant site/location represented by this group.",
    ),
    "partner_name": ("Restaurant brand", "The restaurant brand or partner name."),
    "loading_type_label": ("Loading method", "How the delivery was loaded or handed off to flight."),
    "order_placement_type_candidate": (
        "How the order reached the restaurant",
        "Candidate order path inferred from partner-site setup fields.",
    ),
    "workflow_process_path": (
        "Slide workflow process",
        "Timing-target slide process inferred from order path plus partner-loading setup.",
    ),
    "workflow_path": (
        "Slide workflow process",
        "Workflow process from the timing-target slide used for this step.",
    ),
    "delivered_rows": ("Completed deliveries", "Completed delivery rows included in the analysis."),
    "total_known_mart_eta_loss_minutes": (
        "Minutes late vs planned timeline",
        "Known minutes where delivery events missed estimated schedule checkpoints.",
    ),
    "known_target_overrun_minutes": (
        "Minutes over expected step time",
        "Known workflow step minutes beyond configured targets for applicable, computable steps.",
    ),
    "high_confidence_known_target_overrun_minutes": (
        "More trusted step-delay minutes",
        "Workflow step overrun excluding low-confidence, fallback, and missing-source mappings.",
    ),
    "workflow_overrun_per_delivered_row": (
        "Step-delay minutes per completed delivery",
        "Step-delay minutes divided by completed deliveries.",
    ),
    "known_target_overrun_minutes_per_delivered_row": (
        "Step-delay minutes per completed delivery",
        "Step-delay minutes divided by completed deliveries.",
    ),
    "high_confidence_target_overrun_minutes_per_delivered_row": (
        "More trusted step-delay minutes per completed delivery",
        "High-confidence step delay divided by completed deliveries.",
    ),
    "mart_eta_loss_per_delivered_row": (
        "Planned-timeline late minutes per completed delivery",
        "Planned timeline lateness minutes divided by completed deliveries.",
    ),
    "target_computation_rate_pct": (
        "Percent of expected steps we could measure",
        "Share of target-eligible workflow steps with usable timestamps and targets.",
    ),
    "missing_event_mapping_rows": (
        "Steps we know exist but cannot measure yet",
        "Modeled step rows where the source event mapping is not available yet.",
    ),
    "missing_timestamp_rows": (
        "Steps with missing timestamps",
        "Modeled step rows where the event is mapped but a timestamp is null.",
    ),
    "invalid_event_order_rows": (
        "Steps with timestamps in the wrong order",
        "Modeled step rows where the end timestamp comes before the start timestamp.",
    ),
    "dominant_loss_segment": (
        "Biggest planned-timeline miss",
        "The planned timeline checkpoint contributing the most known late minutes.",
    ),
    "dominant_target_overrun_segment": (
        "Biggest step-delay area",
        "The workflow process area contributing the most step-delay minutes.",
    ),
    "step_label": ("Process step", "Plain-English workflow step name."),
    "comparability_group": ("Process area", "The broader process area for comparing similar steps."),
    "source_confidence": (
        "How much we trust this mapping",
        "Confidence in the timestamp mapping used for this step.",
    ),
    "computed_actual_step_rows": (
        "Deliveries where this step duration was measurable",
        "Rows where the step had usable start and end timestamps.",
    ),
    "target_computable_rows": (
        "Deliveries where we could compare this step to its target",
        "Rows where the actual duration and target were both usable.",
    ),
    "known_step_target_overrun_minutes": (
        "Minutes over expected time for this step",
        "Known step-delay minutes for this workflow step.",
    ),
    "high_confidence_known_step_target_overrun_minutes": (
        "More trusted step-delay minutes for this step",
        "Step-delay minutes after excluding lower-confidence mappings.",
    ),
    "expected_delivered_step_rows": (
        "Expected step rows",
        "Delivered rows for which this workflow step is modeled as applicable.",
    ),
    "avg_actual_minutes": ("Average measured minutes", "Average measured duration for this step."),
    "p50_actual_minutes": ("Median measured minutes", "Median measured duration for this step."),
    "max_actual_minutes": ("Slowest measured minutes", "Maximum measured duration for this step."),
    "avg_target_minutes": ("Expected minutes", "Average target duration for this step."),
    "runner_arrived_before_prep_minutes": (
        "Runner early-arrival minutes",
        "Minutes where the runner arrived before food was marked ready.",
    ),
    "runner_arrived_after_prep_minutes": (
        "Runner late-arrival minutes",
        "Minutes where the runner arrived after food was marked ready.",
    ),
    "modeled_step_count": (
        "Modeled steps",
        "Number of steps represented for this workflow and loading method.",
    ),
    "target_overrun_step_count": (
        "Steps with targets",
        "Modeled steps included in step-delay calculation.",
    ),
    "missing_source_step_count": (
        "Unmapped source steps",
        "Modeled steps where the source timestamp mapping is still missing.",
    ),
    "low_confidence_or_fallback_step_count": (
        "Low-confidence or fallback steps",
        "Modeled steps based on provisional or fallback timestamp mappings.",
    ),
    "modeled_step_sequence": (
        "Modeled step sequence",
        "Ordered list of modeled steps for this workflow and loading method.",
    ),
    "primary_story_candidate": (
        "Likely delay pattern",
        "Primary candidate operational story based on current evidence.",
    ),
    "secondary_story_candidate": (
        "Secondary pattern",
        "Secondary candidate story when more than one signal is present.",
    ),
    "story_confidence_label": (
        "Confidence",
        "Evidence quality label for the candidate story, not causal certainty.",
    ),
    "supporting_evidence_summary": (
        "What we see",
        "Evidence that supports the selected candidate story.",
    ),
    "contradicting_evidence_summary": (
        "What complicates the story",
        "Evidence that weakens, contradicts, or complicates the candidate story.",
    ),
    "missing_evidence_summary": (
        "What evidence is missing",
        "Evidence or source validation still needed before trusting the story.",
    ),
    "recommended_next_validation": (
        "What to check next",
        "Recommended next validation step for the group.",
    ),
    "delivery_id": ("Delivery ID", "Delivery-level identifier."),
    "order_id": ("Order ID", "Order-level identifier."),
    "delivery_intent_id": ("Delivery intent ID", "Delivery-intent identifier."),
    "mission_id": ("Mission ID", "Mission or flight identifier when available."),
    "local_order_date": ("Local order date", "Order date in the restaurant/site local timezone."),
    "delivery_status": ("Delivery status", "Current delivery status from the source system."),
    "delivery_outcome": ("Delivery outcome", "Delivery outcome from the source system."),
    "mart_partner_prep_eta_loss_minutes_raw": (
        "Restaurant prep planned-timeline late minutes",
        "Raw planned timeline lateness minutes against estimated partner prep endpoint.",
    ),
    "mart_partner_prep_eta_loss_minutes_for_total": (
        "Restaurant prep planned-timeline late minutes used in total",
        "Partner prep lateness minutes included in planned timeline total.",
    ),
    "mart_load_eta_loss_minutes_raw": (
        "Loading planned-timeline late minutes",
        "Raw planned timeline lateness minutes against estimated load endpoint.",
    ),
    "mart_load_eta_loss_minutes_for_total": (
        "Loading planned-timeline late minutes used in total",
        "Load lateness minutes included in planned timeline total.",
    ),
    "mart_preflight_eta_loss_minutes_raw": (
        "Late launch / missed estimated flight start minutes",
        "Raw planned timeline lateness minutes against estimated flight start endpoint.",
    ),
    "mart_preflight_eta_loss_minutes_for_total": (
        "Late launch / missed estimated flight start minutes used in total",
        "Flight-start lateness minutes included in planned timeline total.",
    ),
    "mart_delivery_eta_loss_minutes_raw": (
        "Delivery planned-timeline late minutes",
        "Raw planned timeline lateness minutes against final delivery ETA endpoint.",
    ),
    "mart_delivery_eta_loss_minutes_for_total": (
        "Delivery planned-timeline late minutes used in total",
        "Delivery lateness minutes included in planned timeline total.",
    ),
    "prep_completed_after_estimated_partner_prep_end_minutes": (
        "Food ready after estimated prep end",
        "Positive minutes mean prep completed after the estimated partner prep endpoint.",
    ),
    "load_completed_after_estimated_load_end_minutes": (
        "Loading completed after estimated load end",
        "Positive minutes mean loading completed after the estimated load endpoint.",
    ),
    "launch_after_estimated_flight_start_minutes": (
        "Launch after estimated flight start",
        "Positive minutes mean launch occurred after the estimated flight start.",
    ),
    "delivered_after_delivery_eta_end_minutes": (
        "Delivered after ETA end",
        "Positive minutes mean final delivery occurred after the estimated delivery ETA end.",
    ),
    "dominant_workflow_overrun_step_label": (
        "Largest step-delay step",
        "Workflow step with the largest step-delay minutes for this delivery.",
    ),
    "dominant_workflow_overrun_comparability_group": (
        "Largest step-delay area",
        "Process area for the largest step-delay step.",
    ),
    "dominant_workflow_overrun_source_confidence": (
        "Trust in largest step mapping",
        "Mapping confidence for the largest step-delay step.",
    ),
    "dominant_workflow_overrun_minutes": (
        "Largest step-delay minutes",
        "Step-delay minutes for the largest workflow step over target.",
    ),
    "runner_arrived_before_prep_flag": (
        "Runner arrived before food ready",
        "True when the runner arrived before prep completion.",
    ),
    "pickup_handoff_invalid_event_order_flag": (
        "Pickup handoff timestamp issue",
        "True when the pickup handoff workflow step has invalid timestamp order.",
    ),
    "off_nominal_count": (
        "Off-nominal count",
        "Number of off-nominal or exception records attached when available.",
    ),
    "off_nominal_categories": (
        "Off-nominal categories",
        "Categories from optional off-nominal sources when available.",
    ),
    "off_nominal_names": (
        "Off-nominal names",
        "Names from optional off-nominal sources when available.",
    ),
    "order_off_nominal_count": (
        "Order off-nominal count",
        "Number of order off-nominal records attached when available.",
    ),
    "order_off_nominal_types": (
        "Order off-nominal types",
        "Order off-nominal type labels when available.",
    ),
}

VALUE_GLOSSARY = {
    "partner_prep": "Restaurant prep/readiness",
    "manual_ordering": "Manual order placement",
    "upstream_ordering": "Order sent / acknowledgement",
    "runner_arrival": "Runner arrival",
    "pickup_handoff": "Pickup handoff",
    "loading_readiness": "Ready-to-load signal",
    "loading_execution": "Loading execution",
    "flight_release": "Launch / flight release",
    "delivery_flight": "Delivery flight",
    "delivery": "Delivery",
    "missing_source": "Timestamp source not mapped yet",
    "low_confidence_candidate": "Directional only; mapping needs validation",
    "low_fallback": "Fallback mapping; needs validation",
    "medium_candidate": "Candidate mapping; validate before attribution",
    "high_candidate": "More trusted mapping; still exploratory",
    "fixed_target": "Fixed expected step time",
    "vendor_dependent_partner_prep_config": "Restaurant prep target from partner config",
    "tbd": "Target not configured yet",
}


def normalize_column_name(value: str) -> str:
    value = re.sub(r"[^a-zA-Z0-9]+", "_", str(value).strip())
    return re.sub(r"_+", "_", value).strip("_").lower()


def normalize_columns(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df.columns = [normalize_column_name(column) for column in df.columns]
    return df


@st.cache_data(show_spinner=False)
def _read_csv(path: str, modified_ns: int) -> pd.DataFrame:
    return normalize_columns(pd.read_csv(path))


def load_csv(name: str, required: bool = False) -> pd.DataFrame:
    path = OUTPUT_FILES.get(name)
    if path is None:
        if required:
            st.warning(f"Unknown dashboard CSV key: {name}")
        return pd.DataFrame()
    if not path.exists():
        if required:
            st.warning(f"Missing required export: {path.name}")
        else:
            st.warning(f"Optional export not found: {path.name}")
        return pd.DataFrame()
    try:
        return _read_csv(str(path), path.stat().st_mtime_ns)
    except Exception as exc:  # pragma: no cover - shown in Streamlit.
        st.warning(f"Could not read {path.name}: {exc}")
        return pd.DataFrame()


def load_optional_csv(name: str) -> pd.DataFrame:
    path = OUTPUT_FILES.get(name)
    if path is None or not path.exists():
        return pd.DataFrame()
    try:
        return _read_csv(str(path), path.stat().st_mtime_ns)
    except Exception as exc:  # pragma: no cover - shown in Streamlit.
        st.warning(f"Could not read {path.name}: {exc}")
        return pd.DataFrame()


def add_group_label(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return df
    df = df.copy()
    parts = []
    process_column = (
        "workflow_process_path"
        if "workflow_process_path" in df.columns
        else "order_placement_type_candidate"
    )
    for column in [
        "partner_site_name",
        "loading_type_label",
        process_column,
    ]:
        if column in df.columns:
            parts.append(df[column].fillna("Unknown").astype(str))
        else:
            parts.append(pd.Series(["Unknown"] * len(df), index=df.index))
    df["group_label"] = parts[0] + " | " + parts[1] + " | " + parts[2]
    return df


def select_all_multiselect(
    label: str,
    options: list,
    key: str,
    container: object | None = None,
) -> list:
    parent = container if container is not None else st
    selected_options = parent.multiselect(
        label,
        options=[SELECT_ALL_OPTION, *options],
        default=[SELECT_ALL_OPTION] if options else [],
        key=key,
        placeholder=SELECT_ALL_OPTION,
    )
    return options if SELECT_ALL_OPTION in selected_options else selected_options


def keep_columns(df: pd.DataFrame, columns: Iterable[str]) -> pd.DataFrame:
    return df[[column for column in columns if column in df.columns]].copy()


def friendly_label(column: str) -> str:
    return FIELD_GLOSSARY.get(column, (column.replace("_", " ").title(), ""))[0]


def translate_value(value: object) -> object:
    if pd.isna(value):
        return value
    text = str(value)
    return VALUE_GLOSSARY.get(text, text)


def truthy(value: object) -> bool:
    if pd.isna(value):
        return False
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"true", "t", "1", "yes", "y"}


def is_partner_loading_case(row: pd.Series) -> bool:
    loading_type = "" if pd.isna(row.get("loading_type_label")) else str(row.get("loading_type_label"))
    process = "" if pd.isna(row.get("workflow_process_path")) else str(row.get("workflow_process_path"))
    return (
        "Partner Loading" in process
        or (
            truthy(row.get("is_partner_loaded"))
            and loading_type in {"ZIPPING_POINT", "DRONE_LOADING"}
        )
    )


def friendly_display_df(df: pd.DataFrame) -> pd.DataFrame:
    display = df.copy()
    for column in display.columns:
        if column in {"comparability_group", "source_confidence", "target_type"}:
            display[column] = display[column].apply(translate_value)
    display = display.rename(columns={column: friendly_label(column) for column in display.columns})
    return display


def display_frame(df: pd.DataFrame, height: int | None = None) -> None:
    if df.empty:
        st.info("No rows available for this selection.")
        return
    display = df.copy()
    seen: dict[str, int] = {}
    unique_columns = []
    for column in display.columns:
        name = str(column)
        seen[name] = seen.get(name, 0) + 1
        unique_columns.append(name if seen[name] == 1 else f"{name} ({seen[name]})")
    display.columns = unique_columns
    for column in display.columns:
        if is_minute_display_column(column):
            display[column] = display[column].map(format_minutes_label)
    for column in display.columns:
        if display[column].dtype == "object":
            display[column] = display[column].map(lambda value: "" if pd.isna(value) else str(value))
    dataframe_kwargs = {"width": "stretch", "hide_index": True}
    if height is not None:
        dataframe_kwargs["height"] = height
    st.dataframe(display, **dataframe_kwargs)


def display_friendly_frame(
    df: pd.DataFrame,
    columns: Iterable[str] | None = None,
    height: int | None = None,
    row_noun: str = "rows",
    raw_expander: bool = True,
) -> None:
    raw = keep_columns(df, columns) if columns is not None else df.copy()
    if raw.empty:
        st.info("No rows available for this selection.")
        return
    st.caption(f"Showing {len(raw):,} {row_noun}.")
    display_frame(friendly_display_df(raw), height=height)
    if raw_expander:
        with st.expander("Advanced: raw fields"):
            display_frame(raw, height=min(height or 320, 420))


def format_identifier_value(value: object) -> str:
    if pd.isna(value):
        return "Unavailable"
    text = str(value).strip()
    if text == "" or text.lower() in {"nan", "nat", "none"}:
        return "Unavailable"
    return text


def build_operator_name_map(operator_lookup: pd.DataFrame) -> dict[str, str]:
    if operator_lookup.empty or "user_id" not in operator_lookup.columns:
        return {}
    name_column = "full_name" if "full_name" in operator_lookup.columns else None
    if name_column is None:
        return {}
    working = operator_lookup[["user_id", name_column]].copy()
    working["user_id"] = working["user_id"].map(format_identifier_value)
    working[name_column] = working[name_column].map(format_identifier_value)
    working = working[
        (working["user_id"] != "Unavailable")
        & (working[name_column] != "Unavailable")
    ]
    return dict(zip(working["user_id"], working[name_column], strict=False))


def operator_name_for_id(user_id: object, operator_lookup: pd.DataFrame) -> str:
    user_id_text = format_identifier_value(user_id)
    if user_id_text == "Unavailable":
        return "Unavailable"
    return build_operator_name_map(operator_lookup).get(user_id_text, "Unknown")


def operator_display_value(user_id: object, operator_lookup: pd.DataFrame) -> str:
    user_id_text = format_identifier_value(user_id)
    if user_id_text == "Unavailable":
        return "Unavailable"
    operator_name = operator_name_for_id(user_id_text, operator_lookup)
    if operator_name in {"Unavailable", "Unknown"}:
        return user_id_text
    return f"{operator_name} ({user_id_text})"


def first_available_identifier(row: pd.Series, columns: list[str]) -> str:
    for column in columns:
        if column not in row.index:
            continue
        value = format_identifier_value(row.get(column))
        if value != "Unavailable":
            return value
    return "Unavailable"


def first_available_operator_display(
    row: pd.Series,
    columns: list[str],
    operator_lookup: pd.DataFrame,
) -> str:
    return operator_display_value(first_available_identifier(row, columns), operator_lookup)


def build_runner_identifier_rows(
    selected_case: pd.DataFrame,
    operator_lookup: pd.DataFrame,
) -> pd.DataFrame:
    columns = [
        "Role",
        "User name",
        "User ID",
        "Dashboard field used",
        "Raw CSV field",
        "Related timing segment",
        "How to read it",
    ]
    if selected_case.empty:
        return pd.DataFrame(columns=columns)

    row = selected_case.iloc[0]
    records = []
    for spec in RUNNER_IDENTIFIER_SPECS:
        source_column = str(spec["column"])
        if source_column not in selected_case.columns:
            continue
        records.append(
            {
                "Role": spec["role"],
                "User name": operator_name_for_id(row.get(source_column), operator_lookup),
                "User ID": format_identifier_value(row.get(source_column)),
                "Dashboard field used": source_column,
                "Raw CSV field": source_column.upper(),
                "Related timing segment": spec["related_timing_segment"],
                "How to read it": spec["note"],
            }
        )
    return pd.DataFrame(records, columns=columns)


def render_runner_identifier_section(
    selected_case: pd.DataFrame,
    operator_lookup: pd.DataFrame,
    debug_mode: bool = False,
) -> None:
    st.subheader("Runner / operator identifiers")
    st.caption(
        "Recorded task and operator names/IDs for the selected delivery. These are clues for segment review, "
        "not final accountability assignments by themselves."
    )
    if selected_case.empty:
        st.info("Select a delivery to show runner and operator identifiers.")
        return

    row = selected_case.iloc[0]
    summary_columns = st.columns(3)
    with summary_columns[0]:
        st.metric(
            "Pickup task user",
            first_available_operator_display(
                row,
                [
                    "task_partner_pickup_completed_by_user_id",
                    "task_partner_pickup_claimed_by_user_id",
                    "pick_completed_by_user_id",
                ],
                operator_lookup,
            ),
        )
    with summary_columns[1]:
        st.metric(
            "Load task user",
            first_available_operator_display(
                row,
                [
                    "task_load_completed_by_user_id",
                    "task_load_claimed_by_user_id",
                    "load_operator_user_id",
                ],
                operator_lookup,
            ),
        )
    with summary_columns[2]:
        st.metric(
            "Load operator",
            first_available_operator_display(row, ["load_operator_user_id"], operator_lookup),
        )

    if debug_mode:
        identifier_rows = build_runner_identifier_rows(selected_case, operator_lookup)
        display_frame(identifier_rows, height=compact_table_height(len(identifier_rows), max_height=260))


def format_number(value: float | int | None, decimals: int = 0) -> str:
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return "n/a"
    return f"{value:,.{decimals}f}"


def format_minutes_seconds_value(value: object, include_plus: bool = False) -> str:
    number = to_float(value)
    if number is None:
        return "n/a"
    sign = ""
    if number < 0:
        sign = "-"
    elif include_plus:
        sign = "+"
    total_seconds = int(round(abs(number) * 60))
    minutes, seconds = divmod(total_seconds, 60)
    return f"{sign}{minutes:,}:{seconds:02d}"


def format_minutes_label(value: object, decimals: int = 2) -> str:
    del decimals
    formatted = format_minutes_seconds_value(value)
    if formatted == "n/a":
        return formatted
    return f"{formatted} min"


def format_signed_minutes_label(value: object) -> str:
    formatted = format_minutes_seconds_value(value, include_plus=True)
    if formatted == "n/a":
        return formatted
    return f"{formatted} min"


def is_minute_display_column(column: object) -> bool:
    text = str(column).strip().lower()
    return (
        "minutes" in text
        or text.endswith(" min")
        or text in {"start min", "end min", "duration min"}
    )


def metric_card(
    label: str,
    value: float | int | None,
    suffix: str = "",
    decimals: int = 0,
    help_text: str | None = None,
) -> None:
    if suffix.strip() == "min":
        shown = format_minutes_label(value)
    else:
        shown = format_number(value, decimals)
    if shown != "n/a" and suffix.strip() != "min":
        shown = f"{shown}{suffix}"
    st.metric(label, shown, help=help_text)


def load_metadata() -> dict:
    if not METADATA_PATH.exists():
        return {}
    try:
        return json.loads(METADATA_PATH.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}


def read_refresh_log(log_path: Path, max_chars: int = 6000) -> str:
    if not log_path.exists():
        return ""
    try:
        text = log_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    return text[-max_chars:]


def start_local_export_refresh() -> dict[str, object]:
    command = [sys.executable, "-u", str(PROJECT_DIR / "run_manager_view.py")]
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    try:
        started_at = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        REFRESH_LOG_PATH.write_text(
            f"Starting refresh at {started_at}\n"
            f"Command: {' '.join(command)}\n\n",
            encoding="utf-8",
        )
        log_file = REFRESH_LOG_PATH.open("a", encoding="utf-8")
    except OSError as exc:
        return {
            "running": False,
            "ok": False,
            "message": f"Could not open refresh log: {exc}",
            "output": "",
        }

    try:
        process = subprocess.Popen(
            command,
            cwd=PROJECT_DIR,
            stdout=log_file,
            stderr=subprocess.STDOUT,
            text=True,
        )
    except OSError as exc:
        log_file.close()
        return {
            "running": False,
            "ok": False,
            "message": f"Could not start refresh: {exc}",
            "output": "",
        }
    finally:
        try:
            log_file.close()
        except OSError:
            pass

    return {
        "process": process,
        "running": True,
        "ok": None,
        "message": "Refresh is running.",
        "output": "",
        "log_path": str(REFRESH_LOG_PATH),
        "started_at": started_at,
        "returncode": None,
        "cache_reloaded": False,
    }


def poll_refresh_status() -> dict[str, object] | None:
    status = st.session_state.get("last_export_refresh")
    if not isinstance(status, dict):
        return None

    process = status.get("process")
    log_path = Path(str(status.get("log_path") or REFRESH_LOG_PATH))
    status["output"] = read_refresh_log(log_path)
    if not isinstance(process, subprocess.Popen):
        return status

    returncode = process.poll()
    if returncode is None:
        status["running"] = True
        status["message"] = "Refresh is running."
        st.session_state["last_export_refresh"] = status
        return status

    status["running"] = False
    status["returncode"] = returncode
    status["ok"] = returncode == 0
    status["message"] = (
        "Refresh completed."
        if returncode == 0
        else f"Refresh failed with exit code {returncode}."
    )
    st.session_state["last_export_refresh"] = status
    return status


@st.fragment(run_every="2s")
def render_refresh_status() -> None:
    status = poll_refresh_status()
    if not status:
        return

    if status.get("running"):
        started_at = status.get("started_at")
        started_text = f" since {started_at}" if started_at else ""
        st.info(f"Refresh is running{started_text}.")
        st.caption("Terminal output updates automatically while the refresh runs.")
        if st.button("Stop refresh", key="stop_local_export_refresh"):
            process = status.get("process")
            if isinstance(process, subprocess.Popen) and process.poll() is None:
                process.terminate()
            status["running"] = False
            status["ok"] = False
            status["message"] = "Refresh was stopped."
            st.session_state["last_export_refresh"] = status
            st.rerun(scope="app")
    elif status.get("ok"):
        st.success(str(status.get("message", "Refresh completed.")))
        if not status.get("cache_reloaded"):
            status["cache_reloaded"] = True
            st.session_state["last_export_refresh"] = status
            st.cache_data.clear()
            st.rerun(scope="app")
    else:
        st.error(str(status.get("message", "Refresh failed.")))

    output = str(status.get("output") or "").strip()
    if output or status.get("running"):
        with st.expander(
            "Refresh output",
            expanded=bool(status.get("running")) or not status.get("ok"),
        ):
            st.code(output or "Waiting for terminal output...", language="text")


def to_float(value: object) -> float | None:
    if pd.isna(value):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def format_timestamp_value(value: object) -> str:
    if pd.isna(value):
        return ""
    timestamp = parse_timestamp(value)
    if pd.isna(timestamp):
        return str(value)
    return timestamp.isoformat(sep=" ")


def parse_timestamp(value: object) -> pd.Timestamp | pd.NaT:
    if pd.isna(value):
        return pd.NaT
    text = str(value).strip()
    if text == "" or text.lower() in {"nat", "nan", "none"}:
        return pd.NaT
    timestamp = pd.to_datetime(text, errors="coerce")
    if pd.isna(timestamp):
        return pd.NaT
    if getattr(timestamp, "tzinfo", None) is not None:
        timestamp = timestamp.tz_localize(None)
    return timestamp


def elapsed_minutes(timestamp: pd.Timestamp, origin: pd.Timestamp) -> float | None:
    if pd.isna(timestamp) or pd.isna(origin):
        return None
    return (timestamp - origin).total_seconds() / 60.0


def interval_label(interval_name: object) -> str:
    if pd.isna(interval_name):
        return "Unknown interval"
    name = str(interval_name)
    if name in INTERVAL_SPEC_BY_NAME:
        return str(INTERVAL_SPEC_BY_NAME[name]["interval_label"])
    if name == "ambiguous_overlap":
        return "Ambiguous overlap"
    if name == "unexplained_gap":
        return "Unexplained gap"
    if name == "missing_signal_gap":
        return "Missing signal gap"
    return name.replace("_", " ").title()


def event_label(event_name: object) -> str:
    if pd.isna(event_name):
        return "Unknown event"
    return EVENT_LABEL_BY_NAME.get(str(event_name), str(event_name).replace("_", " ").title())


def row_sequence_for_interval(interval_name: str) -> int:
    if interval_name in INTERVAL_SPEC_BY_NAME:
        return int(INTERVAL_SPEC_BY_NAME[interval_name]["row_sequence"])
    if interval_name == "ambiguous_overlap":
        return 9000
    if interval_name == "unexplained_gap":
        return 9010
    if interval_name == "missing_signal_gap":
        return 9020
    return 9999


def specificity_for_interval(interval_name: str) -> int:
    if interval_name in INTERVAL_SPEC_BY_NAME:
        return int(INTERVAL_SPEC_BY_NAME[interval_name]["specificity_rank"])
    return 0


def build_diagnostic_interval_rows(selected_case: pd.DataFrame) -> pd.DataFrame:
    columns = [
        "delivery_id",
        "partner_site_name",
        "loading_type_label",
        "order_placement_type_candidate",
        "interval_name",
        "interval_label",
        "critical_path_state_group",
        "workflow_scope",
        "start_event_name",
        "end_event_name",
        "start_column",
        "end_column",
        "start_ts",
        "end_ts",
        "start_elapsed_minutes",
        "end_elapsed_minutes",
        "duration_minutes",
        "row_sequence",
        "specificity_rank",
        "interval_status",
        "assignment_note",
    ]
    if selected_case.empty:
        return pd.DataFrame(columns=columns)
    row = selected_case.iloc[0]
    origin = parse_timestamp(row.get("time_order_created_local"))
    order_path = "" if pd.isna(row.get("order_placement_type_candidate")) else str(row.get("order_placement_type_candidate"))
    loading_type = "" if pd.isna(row.get("loading_type_label")) else str(row.get("loading_type_label"))
    partner_loading = is_partner_loading_case(row)
    records = []
    for spec in DIAGNOSTIC_INTERVAL_SPECS:
        if spec["interval_name"] == "order_placing_started_to_completed" and order_path != "Human API / Manual":
            continue
        if spec["interval_name"] in {
            "pickup_started_to_arrived",
            "prep_completed_to_pickup_arrived",
            "pickup_arrived_to_completed",
        } and partner_loading:
            continue
        if spec["interval_name"] == "prep_completed_to_ready_to_load" and not partner_loading:
            continue
        if spec["interval_name"] == "load_completed_to_launch" and loading_type != "KIOSK_PORTAL":
            continue
        if spec["interval_name"] == "load_completed_to_zipping_point_pickup_end" and loading_type != "ZIPPING_POINT":
            continue
        if spec["interval_name"] == "zipping_point_pickup_start_to_end" and loading_type != "ZIPPING_POINT":
            continue
        start_ts = parse_timestamp(row.get(spec["start_column"]))
        end_ts = parse_timestamp(row.get(spec["end_column"]))
        start_elapsed = elapsed_minutes(start_ts, origin)
        end_elapsed = elapsed_minutes(end_ts, origin)

        if pd.isna(start_ts) or pd.isna(end_ts):
            status = "missing_endpoint"
            duration = None
        elif end_ts < start_ts:
            status = "invalid_event_order"
            duration = (end_ts - start_ts).total_seconds() / 60.0
        else:
            status = "valid"
            duration = (end_ts - start_ts).total_seconds() / 60.0

        records.append(
            {
                "delivery_id": row.get("delivery_id"),
                "partner_site_name": row.get("partner_site_name"),
                "loading_type_label": row.get("loading_type_label"),
                "order_placement_type_candidate": row.get("order_placement_type_candidate"),
                "interval_name": spec["interval_name"],
                "interval_label": spec["interval_label"],
                "critical_path_state_group": spec["critical_path_state_group"],
                "workflow_scope": spec["workflow_scope"],
                "start_event_name": spec["start_event_name"],
                "end_event_name": spec["end_event_name"],
                "start_column": spec["start_column"],
                "end_column": spec["end_column"],
                "start_ts": start_ts,
                "end_ts": end_ts,
                "start_elapsed_minutes": start_elapsed,
                "end_elapsed_minutes": end_elapsed,
                "duration_minutes": duration,
                "row_sequence": spec["row_sequence"],
                "specificity_rank": spec["specificity_rank"],
                "interval_status": status,
                "assignment_note": spec["assignment_note"],
            }
        )
    if not records:
        return pd.DataFrame(columns=columns)
    return pd.DataFrame(records)


def build_critical_path_event_rows(selected_case: pd.DataFrame) -> pd.DataFrame:
    if selected_case.empty:
        return pd.DataFrame()
    row = selected_case.iloc[0]
    origin = parse_timestamp(row.get("time_order_created_local"))
    records = []
    for spec in CRITICAL_PATH_EVENT_SPECS:
        timestamp = parse_timestamp(row.get(spec["column"]))
        if pd.isna(timestamp):
            continue
        records.append(
            {
                "delivery_id": row.get("delivery_id"),
                "partner_site_name": row.get("partner_site_name"),
                "loading_type_label": row.get("loading_type_label"),
                "order_placement_type_candidate": row.get("order_placement_type_candidate"),
                "event_name": spec["event_name"],
                "event_label": spec["event_label"],
                "event_ts": timestamp,
                "event_elapsed_minutes": elapsed_minutes(timestamp, origin),
                "event_source_field": spec["column"],
                "event_sequence": spec["sequence"],
            }
        )
    if not records:
        return pd.DataFrame()
    events = pd.DataFrame(records)
    return events.sort_values(["event_ts", "event_sequence", "event_name"]).reset_index(drop=True)


def choose_gap_assignment(
    active_intervals: pd.DataFrame,
    event_name: str,
    next_event_name: str,
    loading_type_label: object,
    previous_row_sequence: int | None,
) -> tuple[str, str, str, str, str]:
    active_names = active_intervals["interval_name"].astype(str).tolist()
    active_count = len(active_names)

    if active_count == 0:
        return (
            "unexplained_gap",
            "Unexplained or missing signal",
            "low",
            "no_active_interval",
            "No current diagnostic interval covers this wall-clock gap.",
        )

    if active_count == 1:
        assigned = active_names[0]
        spec = INTERVAL_SPEC_BY_NAME.get(assigned, {})
        reason = "Only one diagnostic interval covers this wall-clock gap."
        confidence = "high"
        rule = "single_active_interval"
        if previous_row_sequence is not None and row_sequence_for_interval(assigned) < previous_row_sequence:
            confidence = "medium"
            rule = "single_active_interval_revisited"
            reason = (
                "Only one diagnostic interval is active, but it revisits an earlier workflow row. "
                "The chart keeps the original assignment and flags this for review."
            )
        return (
            assigned,
            str(spec.get("critical_path_state_group", interval_label(assigned))),
            confidence,
            rule,
            reason,
        )

    candidate_names = [name for name in active_names if name != "order_created_to_prep_completed"]
    if not candidate_names:
        candidate_names = active_names

    loading_type = "" if pd.isna(loading_type_label) else str(loading_type_label)
    rule = "most_specific_active_interval"
    reason = "Multiple diagnostic intervals are active; selected the most specific non-parent interval."

    if loading_type == "DRONE_LOADING":
        active_set = set(candidate_names)
        if event_name == "began_preflight" and "preflight_to_launch" in active_set:
            candidate_names = ["preflight_to_launch"]
            rule = "drone_loading_preflight_overlap"
            reason = (
                "Drone Loading overlap: preflight-to-launch owns this gap while load remains active context."
            )
        elif event_name == "launched" and "launch_to_delivered" in active_set:
            candidate_names = ["launch_to_delivered"]
            rule = "drone_loading_post_launch_overlap"
            reason = (
                "Drone Loading overlap: after launch, the downstream launch-to-delivered interval owns "
                "the gap so elapsed time stays counted once; load completion remains active context."
            )
        elif next_event_name == "load_completed" and "load_started_to_completed" in active_set:
            candidate_names = ["load_started_to_completed"]
            rule = "drone_loading_load_completion_overlap"
            reason = (
                "Drone Loading overlap: load completion is the specific operational endpoint for this gap."
            )
    elif loading_type in {"KIOSK_PORTAL", "ZIPPING_POINT"}:
        active_set = set(candidate_names)
        if event_name == "launched" and "launch_to_delivered" in active_set:
            candidate_names = ["launch_to_delivered"]
            rule = "post_launch_delivery_overlap"
            reason = (
                "After launch, the downstream launch-to-delivered interval owns the elapsed slice even if "
                "loading-side intervals remain active context."
            )

    def candidate_sort_key(name: str) -> tuple[int, float, int]:
        duration = active_intervals.loc[
            active_intervals["interval_name"].astype(str) == name,
            "duration_minutes",
        ]
        duration_value = float(duration.iloc[0]) if not duration.empty and pd.notna(duration.iloc[0]) else 1e9
        return (specificity_for_interval(name), -duration_value, row_sequence_for_interval(name))

    assigned = sorted(candidate_names, key=candidate_sort_key, reverse=True)[0]

    if previous_row_sequence is not None and row_sequence_for_interval(assigned) < previous_row_sequence:
        monotonic_candidates = [
            name for name in candidate_names if row_sequence_for_interval(name) >= previous_row_sequence
        ]
        if monotonic_candidates:
            assigned = sorted(
                monotonic_candidates,
                key=lambda name: (
                    row_sequence_for_interval(name),
                    -specificity_for_interval(name),
                ),
            )[0]
            rule = f"{rule}_monotonic_tiebreak"
            reason = (
                f"{reason} A monotonic-path tie-break selected `{assigned}` so the red path does not "
                "move upward through the workflow."
            )
        else:
            return (
                "ambiguous_overlap",
                "Ambiguous overlap",
                "low",
                "ambiguous_revisited_overlap",
                (
                    "Multiple intervals are active, but all candidate assignments would move the critical-path "
                    "line back to an earlier row. Review the active intervals before attributing this gap."
                ),
            )

    spec = INTERVAL_SPEC_BY_NAME.get(assigned, {})
    return (
        assigned,
        str(spec.get("critical_path_state_group", interval_label(assigned))),
        "medium",
        rule,
        reason,
    )


def build_critical_path_gap_rows(
    selected_case: pd.DataFrame,
    interval_rows: pd.DataFrame,
    event_rows: pd.DataFrame,
) -> pd.DataFrame:
    if selected_case.empty or event_rows.empty:
        return pd.DataFrame()
    row = selected_case.iloc[0]
    valid_intervals = interval_rows[
        (interval_rows["interval_status"] == "valid")
        & pd.to_numeric(interval_rows["duration_minutes"], errors="coerce").ge(0)
    ].copy()
    records = []
    previous_row_sequence: int | None = None

    for idx in range(len(event_rows) - 1):
        current = event_rows.iloc[idx]
        following = event_rows.iloc[idx + 1]
        gap_start = current["event_ts"]
        gap_end = following["event_ts"]
        if pd.isna(gap_start) or pd.isna(gap_end) or gap_end <= gap_start:
            continue

        active = valid_intervals[
            (valid_intervals["start_ts"] < gap_end)
            & (valid_intervals["end_ts"] > gap_start)
        ].copy()
        assigned, state_group, confidence, rule_name, reason = choose_gap_assignment(
            active,
            str(current["event_name"]),
            str(following["event_name"]),
            row.get("loading_type_label"),
            previous_row_sequence,
        )
        if assigned in INTERVAL_SPEC_BY_NAME:
            previous_row_sequence = max(
                previous_row_sequence if previous_row_sequence is not None else 0,
                row_sequence_for_interval(assigned),
            )
        active_names = active["interval_name"].astype(str).tolist()
        records.append(
            {
                "delivery_id": row.get("delivery_id"),
                "partner_site_name": row.get("partner_site_name"),
                "loading_type_label": row.get("loading_type_label"),
                "order_placement_type_candidate": row.get("order_placement_type_candidate"),
                "gap_sequence_number": len(records) + 1,
                "event_name": current["event_name"],
                "event_label": current["event_label"],
                "next_event_name": following["event_name"],
                "next_event_label": following["event_label"],
                "gap_start": gap_start,
                "gap_end": gap_end,
                "gap_start_elapsed_minutes": current["event_elapsed_minutes"],
                "gap_end_elapsed_minutes": following["event_elapsed_minutes"],
                "gap_minutes": (gap_end - gap_start).total_seconds() / 60.0,
                "active_intervals_during_gap": ", ".join(active_names),
                "active_interval_count": len(active_names),
                "assigned_interval": assigned,
                "assigned_interval_label": interval_label(assigned),
                "critical_path_state_group": state_group,
                "assignment_confidence": confidence,
                "assignment_rule_name": rule_name,
                "assignment_reason": reason,
            }
        )
    gaps = pd.DataFrame(records)
    if gaps.empty:
        return gaps
    return add_gap_display_rows(gaps)


def add_gap_display_rows(gaps: pd.DataFrame) -> pd.DataFrame:
    gaps = gaps.copy()
    row_counts: dict[str, int] = {}
    current_assignment = None
    current_key = None
    row_keys = []
    row_labels = []

    for _, gap in gaps.iterrows():
        assigned = str(gap["assigned_interval"])
        if assigned == current_assignment:
            key = current_key or assigned
        else:
            row_counts[assigned] = row_counts.get(assigned, 0) + 1
            if row_counts[assigned] == 1:
                key = assigned
            else:
                key = f"{assigned}__continued_{row_counts[assigned]}"
            current_assignment = assigned
            current_key = key

        label = interval_label(assigned)
        if "__continued_" in key:
            label = f"{label} (continued)"
        row_keys.append(key)
        row_labels.append(label)

    gaps["path_row_key"] = row_keys
    gaps["path_row_label"] = row_labels
    return gaps


def ordered_chart_rows(interval_rows: pd.DataFrame, gap_rows: pd.DataFrame) -> pd.DataFrame:
    records = []
    seen = set()

    if not gap_rows.empty:
        for _, gap in gap_rows.iterrows():
            key = str(gap["path_row_key"])
            if key in seen:
                continue
            assigned = str(gap["assigned_interval"])
            records.append(
                {
                    "row_key": key,
                    "row_label": str(gap["path_row_label"]),
                    "assigned_interval": assigned,
                    "row_source": "critical_path_assignment",
                    "row_sequence": len(records) * 10,
                }
            )
            seen.add(key)

    valid_intervals = interval_rows[
        (interval_rows["interval_status"] == "valid")
        & pd.to_numeric(interval_rows["duration_minutes"], errors="coerce").gt(0)
    ].copy()
    if not valid_intervals.empty:
        valid_intervals = valid_intervals.sort_values(["row_sequence", "interval_name"])
        for _, interval in valid_intervals.iterrows():
            key = str(interval["interval_name"])
            if key in seen:
                continue
            records.append(
                {
                    "row_key": key,
                    "row_label": str(interval["interval_label"]),
                    "assigned_interval": key,
                    "row_source": "diagnostic_interval_only",
                    "row_sequence": len(records) * 10,
                }
            )
            seen.add(key)

    if not records:
        return pd.DataFrame(columns=["row_key", "row_label", "assigned_interval", "row_source", "row_sequence"])
    rows = pd.DataFrame(records)
    rows["y_position"] = range(len(rows))
    return rows


def low_confidence_mask(series: pd.Series) -> pd.Series:
    text = series.fillna("").astype(str).str.lower()
    return (
        text.str.contains("low", regex=False)
        | text.str.contains("fallback", regex=False)
        | text.eq("missing_source")
    )


def high_confidence_target_mask(steps: pd.DataFrame) -> pd.Series:
    if steps.empty:
        return pd.Series(dtype=bool)
    source_confidence = steps.get("source_confidence", pd.Series("", index=steps.index)).fillna("").astype(str).str.lower()
    return (
        source_confidence.eq("high_candidate")
        & steps.get("target_duration_minutes", pd.Series(pd.NA, index=steps.index)).notna()
    )


def ideal_path_duration_for_step(step: pd.Series) -> tuple[float | None, str]:
    target = to_float(step.get("target_duration_minutes"))
    if target is not None and target >= 0:
        return target, "target"

    comparability_group = "" if pd.isna(step.get("comparability_group")) else str(step.get("comparability_group"))
    timestamp_status = "" if pd.isna(step.get("timestamp_status")) else str(step.get("timestamp_status"))
    actual_duration = to_float(step.get("actual_duration_minutes"))
    if (
        comparability_group == "delivery_flight"
        and timestamp_status in {"valid", "valid_early_or_late"}
        and actual_duration is not None
        and actual_duration >= 0
    ):
        return actual_duration, "observed_delivery_step"

    return None, "missing_target"


def selected_workflow_ledger_rows(
    selected_case: pd.DataFrame,
    workflow_ledger: pd.DataFrame,
) -> pd.DataFrame:
    if selected_case.empty or workflow_ledger.empty:
        return pd.DataFrame()
    selected = selected_case.iloc[0]
    rows = pd.DataFrame()
    if "delivery_id" in selected_case.columns and "delivery_id" in workflow_ledger.columns:
        delivery_id = str(selected.get("delivery_id"))
        rows = workflow_ledger[workflow_ledger["delivery_id"].astype(str) == delivery_id].copy()
    if rows.empty and "order_id" in selected_case.columns and "order_id" in workflow_ledger.columns:
        order_id = str(selected.get("order_id"))
        rows = workflow_ledger[workflow_ledger["order_id"].astype(str) == order_id].copy()
    if rows.empty:
        return rows

    origin = parse_timestamp(selected.get("time_order_created_local"))
    rows = rows.copy()
    rows["step_sequence"] = pd.to_numeric(rows.get("step_sequence"), errors="coerce")
    rows["actual_start_ts"] = rows.get("start_timestamp_local").map(parse_timestamp)
    rows["actual_end_ts"] = rows.get("end_timestamp_local").map(parse_timestamp)
    rows["actual_start_elapsed_minutes"] = rows["actual_start_ts"].map(lambda value: elapsed_minutes(value, origin))
    rows["actual_end_elapsed_minutes"] = rows["actual_end_ts"].map(lambda value: elapsed_minutes(value, origin))
    rows["actual_duration_minutes"] = pd.to_numeric(rows.get("actual_minutes"), errors="coerce")
    rows["target_duration_minutes"] = pd.to_numeric(rows.get("target_minutes"), errors="coerce")
    rows["target_overrun_minutes"] = pd.to_numeric(
        rows.get("step_target_overrun_minutes"),
        errors="coerce",
    )
    rows["caveat"] = rows.get("notes", pd.Series("", index=rows.index)).fillna("")
    rows["row_key"] = "step:" + rows.get("step_key", pd.Series("", index=rows.index)).fillna("").astype(str)
    rows["row_label"] = rows.get("step_label", pd.Series("Workflow step", index=rows.index)).fillna("Workflow step")
    return rows.sort_values(["step_sequence", "step_key"]).reset_index(drop=True)


def prepare_ideal_target_steps(
    steps: pd.DataFrame,
    show_only_high_confidence: bool = False,
    show_low_confidence_steps: bool = True,
) -> pd.DataFrame:
    if steps.empty:
        return steps
    shown = steps.copy()
    if show_only_high_confidence:
        shown = shown[high_confidence_target_mask(shown)].copy()
    elif not show_low_confidence_steps and "source_confidence" in shown.columns:
        shown = shown[~low_confidence_mask(shown["source_confidence"])].copy()

    shown = shown.sort_values(["step_sequence", "step_key"]).reset_index(drop=True)
    cumulative = 0.0
    ideal_start_values = []
    ideal_end_values = []
    ideal_duration_values = []
    ideal_duration_source_values = []
    for _, step in shown.iterrows():
        duration, duration_source = ideal_path_duration_for_step(step)
        ideal_start_values.append(cumulative)
        ideal_duration_source_values.append(duration_source)
        if duration is None:
            ideal_duration_values.append(pd.NA)
            ideal_end_values.append(pd.NA)
        else:
            ideal_duration_values.append(duration)
            cumulative += duration
            ideal_end_values.append(cumulative)

    shown["ideal_start_elapsed_minutes"] = ideal_start_values
    shown["ideal_end_elapsed_minutes"] = ideal_end_values
    shown["ideal_duration_minutes"] = ideal_duration_values
    shown["ideal_duration_source"] = ideal_duration_source_values
    shown["end_delta_minutes"] = (
        pd.to_numeric(shown["actual_end_elapsed_minutes"], errors="coerce")
        - pd.to_numeric(shown["ideal_end_elapsed_minutes"], errors="coerce")
    )
    return shown


def first_step_for_group(steps: pd.DataFrame, comparability_group: str) -> pd.Series | None:
    if steps.empty or "comparability_group" not in steps.columns:
        return None
    matches = steps[steps["comparability_group"].astype(str) == comparability_group].copy()
    if matches.empty:
        return None
    preferred = matches[
        matches["target_duration_minutes"].notna()
        & ~low_confidence_mask(matches.get("source_confidence", pd.Series("", index=matches.index))).reindex(matches.index, fill_value=False)
    ].copy()
    if preferred.empty:
        preferred = matches[matches["target_duration_minutes"].notna()].copy()
    if preferred.empty:
        preferred = matches[
            matches.get("target_status", pd.Series("", index=matches.index)).fillna("").astype(str).eq("target_computable")
        ].copy()
    if not preferred.empty:
        matches = preferred
    return matches.sort_values(["step_sequence", "step_key"]).iloc[0]


def workflow_group_for_interval(interval_name: str, loading_type_label: object) -> str | None:
    loading_type = "" if pd.isna(loading_type_label) else str(loading_type_label)
    if interval_name == "order_created_to_prep_completed":
        return "partner_prep"
    if interval_name == "order_placing_started_to_completed":
        return "manual_ordering"
    if interval_name in {"pickup_started_to_arrived", "prep_completed_to_pickup_arrived"}:
        return "runner_arrival"
    if interval_name == "pickup_arrived_to_completed":
        return "pickup_handoff"
    if interval_name == "prep_completed_to_ready_to_load":
        return "loading_readiness"
    if interval_name == "ready_to_load_to_load_started":
        return "loading_execution"
    if interval_name == "load_started_to_completed":
        return "flight_release" if loading_type == "DRONE_LOADING" else "loading_execution"
    if interval_name in {"load_completed_to_launch", "load_completed_to_zipping_point_pickup_end"}:
        return "flight_release"
    if interval_name == "launch_to_delivered":
        return "delivery_flight"
    return None


def map_interval_to_chart_row(
    interval_name: str,
    steps: pd.DataFrame,
    loading_type_label: object,
) -> tuple[str, str, float] | None:
    group = workflow_group_for_interval(interval_name, loading_type_label)
    if group is None:
        return None
    step = first_step_for_group(steps, group)
    if step is None:
        return None
    return (
        str(step["row_key"]),
        str(step.get("row_label", interval_label(interval_name))),
        float(step.get("step_sequence") or row_sequence_for_interval(interval_name)),
    )


def diagnostic_only_row_sort(interval_name: str, fallback_sort: float) -> float:
    if interval_name == "preflight_to_launch":
        return fallback_sort + 0.5
    if interval_name == "ambiguous_overlap":
        return fallback_sort + 0.2
    if interval_name in {"unexplained_gap", "missing_signal_gap"}:
        return fallback_sort + 0.1
    return fallback_sort + 0.3


def ordered_chart_rows_with_targets(
    interval_rows: pd.DataFrame,
    gap_rows: pd.DataFrame,
    target_steps: pd.DataFrame,
    selected_case: pd.DataFrame,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    if target_steps.empty:
        rows = ordered_chart_rows(interval_rows, gap_rows)
        return rows, interval_rows, gap_rows

    loading_type = selected_case.iloc[0].get("loading_type_label") if not selected_case.empty else ""
    records = []
    seen: set[str] = set()

    for _, step in target_steps.sort_values(["step_sequence", "step_key"]).iterrows():
        key = str(step["row_key"])
        if key in seen:
            continue
        records.append(
            {
                "row_key": key,
                "row_label": str(step.get("row_label", "Workflow step")),
                "row_source": "workflow_target_step",
                "sort_value": float(step.get("step_sequence") or len(records) + 1),
            }
        )
        seen.add(key)

    gap_rows = gap_rows.copy()
    previous_sort = 0.0
    gap_row_keys = []
    gap_row_labels = []
    gap_sort_values = []
    special_counts: dict[str, int] = {}

    for _, gap in gap_rows.iterrows():
        assigned = str(gap["assigned_interval"])
        mapped = map_interval_to_chart_row(assigned, target_steps, loading_type)
        if mapped is None:
            special_counts[assigned] = special_counts.get(assigned, 0) + 1
            key = assigned if special_counts[assigned] == 1 else f"{assigned}__continued_{special_counts[assigned]}"
            label = interval_label(assigned)
            if "__continued_" in key:
                label = f"{label} (continued)"
            sort_value = diagnostic_only_row_sort(assigned, previous_sort)
            if key not in seen:
                records.append(
                    {
                        "row_key": key,
                        "row_label": label,
                        "row_source": "actual_path_special",
                        "sort_value": sort_value,
                    }
                )
                seen.add(key)
        else:
            key, label, sort_value = mapped
        previous_sort = max(previous_sort, float(sort_value))
        gap_row_keys.append(key)
        gap_row_labels.append(label)
        gap_sort_values.append(float(sort_value))

    gap_rows["path_row_key"] = gap_row_keys
    gap_rows["path_row_label"] = gap_row_labels
    gap_rows["chart_sort_value"] = gap_sort_values

    interval_rows = interval_rows.copy()
    interval_row_keys = []
    interval_row_labels = []
    for _, interval in interval_rows.iterrows():
        name = str(interval["interval_name"])
        mapped = map_interval_to_chart_row(name, target_steps, loading_type)
        if mapped is None:
            sort_value = diagnostic_only_row_sort(name, row_sequence_for_interval(name))
            key = name
            label = str(interval.get("interval_label", interval_label(name)))
            if key not in seen:
                records.append(
                    {
                        "row_key": key,
                        "row_label": label,
                        "row_source": "diagnostic_interval_only",
                        "sort_value": sort_value,
                    }
                )
                seen.add(key)
        else:
            key, label, _ = mapped
        interval_row_keys.append(key)
        interval_row_labels.append(label)

    interval_rows["row_key"] = interval_row_keys
    interval_rows["row_label"] = interval_row_labels

    rows = pd.DataFrame(records)
    if rows.empty:
        return rows, interval_rows, gap_rows
    rows = rows.sort_values(["sort_value", "row_label"]).drop_duplicates("row_key").reset_index(drop=True)
    rows["y_position"] = range(len(rows))
    return rows, interval_rows, gap_rows


def critical_path_chart_data(
    selected_case: pd.DataFrame,
    target_steps: pd.DataFrame | None = None,
) -> dict[str, pd.DataFrame]:
    intervals = build_diagnostic_interval_rows(selected_case)
    events = build_critical_path_event_rows(selected_case)
    gaps = build_critical_path_gap_rows(selected_case, intervals, events)
    if target_steps is not None and not target_steps.empty:
        rows, intervals, gaps = ordered_chart_rows_with_targets(intervals, gaps, target_steps, selected_case)
    else:
        rows = ordered_chart_rows(intervals, gaps)
    if not rows.empty:
        row_lookup = rows.set_index("row_key")["y_position"].to_dict()
        intervals = intervals.copy()
        if "row_key" not in intervals.columns:
            intervals["row_key"] = intervals["interval_name"]
        if "row_label" not in intervals.columns:
            intervals["row_label"] = intervals["interval_label"]
        intervals["y_position"] = intervals["row_key"].map(row_lookup)
        gaps = gaps.copy()
        gaps["y_position"] = gaps["path_row_key"].map(row_lookup)
        if target_steps is not None and not target_steps.empty:
            target_steps = target_steps.copy()
            target_steps["y_position"] = target_steps["row_key"].map(row_lookup)
    return {
        "intervals": intervals,
        "events": events,
        "gaps": gaps,
        "rows": rows,
        "target_steps": target_steps if target_steps is not None else pd.DataFrame(),
    }


def gap_supporting_table(gaps: pd.DataFrame) -> pd.DataFrame:
    if gaps.empty:
        return gaps
    return keep_columns(
        gaps,
        [
            "gap_sequence_number",
            "event_name",
            "next_event_name",
            "gap_start_elapsed_minutes",
            "gap_end_elapsed_minutes",
            "gap_minutes",
            "assigned_interval",
            "active_interval_count",
            "active_intervals_during_gap",
            "assignment_confidence",
            "assignment_rule_name",
            "assignment_reason",
        ],
    )


def critical_path_chart_schema() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "Dataframe": "diagnostic_intervals",
                "Field": "interval_name",
                "Meaning": "Named timestamp interval such as pickup_arrived_to_completed.",
            },
            {
                "Dataframe": "diagnostic_intervals",
                "Field": "start_elapsed_minutes / end_elapsed_minutes",
                "Meaning": "Interval endpoints measured from order_created at x = 0.",
            },
            {
                "Dataframe": "critical_path_gaps",
                "Field": "event_name / next_event_name",
                "Meaning": "Consecutive sorted event pair that defines one non-overlapping wall-clock gap.",
            },
            {
                "Dataframe": "critical_path_gaps",
                "Field": "active_intervals_during_gap",
                "Meaning": "All diagnostic intervals covering that gap; preserved even when one interval is assigned.",
            },
            {
                "Dataframe": "critical_path_gaps",
                "Field": "assigned_interval",
                "Meaning": "First-pass owner row for the red critical-path segment.",
            },
            {
                "Dataframe": "critical_path_gaps",
                "Field": "assignment_confidence / assignment_reason",
                "Meaning": "Why the first-pass assignment was made and how much to trust it.",
            },
            {
                "Dataframe": "workflow_target_steps",
                "Field": "ideal_start_elapsed_minutes / ideal_end_elapsed_minutes",
                "Meaning": "Cumulative workflow-target path by modeled step sequence; not ETA estimates. TBD delivery-flight rows use their observed duration to keep the final step visible.",
            },
            {
                "Dataframe": "workflow_target_steps",
                "Field": "target_duration_minutes / target_status / source_confidence",
                "Meaning": "Expected operating duration and caveats from the workflow step ledger.",
            },
            {
                "Dataframe": "workflow_target_steps",
                "Field": "end_delta_minutes",
                "Meaning": "Actual step endpoint minus ideal cumulative endpoint when both are available.",
            },
        ]
    )


def critical_path_warnings(selected_case: pd.DataFrame, intervals: pd.DataFrame, gaps: pd.DataFrame) -> list[str]:
    warnings = [
        "Diagnostic interval bars can overlap; do not add their durations to estimate elapsed delivery time.",
        "The red line partitions wall-clock time into sorted event-to-event gaps and counts each minute once.",
        "Gap assignment is a first-pass operational label, not causal ownership or accountability.",
        "Order-placement paths differ: Integration, Tablet, and Human API / Manual can have different missing or applicable signals.",
        "Drone Loading can legitimately overlap load, preflight, launch, and delivery-side timing.",
    ]
    if selected_case.empty:
        return warnings
    row = selected_case.iloc[0]
    order_path = row.get("order_placement_type_candidate")
    loading_type = row.get("loading_type_label")
    workflow_process = row.get("workflow_process_path")
    if order_path == "Tablet":
        warnings.append("Tablet acknowledgement/readiness timestamps are not fully mapped in this export.")
    if order_path == "Integration":
        warnings.append("Integration order-sent timing is still a candidate/missing source in the broader model.")
    if order_path == "Human API / Manual":
        warnings.append("Manual ordering timestamps are path-specific and should not be compared as if every workflow has them.")
    if isinstance(workflow_process, str) and "Partner Loading" in workflow_process:
        warnings.append("Partner Loading rows are selected from the timing-target slides using partner-site loading configuration.")
    if loading_type == "DRONE_LOADING":
        warnings.append("For Drone Loading, post-launch load completion overlap is preserved in hover/table context.")
    if not intervals.empty:
        missing_count = int((intervals["interval_status"] == "missing_endpoint").sum())
        invalid_count = int((intervals["interval_status"] == "invalid_event_order").sum())
        if missing_count:
            warnings.append(f"{missing_count} diagnostic interval(s) have missing endpoints for this delivery.")
        if invalid_count:
            warnings.append(f"{invalid_count} diagnostic interval(s) have invalid timestamp ordering for this delivery.")
    if not gaps.empty and (gaps["active_interval_count"] == 0).any():
        warnings.append("At least one event-to-event gap is not covered by the current diagnostic interval definitions.")
    if not gaps.empty and gaps["assignment_confidence"].isin(["low", "medium"]).any():
        warnings.append("Some red-line segments are ambiguous or overlap-based; inspect confidence and reason in the table.")
    return warnings


def build_critical_path_points(gaps: pd.DataFrame) -> pd.DataFrame:
    if gaps.empty:
        return pd.DataFrame()
    points = []
    previous_y = None
    previous_end_x = None
    previous_next_event = None
    previous_next_label = None

    for _, gap in gaps.iterrows():
        y = gap["y_position"]
        start_x = gap["gap_start_elapsed_minutes"]
        end_x = gap["gap_end_elapsed_minutes"]
        event_name_value = gap["event_name"]
        event_label_value = gap["event_label"]
        next_event_name_value = gap["next_event_name"]
        next_event_label_value = gap["next_event_label"]

        if previous_y is None:
            points.append(
                {
                    "x": start_x,
                    "y": y,
                    "event_name": event_name_value,
                    "event_label": event_label_value,
                    "assigned_interval": gap["assigned_interval"],
                }
            )
        elif y != previous_y:
            points.append(
                {
                    "x": previous_end_x,
                    "y": previous_y,
                    "event_name": previous_next_event,
                    "event_label": previous_next_label,
                    "assigned_interval": gap["assigned_interval"],
                }
            )
            points.append(
                {
                    "x": start_x,
                    "y": y,
                    "event_name": event_name_value,
                    "event_label": event_label_value,
                    "assigned_interval": gap["assigned_interval"],
                }
            )

        points.append(
            {
                "x": end_x,
                "y": y,
                "event_name": next_event_name_value,
                "event_label": next_event_label_value,
                "assigned_interval": gap["assigned_interval"],
            }
        )
        previous_y = y
        previous_end_x = end_x
        previous_next_event = next_event_name_value
        previous_next_label = next_event_label_value

    return pd.DataFrame(points)


def build_ideal_path_points(target_steps: pd.DataFrame) -> pd.DataFrame:
    if target_steps.empty or "y_position" not in target_steps.columns:
        return pd.DataFrame()
    rows = target_steps[target_steps["y_position"].notna()].sort_values(["step_sequence", "step_key"])
    points = []
    previous_y = None
    previous_x = None
    for _, step in rows.iterrows():
        start_x = to_float(step.get("ideal_start_elapsed_minutes"))
        end_x = to_float(step.get("ideal_end_elapsed_minutes"))
        if start_x is None:
            continue
        if end_x is None:
            end_x = start_x
        y = step["y_position"]
        if previous_y is None:
            points.append({"x": start_x, "y": y, **step.to_dict()})
        elif y != previous_y:
            points.append({"x": previous_x if previous_x is not None else start_x, "y": previous_y, **step.to_dict()})
            points.append({"x": start_x, "y": y, **step.to_dict()})
        points.append({"x": end_x, "y": y, **step.to_dict()})
        previous_y = y
        previous_x = end_x
    return pd.DataFrame(points)


def target_comparison_table(target_steps: pd.DataFrame) -> pd.DataFrame:
    if target_steps.empty:
        return target_steps
    return keep_columns(
        target_steps,
        [
            "step_sequence",
            "workflow_path",
            "step_label",
            "actual_duration_minutes",
            "target_duration_minutes",
            "target_overrun_minutes",
            "actual_start_elapsed_minutes",
            "actual_end_elapsed_minutes",
            "ideal_start_elapsed_minutes",
            "ideal_end_elapsed_minutes",
            "ideal_duration_minutes",
            "ideal_duration_source",
            "end_delta_minutes",
            "source_confidence",
            "target_status",
            "timestamp_status",
            "caveat",
        ],
    )


def short_segment_table(
    intervals: pd.DataFrame,
    gaps: pd.DataFrame,
    target_steps: pd.DataFrame,
    threshold_minutes: float = 0.5,
) -> pd.DataFrame:
    records = []
    if not intervals.empty:
        for _, row in intervals.iterrows():
            duration = to_float(row.get("duration_minutes"))
            if duration is not None and 0 < duration < threshold_minutes:
                records.append(
                    {
                        "Layer": "Diagnostic interval",
                        "Name": row.get("interval_label"),
                        "Start min": row.get("start_elapsed_minutes"),
                        "End min": row.get("end_elapsed_minutes"),
                        "Duration min": duration,
                        "Status": row.get("interval_status"),
                    }
                )
    if not gaps.empty:
        for _, row in gaps.iterrows():
            duration = to_float(row.get("gap_minutes"))
            if duration is not None and 0 < duration < threshold_minutes:
                records.append(
                    {
                        "Layer": "Actual critical-path gap",
                        "Name": f"{row.get('event_label')} -> {row.get('next_event_label')}",
                        "Start min": row.get("gap_start_elapsed_minutes"),
                        "End min": row.get("gap_end_elapsed_minutes"),
                        "Duration min": duration,
                        "Status": row.get("assignment_confidence"),
                    }
                )
    if not target_steps.empty:
        for _, row in target_steps.iterrows():
            duration = to_float(row.get("actual_duration_minutes"))
            if duration is not None and 0 < abs(duration) < threshold_minutes:
                records.append(
                    {
                        "Layer": "Workflow target step actual",
                        "Name": row.get("step_label"),
                        "Start min": row.get("actual_start_elapsed_minutes"),
                        "End min": row.get("actual_end_elapsed_minutes"),
                        "Duration min": duration,
                        "Status": row.get("timestamp_status"),
                    }
                )
    return pd.DataFrame(records)


def target_summary_values(
    selected_case: pd.DataFrame,
    gaps: pd.DataFrame,
    target_steps: pd.DataFrame,
) -> dict[str, object]:
    actual_elapsed = None
    if not selected_case.empty:
        actual_elapsed = to_float(selected_case.iloc[0].get("order_to_delivered_minutes"))
    if actual_elapsed is None and not gaps.empty:
        actual_elapsed = to_float(gaps["gap_end_elapsed_minutes"].max())

    ideal_elapsed = None
    if not target_steps.empty and "ideal_end_elapsed_minutes" in target_steps.columns:
        ideal_values = pd.to_numeric(target_steps["ideal_end_elapsed_minutes"], errors="coerce").dropna()
        if not ideal_values.empty:
            ideal_elapsed = float(ideal_values.max())

    overrun_col = pd.to_numeric(
        target_steps.get("target_overrun_minutes", pd.Series(dtype=float)),
        errors="coerce",
    ).fillna(0)
    largest_step = "n/a"
    largest_overrun = None
    if not target_steps.empty and not overrun_col.empty and overrun_col.max() > 0:
        idx = overrun_col.idxmax()
        largest_step = str(target_steps.loc[idx].get("step_label", "Unknown step"))
        largest_overrun = float(overrun_col.loc[idx])

    ambiguous_minutes = 0.0
    unexplained_minutes = 0.0
    if not gaps.empty:
        gap_minutes = pd.to_numeric(gaps["gap_minutes"], errors="coerce").fillna(0)
        ambiguous_minutes = float(gap_minutes[gaps["assigned_interval"].astype(str) == "ambiguous_overlap"].sum())
        unexplained_minutes = float(
            gap_minutes[gaps["assigned_interval"].astype(str).isin(["unexplained_gap", "missing_signal_gap"])].sum()
        )

    missing_count = 0
    if not target_steps.empty:
        target_status = target_steps.get("target_status", pd.Series("", index=target_steps.index)).fillna("").astype(str)
        timestamp_status = target_steps.get("timestamp_status", pd.Series("", index=target_steps.index)).fillna("").astype(str)
        missing_count = int(
            (
                target_status.isin(["tbd_target", "missing_target", "missing_or_invalid_actual"])
                | timestamp_status.isin(["missing_event_mapping", "missing_timestamp", "invalid_event_order"])
            ).sum()
        )

    return {
        "actual_elapsed": actual_elapsed,
        "ideal_elapsed": ideal_elapsed,
        "actual_minus_ideal": actual_elapsed - ideal_elapsed if actual_elapsed is not None and ideal_elapsed is not None else None,
        "largest_step": largest_step,
        "largest_overrun": largest_overrun,
        "ambiguous_minutes": ambiguous_minutes,
        "unexplained_minutes": unexplained_minutes,
        "missing_count": missing_count,
    }


def event_column_for_name(event_name: object) -> str:
    for spec in CRITICAL_PATH_EVENT_SPECS:
        if spec["event_name"] == event_name:
            return str(spec["column"])
    return ""


def rounded_minutes(value: object) -> float | None:
    number = to_float(value)
    if number is None:
        return None
    return number


def build_step_timestamp_difference_table(
    intervals: pd.DataFrame,
    gaps: pd.DataFrame,
    target_steps: pd.DataFrame,
) -> pd.DataFrame:
    records = []
    if not gaps.empty:
        for _, gap in gaps.sort_values("gap_sequence_number").iterrows():
            records.append(
                {
                    "chart_layer": "Actual critical path",
                    "step_label": f"{gap.get('event_label')} -> {gap.get('next_event_label')}",
                    "start_column": event_column_for_name(gap.get("event_name")),
                    "start_timestamp": format_timestamp_value(gap.get("gap_start")),
                    "end_column": event_column_for_name(gap.get("next_event_name")),
                    "end_timestamp": format_timestamp_value(gap.get("gap_end")),
                    "time_difference_minutes": rounded_minutes(gap.get("gap_minutes")),
                }
            )

    if not intervals.empty:
        valid_intervals = intervals[
            (intervals["interval_status"] == "valid")
            & pd.to_numeric(intervals["duration_minutes"], errors="coerce").gt(0)
        ].copy()
        for _, interval in valid_intervals.sort_values(["row_sequence", "interval_name"]).iterrows():
            records.append(
                {
                    "chart_layer": "Diagnostic interval",
                    "step_label": interval.get("interval_label"),
                    "start_column": interval.get("start_column"),
                    "start_timestamp": format_timestamp_value(interval.get("start_ts")),
                    "end_column": interval.get("end_column"),
                    "end_timestamp": format_timestamp_value(interval.get("end_ts")),
                    "time_difference_minutes": rounded_minutes(interval.get("duration_minutes")),
                }
            )

    if not target_steps.empty:
        for _, step in target_steps.sort_values(["step_sequence", "step_key"]).iterrows():
            records.append(
                {
                    "chart_layer": "Workflow target step",
                    "step_label": step.get("step_label"),
                    "start_column": step.get("start_event_name"),
                    "start_timestamp": format_timestamp_value(step.get("actual_start_ts")),
                    "end_column": step.get("end_event_name"),
                    "end_timestamp": format_timestamp_value(step.get("actual_end_ts")),
                    "time_difference_minutes": rounded_minutes(step.get("actual_duration_minutes")),
                }
            )

    return pd.DataFrame(records)


TARGET_STEP_ISSUE_EXPLANATIONS = {
    "missing_event_mapping": {
        "title": "Warehouse event mapping is missing",
        "problem": "One or both workflow events do not currently resolve to a timestamp column.",
        "why": (
            "The timing slide includes business events such as order sent or tablet acknowledgement, "
            "but the current export still carries placeholders like unmapped_tablet_order_ack_local."
        ),
    },
    "missing_timestamp": {
        "title": "Timestamp is blank for this delivery",
        "problem": "The event is mapped, but this selected delivery has a blank timestamp value.",
        "why": "The source system did not produce that timestamp for this delivery, or it was not present in the export.",
    },
    "invalid_event_order": {
        "title": "Timestamps are out of order",
        "problem": "The end timestamp is earlier than the start timestamp.",
        "why": "The dashboard does not turn this into negative delay; it keeps the row visible and marks it invalid.",
    },
    "tbd_delivery_flight_target": {
        "title": "Final delivery-flight target is TBD",
        "problem": "The workflow definition does not have a fixed target for the final delivery leg yet.",
        "why": "The timing slide marks the final picked-up/takeoff-to-delivered target as TBD, so it is excluded from target-overrun math.",
    },
    "tbd_target": {
        "title": "Target is TBD",
        "problem": "This workflow step does not have a configured target duration yet.",
        "why": "The step is intentionally visible, but it cannot be used as a fixed-target overrun calculation.",
    },
    "missing_target": {
        "title": "Target value is missing",
        "problem": "The workflow ledger did not provide target_minutes for this step.",
        "why": "Without a target duration, the dashboard cannot calculate a target overrun for this row.",
    },
    "unavailable": {
        "title": "Explanation unavailable",
        "problem": "This row has a status the dashboard does not have a specific explanation for yet.",
        "why": "The row is still shown so the missing or invalid condition is not hidden.",
    },
}


def target_step_issue_key(step: pd.Series) -> str:
    target_status = "" if pd.isna(step.get("target_status")) else str(step.get("target_status"))
    timestamp_status = "" if pd.isna(step.get("timestamp_status")) else str(step.get("timestamp_status"))
    start_event = "" if pd.isna(step.get("start_event_name")) else str(step.get("start_event_name"))
    end_event = "" if pd.isna(step.get("end_event_name")) else str(step.get("end_event_name"))
    if timestamp_status == "missing_event_mapping" or "unmapped_" in start_event or "unmapped_" in end_event:
        return "missing_event_mapping"
    if timestamp_status == "missing_timestamp":
        return "missing_timestamp"
    if timestamp_status == "invalid_event_order":
        return "invalid_event_order"
    if target_status == "tbd_target":
        comparability_group = "" if pd.isna(step.get("comparability_group")) else str(step.get("comparability_group"))
        if comparability_group == "delivery_flight":
            return "tbd_delivery_flight_target"
        return "tbd_target"
    if target_status == "missing_target":
        return "missing_target"
    return "unavailable"


def target_step_replacement_value(step: pd.Series) -> str:
    ideal_source = "" if pd.isna(step.get("ideal_duration_source")) else str(step.get("ideal_duration_source"))
    ideal_duration = to_float(step.get("ideal_duration_minutes"))
    target_duration = to_float(step.get("target_duration_minutes"))
    if ideal_source == "observed_delivery_step" and ideal_duration is not None:
        return (
            f"Observed final-leg duration used for the visible blue segment: "
            f"{format_minutes_label(ideal_duration, 1)} "
            f"({format_timestamp_value(step.get('actual_start_ts'))} -> {format_timestamp_value(step.get('actual_end_ts'))})."
        )
    if target_duration is not None:
        return f"Configured target_minutes used for the ideal blue path: {format_minutes_label(target_duration, 1)}."
    if ideal_duration is not None:
        return f"Ideal path duration used: {format_minutes_label(ideal_duration, 1)}."
    return "Unavailable - no replacement value was used; the step remains visible with missing/TBD timing."


def build_target_step_issue_rows(target_steps: pd.DataFrame) -> pd.DataFrame:
    if target_steps.empty:
        return pd.DataFrame()
    target_status = target_steps.get("target_status", pd.Series("", index=target_steps.index)).fillna("").astype(str)
    timestamp_status = target_steps.get("timestamp_status", pd.Series("", index=target_steps.index)).fillna("").astype(str)
    issue_steps = target_steps[
        target_status.isin(["tbd_target", "missing_target", "missing_or_invalid_actual"])
        | timestamp_status.isin(["missing_event_mapping", "missing_timestamp", "invalid_event_order"])
    ].copy()
    records = []
    for _, step in issue_steps.sort_values(["step_sequence", "step_key"]).iterrows():
        issue_key = target_step_issue_key(step)
        explanation = TARGET_STEP_ISSUE_EXPLANATIONS.get(issue_key, TARGET_STEP_ISSUE_EXPLANATIONS["unavailable"])
        records.append(
            {
                "cause_key": issue_key,
                "cause": explanation["title"],
                "step_label": step.get("step_label", step.get("step_key")),
                "problem": explanation["problem"],
                "replacement_value_used": target_step_replacement_value(step),
                "why_there_was_an_issue": explanation["why"],
                "target_status": step.get("target_status", ""),
                "timestamp_status": step.get("timestamp_status", ""),
                "source_confidence": step.get("source_confidence", ""),
            }
        )
    return pd.DataFrame(records)


def render_target_step_issue_explanations(target_steps: pd.DataFrame) -> None:
    st.subheader("Why target steps are missing, invalid, or TBD")
    st.caption(
        "These are the rows behind the Missing / invalid / TBD target steps count. Missing mapping is not treated as zero delay."
    )
    issue_rows = build_target_step_issue_rows(target_steps)
    if issue_rows.empty:
        st.success("No missing, invalid, or TBD workflow target steps for this selected delivery.")
        return

    for cause_key in issue_rows["cause_key"].dropna().unique():
        cause_rows = issue_rows[issue_rows["cause_key"] == cause_key].copy()
        explanation = TARGET_STEP_ISSUE_EXPLANATIONS.get(cause_key, TARGET_STEP_ISSUE_EXPLANATIONS["unavailable"])
        with st.expander(f"{explanation['title']} ({len(cause_rows)})", expanded=True):
            st.markdown(f"**Problem:** {explanation['problem']}")
            st.markdown(f"**Why it happens:** {explanation['why']}")
            display_frame(
                keep_columns(
                    cause_rows,
                    [
                        "step_label",
                        "replacement_value_used",
                        "target_status",
                        "timestamp_status",
                        "source_confidence",
                    ],
                ),
                height=min(220, 78 + 42 * len(cause_rows)),
            )


def render_step_timestamp_difference_section(
    intervals: pd.DataFrame,
    gaps: pd.DataFrame,
    target_steps: pd.DataFrame,
) -> None:
    st.subheader("Timestamp differences by step")
    st.caption(
        "For each chart layer, this shows the data columns, exact timestamps, and simple timestamp difference in minutes."
    )
    display_frame(
        build_step_timestamp_difference_table(intervals, gaps, target_steps),
        height=360,
    )
    render_target_step_issue_explanations(target_steps)


# Keep the three timeline layers separate:
# diagnostic intervals are actual timestamp spans and may overlap;
# actual critical-path gaps are non-overlapping wall-clock slices;
# the ideal workflow-target path is cumulative fixed target duration, not mart ETA loss.
def render_critical_path_overlap_chart(
    selected_case: pd.DataFrame,
    workflow_ledger: pd.DataFrame,
    debug_mode: bool = False,
) -> None:
    st.subheader("Actual path vs workflow-target path")
    st.caption(
        "Red is what actually happened. Dashed blue is the cumulative fixed workflow-target path. "
        "Diagnostic bars remain in the background to show overlapping timestamp intervals."
    )

    target_steps_raw = selected_workflow_ledger_rows(selected_case, workflow_ledger)
    target_steps = prepare_ideal_target_steps(target_steps_raw)

    chart_data = critical_path_chart_data(selected_case, target_steps)
    intervals = chart_data["intervals"]
    events = chart_data["events"]
    gaps = chart_data["gaps"]
    rows = chart_data["rows"]
    target_steps = chart_data["target_steps"]

    if selected_case.empty:
        st.info("Select a delivery to show the critical-path overlap chart.")
        return
    if intervals.empty or events.empty or gaps.empty or rows.empty:
        st.warning("Not enough timestamp data is available to draw the critical-path overlap chart.")
        return

    valid_intervals = intervals[
        (intervals["interval_status"] == "valid")
        & pd.to_numeric(intervals["duration_minutes"], errors="coerce").gt(0)
        & intervals["y_position"].notna()
    ].copy()
    if valid_intervals.empty:
        st.warning("No valid diagnostic intervals are available for the selected delivery.")
        return

    total_elapsed = to_float(selected_case.iloc[0].get("order_to_delivered_minutes"))
    if total_elapsed is None and "event_elapsed_minutes" in events.columns:
        delivered = events[events["event_name"] == "delivered"]
        if not delivered.empty:
            total_elapsed = to_float(delivered.iloc[0].get("event_elapsed_minutes"))
    gap_sum = pd.to_numeric(gaps["gap_minutes"], errors="coerce").sum()
    visible_interval_sum = pd.to_numeric(valid_intervals["duration_minutes"], errors="coerce").sum()
    summary = target_summary_values(selected_case, gaps, target_steps)

    metric_cols = st.columns(4)
    with metric_cols[0]:
        metric_card("Actual elapsed minutes", summary["actual_elapsed"], suffix=" min", decimals=2)
    with metric_cols[1]:
        metric_card("Ideal target elapsed minutes", summary["ideal_elapsed"], suffix=" min", decimals=2)
    with metric_cols[2]:
        metric_card("Actual minus ideal minutes", summary["actual_minus_ideal"], suffix=" min", decimals=2)
    with metric_cols[3]:
        metric_card("Largest target overrun", summary["largest_overrun"], suffix=" min", decimals=2)
        st.caption(str(summary["largest_step"]))

    metric_cols_2 = st.columns(4)
    with metric_cols_2[0]:
        metric_card("Ambiguous overlap minutes", summary["ambiguous_minutes"], suffix=" min", decimals=2)
    with metric_cols_2[1]:
        metric_card("Unexplained gap minutes", summary["unexplained_minutes"], suffix=" min", decimals=2)
    with metric_cols_2[2]:
        metric_card("Missing / invalid / TBD target steps", summary["missing_count"])
    with metric_cols_2[3]:
        metric_card("Diagnostic interval sum, not additive", visible_interval_sum, suffix=" min", decimals=2)

    if go is None:
        st.warning("Plotly graph_objects is unavailable, so only the chart-ready tables are shown.")
        if debug_mode:
            display_frame(gap_supporting_table(gaps), height=360)
            render_step_timestamp_difference_section(intervals, gaps, target_steps)
        return

    row_lookup = rows.set_index("row_key")["y_position"].to_dict()
    valid_intervals["y_position"] = valid_intervals["row_key"].map(row_lookup)
    valid_intervals["start_elapsed_label"] = valid_intervals["start_elapsed_minutes"].map(format_minutes_label)
    valid_intervals["end_elapsed_label"] = valid_intervals["end_elapsed_minutes"].map(format_minutes_label)
    valid_intervals["duration_label"] = valid_intervals["duration_minutes"].map(format_minutes_label)
    gap_points = build_critical_path_points(gaps)
    if not gap_points.empty:
        gap_points["y_plot"] = gap_points["y"] - 0.18
        gap_points["elapsed_label"] = gap_points["x"].map(format_minutes_label)
    gap_hover = gaps.copy()
    gap_hover["y_plot"] = gap_hover["y_position"] - 0.18
    gap_hover["gap_midpoint_minutes"] = (
        gap_hover["gap_start_elapsed_minutes"] + gap_hover["gap_end_elapsed_minutes"]
    ) / 2.0
    gap_hover["gap_start_elapsed_label"] = gap_hover["gap_start_elapsed_minutes"].map(format_minutes_label)
    gap_hover["gap_end_elapsed_label"] = gap_hover["gap_end_elapsed_minutes"].map(format_minutes_label)
    gap_hover["gap_label"] = gap_hover["gap_minutes"].map(format_minutes_label)
    ideal_points = build_ideal_path_points(target_steps)
    if not ideal_points.empty:
        ideal_points["y_plot"] = ideal_points["y"] + 0.18

    fig = go.Figure()
    interval_customdata = valid_intervals[
        [
            "interval_name",
            "start_elapsed_label",
            "end_elapsed_label",
            "duration_label",
            "start_ts",
            "end_ts",
            "interval_status",
            "assignment_note",
        ]
    ].values
    fig.add_trace(
        go.Bar(
            x=valid_intervals["duration_minutes"],
            y=valid_intervals["y_position"],
            base=valid_intervals["start_elapsed_minutes"],
            orientation="h",
            width=0.72,
            name="Diagnostic intervals",
            marker={
                "color": "rgba(51, 123, 169, 0.68)",
                "line": {"color": "rgba(147, 197, 253, 1.0)", "width": 1.8},
                "pattern": {"shape": "/", "solidity": 0.18},
            },
            customdata=interval_customdata,
            hovertemplate=(
                "<b>%{customdata[0]}</b><br>"
                "Start: %{customdata[1]}<br>"
                "End: %{customdata[2]}<br>"
                "Duration: %{customdata[3]}<br>"
                "Start timestamp: %{customdata[4]}<br>"
                "End timestamp: %{customdata[5]}<br>"
                "Status: %{customdata[6]}<br>"
                "%{customdata[7]}"
                "<extra>Diagnostic interval</extra>"
            ),
        )
    )
    tiny_intervals = valid_intervals[pd.to_numeric(valid_intervals["duration_minutes"], errors="coerce").between(0, 0.5, inclusive="neither")]
    if not tiny_intervals.empty:
        tiny_intervals = tiny_intervals.copy()
        tiny_intervals["duration_label"] = tiny_intervals["duration_minutes"].map(format_minutes_label)
        tick_x = []
        tick_y = []
        for _, row in tiny_intervals.iterrows():
            tick_x.extend([row["start_elapsed_minutes"], row["end_elapsed_minutes"]])
            tick_y.extend([row["y_position"], row["y_position"]])
        fig.add_trace(
            go.Scatter(
                x=tick_x,
                y=tick_y,
                mode="markers",
                name="Short interval endpoints",
                marker={"symbol": "line-ns-open", "size": 18, "color": "rgba(191, 219, 254, 1.0)"},
                hoverinfo="skip",
            )
        )
        fig.add_trace(
            go.Scatter(
                x=(tiny_intervals["start_elapsed_minutes"] + tiny_intervals["end_elapsed_minutes"]) / 2.0,
                y=tiny_intervals["y_position"],
                mode="markers",
                name="Short interval midpoint",
                marker={
                    "symbol": "diamond",
                    "size": 8,
                    "color": "rgba(191, 219, 254, 1.0)",
                    "line": {"color": "rgba(15, 23, 42, 0.95)", "width": 0.8},
                },
                customdata=tiny_intervals[["interval_name", "duration_label"]].values,
                hovertemplate="<b>%{customdata[0]}</b><br>Duration: %{customdata[1]}<extra>Short interval</extra>",
            )
        )

    path_customdata = gap_points[["event_label", "event_name", "assigned_interval", "elapsed_label"]].values
    fig.add_trace(
        go.Scatter(
            x=gap_points["x"],
            y=gap_points["y_plot"],
            mode="lines+markers",
            name="Actual critical path",
            line={"color": "rgb(205, 32, 42)", "width": 3, "shape": "linear"},
            marker={
                "color": "rgb(205, 32, 42)",
                "size": 8,
                "line": {"color": "white", "width": 1.2},
            },
            customdata=path_customdata,
            hovertemplate=(
                "<b>%{customdata[0]}</b><br>"
                "Event key: %{customdata[1]}<br>"
                "Elapsed: %{customdata[3]}<br>"
                "Path row: %{customdata[2]}"
                "<extra>Critical-path event</extra>"
            ),
        )
    )

    if not ideal_points.empty:
        ideal_hover = ideal_points.copy()
        ideal_hover["ideal_start_elapsed_label"] = ideal_hover["ideal_start_elapsed_minutes"].map(format_minutes_label)
        ideal_hover["ideal_end_elapsed_label"] = ideal_hover["ideal_end_elapsed_minutes"].map(format_minutes_label)
        ideal_hover["ideal_duration_label"] = ideal_hover["ideal_duration_minutes"].map(format_minutes_label)
        ideal_hover["target_duration_label"] = ideal_hover["target_duration_minutes"].map(format_minutes_label)
        ideal_hover["ideal_duration_source_label"] = (
            ideal_hover.get("ideal_duration_source", pd.Series("", index=ideal_hover.index))
            .fillna("")
            .map(
                {
                    "target": "workflow target",
                    "observed_delivery_step": "observed delivery step",
                    "missing_target": "missing target",
                }
            )
            .fillna("missing target")
        )
        ideal_customdata = ideal_hover[
            [
                "step_label",
                "ideal_start_elapsed_label",
                "ideal_end_elapsed_label",
                "ideal_duration_label",
                "target_duration_label",
                "ideal_duration_source_label",
                "target_status",
                "source_confidence",
                "caveat",
            ]
        ].values
        fig.add_trace(
            go.Scatter(
                x=ideal_points["x"],
                y=ideal_points["y_plot"],
                mode="lines+markers",
                name="Ideal workflow-target path",
                line={"color": "rgb(56, 139, 232)", "width": 2.2, "dash": "dash", "shape": "linear"},
                marker={
                    "color": "rgb(56, 139, 232)",
                    "size": 7,
                    "line": {"color": "white", "width": 0.9},
                },
                customdata=ideal_customdata,
                hovertemplate=(
                    "<b>%{customdata[0]}</b><br>"
                    "Ideal start: %{customdata[1]}<br>"
                    "Ideal end: %{customdata[2]}<br>"
                    "Path duration: %{customdata[3]}<br>"
                    "Target duration: %{customdata[4]}<br>"
                    "Path duration source: %{customdata[5]}<br>"
                    "Target status: %{customdata[6]}<br>"
                    "Source confidence: %{customdata[7]}<br>"
                    "%{customdata[8]}"
                    "<extra>Ideal path</extra>"
                ),
            )
        )

    gap_customdata = gap_hover[
        [
            "event_label",
            "next_event_label",
            "gap_start_elapsed_label",
            "gap_end_elapsed_label",
            "gap_label",
            "assigned_interval_label",
            "active_interval_count",
            "active_intervals_during_gap",
            "assignment_confidence",
            "assignment_reason",
        ]
    ].values
    fig.add_trace(
        go.Scatter(
            x=gap_hover["gap_midpoint_minutes"],
            y=gap_hover["y_plot"],
            mode="markers",
            name="Gap assignment details",
            marker={
                "symbol": "diamond",
                "size": 9,
                "color": "rgb(205, 32, 42)",
                "line": {"color": "white", "width": 1},
            },
            customdata=gap_customdata,
            hovertemplate=(
                "<b>%{customdata[0]} -> %{customdata[1]}</b><br>"
                "Gap start: %{customdata[2]}<br>"
                "Gap end: %{customdata[3]}<br>"
                "Gap: %{customdata[4]}<br>"
                "Assigned row: %{customdata[5]}<br>"
                "Active interval count: %{customdata[6]}<br>"
                "Active intervals: %{customdata[7]}<br>"
                "Confidence: %{customdata[8]}<br>"
                "%{customdata[9]}"
                "<extra>Critical-path gap</extra>"
            ),
        )
    )

    if not target_steps.empty:
        delta_rows = target_steps[
            target_steps["y_position"].notna()
            & pd.to_numeric(target_steps["end_delta_minutes"], errors="coerce").abs().ge(1.0)
        ].copy()
        for _, row in delta_rows.iterrows():
            delta = to_float(row.get("end_delta_minutes"))
            if delta is None:
                continue
            x_value = to_float(row.get("actual_end_elapsed_minutes"))
            if x_value is None:
                x_value = to_float(row.get("ideal_end_elapsed_minutes"))
            if x_value is None:
                continue
            color = "rgb(205, 32, 42)" if delta > 0 else "rgb(18, 150, 120)"
            fig.add_annotation(
                x=x_value,
                y=float(row["y_position"]) - 0.42,
                text=format_signed_minutes_label(delta),
                showarrow=False,
                font={"color": color, "size": 11},
                bgcolor="rgba(15, 23, 42, 0.72)",
                bordercolor=color,
                borderwidth=1,
            )

    max_x = max(
        float(valid_intervals["end_elapsed_minutes"].max()),
        float(gaps["gap_end_elapsed_minutes"].max()),
        float(total_elapsed or 0),
        float(summary["ideal_elapsed"] or 0),
    )
    min_x = min(0.0, float(valid_intervals["start_elapsed_minutes"].min()))
    fig.update_layout(
        height=max(420, 58 * len(rows) + 120),
        barmode="overlay",
        bargap=0.22,
        margin={"l": 20, "r": 30, "t": 20, "b": 60},
        legend={"orientation": "h", "yanchor": "bottom", "y": 1.02, "xanchor": "left", "x": 0},
        xaxis={
            "title": "Elapsed minutes since order creation",
            "range": [min_x - 0.5, max_x + max(1.0, max_x * 0.03)],
            "showgrid": True,
            "zeroline": True,
            "zerolinecolor": "rgba(0,0,0,0.5)",
        },
        yaxis={
            "title": None,
            "tickmode": "array",
            "tickvals": rows["y_position"].tolist(),
            "ticktext": rows["row_label"].tolist(),
            "autorange": "reversed",
            "showgrid": True,
        },
    )
    render_plotly_chart(fig)
    if debug_mode:
        render_step_timestamp_difference_section(intervals, gaps, target_steps)


def delivery_key_column(df: pd.DataFrame) -> str | None:
    for column in ["delivery_id", "order_id", "mission_id"]:
        if column in df.columns:
            return column
    return None


def valid_identifier(value: object) -> bool:
    return format_identifier_value(value) != "Unavailable"


def quantile_value(series: pd.Series, quantile: float) -> float | None:
    numeric = pd.to_numeric(series, errors="coerce").dropna()
    if numeric.empty:
        return None
    return float(numeric.quantile(quantile))


def stage_sort_value(assigned_interval: object) -> float:
    if pd.isna(assigned_interval):
        return 9999.0
    return float(row_sequence_for_interval(str(assigned_interval)))


@st.cache_data(show_spinner=False)
def build_all_critical_path_gap_rows(case_file: pd.DataFrame) -> pd.DataFrame:
    if case_file.empty:
        return pd.DataFrame()

    key_column = delivery_key_column(case_file)
    records = []
    for row_index, row in case_file.iterrows():
        selected_case = row.to_frame().T
        intervals = build_diagnostic_interval_rows(selected_case)
        events = build_critical_path_event_rows(selected_case)
        gaps = build_critical_path_gap_rows(selected_case, intervals, events)
        if gaps.empty:
            continue

        gaps = gaps.copy()
        delivery_key = row.get(key_column) if key_column else row_index
        gaps["delivery_key"] = str(delivery_key)
        for column in [
            "local_order_date",
            "partner_name",
            "partner_site_name",
            "zipline_site_name",
            "workflow_process_path",
            "loading_type_label",
            "order_placement_type_candidate",
            "delivery_id",
            "order_id",
            "delivery_intent_id",
            "mission_id",
            "order_to_delivered_minutes",
        ]:
            if column in case_file.columns:
                gaps[column] = row.get(column)
        gaps["stage_sort_value"] = gaps["assigned_interval"].map(stage_sort_value)
        records.append(gaps)

    if not records:
        return pd.DataFrame()
    return pd.concat(records, ignore_index=True)


def filter_chain_case_file(case_file: pd.DataFrame) -> pd.DataFrame:
    filtered = case_file.copy()
    if "partner_site_name" not in filtered.columns:
        filtered.attrs["needs_location"] = False
        return filtered

    with st.container(border=True):
        location_options = sorted(value for value in filtered["partner_site_name"].dropna().unique())
        selected_locations = st.multiselect(
            "Restaurant location",
            options=location_options,
            default=[],
            key="chain_filter_partner_site_name",
            placeholder="Select restaurant location",
        )
    if not selected_locations:
        empty = filtered.iloc[0:0].copy()
        empty.attrs["needs_location"] = True
        return empty

    filtered = filtered[filtered["partner_site_name"].isin(selected_locations)].copy()
    filtered.attrs["needs_location"] = False

    filter_specs = [
        ("workflow_process_path", "Slide workflow process"),
        ("loading_type_label", "Loading method"),
        ("order_placement_type_candidate", "How the order reached the restaurant"),
    ]

    with st.container(border=True):
        cols = st.columns(3)
        for idx, (column, label) in enumerate(filter_specs):
            if column not in filtered.columns:
                continue
            options = sorted(value for value in filtered[column].dropna().unique())
            selected_values = select_all_multiselect(
                label,
                options,
                key=f"chain_filter_{column}",
                container=cols[idx],
            )
            if selected_values:
                filtered = filtered[filtered[column].isin(selected_values)].copy()
            else:
                filtered = filtered.iloc[0:0].copy()

    if "local_order_date" in filtered.columns and not filtered.empty:
        dates = pd.to_datetime(filtered["local_order_date"], errors="coerce").dt.date.dropna()
        if not dates.empty:
            min_date = dates.min()
            max_date = dates.max()
            with st.container(border=True):
                selected_date_range = st.date_input(
                    "Local order date",
                    value=(min_date, max_date),
                    min_value=min_date,
                    max_value=max_date,
                    key="chain_filter_local_order_date",
                )
            if isinstance(selected_date_range, tuple) and len(selected_date_range) == 2:
                start_date, end_date = selected_date_range
                row_dates = pd.to_datetime(filtered["local_order_date"], errors="coerce").dt.date
                filtered = filtered[(row_dates >= start_date) & (row_dates <= end_date)].copy()

    return filtered


def filtered_gap_rows(all_gaps: pd.DataFrame, filtered_case_file: pd.DataFrame) -> pd.DataFrame:
    if all_gaps.empty or filtered_case_file.empty:
        return pd.DataFrame()
    key_column = delivery_key_column(filtered_case_file)
    if key_column is None:
        return pd.DataFrame()
    keys = set(filtered_case_file[key_column].astype(str))
    return all_gaps[all_gaps["delivery_key"].astype(str).isin(keys)].copy()


def build_delivery_stage_minutes(gaps: pd.DataFrame) -> pd.DataFrame:
    if gaps.empty:
        return pd.DataFrame()
    working = gaps.copy()
    working["gap_minutes"] = pd.to_numeric(working["gap_minutes"], errors="coerce").fillna(0)
    columns = [
        "delivery_key",
        "delivery_id",
        "order_id",
        "partner_name",
        "partner_site_name",
        "workflow_process_path",
        "loading_type_label",
        "order_placement_type_candidate",
        "assigned_interval",
        "assigned_interval_label",
    ]
    grouped = (
        working.groupby([column for column in columns if column in working.columns], dropna=False)
        .agg(
            stage_minutes=("gap_minutes", "sum"),
            gap_count=("gap_minutes", "size"),
            stage_sort_value=("stage_sort_value", "min"),
        )
        .reset_index()
    )
    return grouped


def stage_distribution_delivery_type(value: object) -> str:
    text = format_identifier_value(value)
    return "Unknown delivery type" if text == "Unavailable" else text


def add_stage_distribution_delivery_type(delivery_stage: pd.DataFrame) -> pd.DataFrame:
    rows = delivery_stage.copy()
    rows["delivery_type_label"] = rows.get(
        "loading_type_label",
        pd.Series("Unknown delivery type", index=rows.index),
    ).map(stage_distribution_delivery_type)
    return rows


def stage_distribution_type_order(delivery_stage: pd.DataFrame) -> list[str]:
    rows = add_stage_distribution_delivery_type(delivery_stage)
    if rows.empty:
        return []
    rows["stage_minutes"] = pd.to_numeric(rows["stage_minutes"], errors="coerce").fillna(0)
    return (
        rows.groupby("delivery_type_label")["stage_minutes"]
        .sum()
        .sort_values(ascending=False)
        .index.tolist()
    )


STAGE_DISTRIBUTION_COLOR_PALETTE = [
    "#2563eb",
    "#059669",
    "#d97706",
    "#7c3aed",
    "#dc2626",
    "#0891b2",
    "#4b5563",
    "#be123c",
    "#65a30d",
    "#9333ea",
    "#0f766e",
    "#b45309",
]


def stage_distribution_stage_order(
    delivery_stage: pd.DataFrame,
    limit: int | None = None,
    sort_by_total: bool = False,
) -> list[str]:
    if delivery_stage.empty:
        return []
    rows = delivery_stage.copy()
    rows["stage_minutes"] = pd.to_numeric(rows["stage_minutes"], errors="coerce").fillna(0)
    grouped = (
        rows.groupby("assigned_interval_label", as_index=False)
        .agg(
            stage_sort_value=("stage_sort_value", "min"),
            total_stage_minutes=("stage_minutes", "sum"),
        )
    )
    if sort_by_total:
        grouped = grouped.sort_values("total_stage_minutes", ascending=False)
    else:
        grouped = grouped.sort_values(["stage_sort_value", "total_stage_minutes"], ascending=[True, False])
    if limit is not None:
        grouped = grouped.head(limit)
    return grouped["assigned_interval_label"].tolist()


def stage_distribution_color_map(delivery_stage: pd.DataFrame) -> dict[str, str]:
    stage_order = stage_distribution_stage_order(delivery_stage)
    return {
        stage_label: STAGE_DISTRIBUTION_COLOR_PALETTE[idx % len(STAGE_DISTRIBUTION_COLOR_PALETTE)]
        for idx, stage_label in enumerate(stage_order)
    }


def add_stage_distribution_box_traces(
    fig: go.Figure,
    chart_rows: pd.DataFrame,
    stage_order: list[str],
    color_by_stage: dict[str, str],
    delivery_type_label: str | None = None,
    row: int | None = None,
) -> None:
    for stage_label in stage_order:
        rows = chart_rows[chart_rows["assigned_interval_label"] == stage_label]
        if rows.empty:
            continue
        hover_lines = [f"<b>{stage_label}</b>"]
        if delivery_type_label is not None:
            hover_lines.append(f"Delivery type: {delivery_type_label}")
        hover_lines.append("Delivery-stage minutes: %{customdata}")
        stage_color = color_by_stage.get(str(stage_label), "#64748b")
        trace = go.Box(
            x=[stage_label] * len(rows),
            y=rows["stage_minutes"],
            name=str(stage_label),
            boxpoints="outliers",
            marker={"size": 4, "color": stage_color},
            line={"width": 1.5, "color": stage_color},
            showlegend=False,
            customdata=rows["stage_minutes"].map(format_minutes_label).to_numpy(),
            hovertemplate="<br>".join(hover_lines) + "<extra>Stage distribution</extra>",
        )
        if row is None:
            fig.add_trace(trace)
        else:
            fig.add_trace(trace, row=row, col=1)


def stage_distribution_y_range(chart_rows: pd.DataFrame) -> list[float] | None:
    minutes = pd.to_numeric(chart_rows.get("stage_minutes", pd.Series(dtype=float)), errors="coerce").dropna()
    if minutes.empty:
        return None
    max_minutes = max(float(minutes.max()), 1.0)
    return [0, max_minutes * 1.08]


def render_split_stage_distribution_chart(delivery_stage: pd.DataFrame) -> None:
    rows = add_stage_distribution_delivery_type(delivery_stage)
    delivery_types = stage_distribution_type_order(rows)
    color_by_stage = stage_distribution_color_map(rows)
    if not delivery_types or make_subplots is None:
        stage_order = stage_distribution_stage_order(rows, limit=10, sort_by_total=True)
        fig = go.Figure()
        add_stage_distribution_box_traces(fig, rows, stage_order, color_by_stage)
        apply_stage_distribution_layout(fig, stage_order)
        render_plotly_chart(fig)
        return

    type_counts = rows.groupby("delivery_type_label")["delivery_key"].nunique().to_dict()
    split_vertical_spacing = 0.04
    if len(delivery_types) > 1:
        split_vertical_spacing = min(0.2, 0.85 / (len(delivery_types) - 1))
    fig = make_subplots(
        rows=len(delivery_types),
        cols=1,
        shared_xaxes=False,
        vertical_spacing=split_vertical_spacing,
        subplot_titles=[
            f"{delivery_type} ({int(type_counts.get(delivery_type, 0)):,} deliveries)"
            for delivery_type in delivery_types
        ],
    )
    y_range = stage_distribution_y_range(rows)
    for row_number, delivery_type in enumerate(delivery_types, start=1):
        type_rows = rows[rows["delivery_type_label"] == delivery_type]
        type_stage_order = stage_distribution_stage_order(type_rows)
        add_stage_distribution_box_traces(
            fig,
            type_rows,
            type_stage_order,
            color_by_stage,
            delivery_type_label=delivery_type,
            row=row_number,
        )
        fig.update_yaxes(
            title_text="Minutes",
            range=y_range,
            showgrid=True,
            row=row_number,
            col=1,
        )
        fig.update_xaxes(
            tickangle=-35,
            categoryorder="array",
            categoryarray=type_stage_order,
            showticklabels=True,
            automargin=True,
            row=row_number,
            col=1,
        )
    fig.update_layout(
        height=max(640, 450 * len(delivery_types) + 180),
        margin={"l": 20, "r": 30, "t": 70, "b": 130},
        showlegend=False,
    )
    render_plotly_chart(fig)


def apply_stage_distribution_layout(fig: go.Figure, top_stages: list[str]) -> None:
    fig.update_layout(
        height=460,
        margin={"l": 20, "r": 30, "t": 20, "b": 120},
        yaxis={"title": "Minutes"},
        xaxis={
            "tickangle": -35,
            "categoryorder": "array",
            "categoryarray": top_stages,
        },
        showlegend=False,
    )


def render_stage_distribution_chart(delivery_stage: pd.DataFrame) -> None:
    header_cols = st.columns([0.84, 0.16], vertical_alignment="center")
    with header_cols[0]:
        st.subheader("Stage distribution across deliveries")
    with header_cols[1]:
        split_by_delivery_type = st.toggle(
            "Split",
            value=False,
            key="stage_distribution_split",
            help="Show separate stage-distribution charts by delivery type.",
        )
    st.caption("This shows delivery-level spread by stage; medians and outliers remain visible instead of being averaged away.")
    if delivery_stage.empty:
        st.info("No stage distribution is available for this selection.")
        return

    color_by_stage = stage_distribution_color_map(delivery_stage)
    top_stages = stage_distribution_stage_order(delivery_stage, limit=10, sort_by_total=True)
    shown = delivery_stage[delivery_stage["assigned_interval_label"].isin(top_stages)].copy()
    if go is None:
        if split_by_delivery_type:
            shown = add_stage_distribution_delivery_type(shown)
        display_frame(shown, height=380)
        return

    if split_by_delivery_type:
        render_split_stage_distribution_chart(delivery_stage)
        return

    fig = go.Figure()
    add_stage_distribution_box_traces(fig, shown, top_stages, color_by_stage)
    apply_stage_distribution_layout(fig, top_stages)
    render_plotly_chart(fig)


def filtered_workflow_ledger_rows(workflow_ledger: pd.DataFrame, filtered_case_file: pd.DataFrame) -> pd.DataFrame:
    if workflow_ledger.empty or filtered_case_file.empty:
        return pd.DataFrame()
    key_column = delivery_key_column(filtered_case_file)
    if key_column is None or key_column not in workflow_ledger.columns:
        return pd.DataFrame()
    keys = set(filtered_case_file[key_column].astype(str))
    return workflow_ledger[workflow_ledger[key_column].astype(str).isin(keys)].copy()


def render_target_overrun_section(
    target_rows: pd.DataFrame,
    delivered_count: int,
    debug_mode: bool = False,
) -> None:
    st.subheader("Workflow target overrun")
    st.caption(
        "This uses workflow ledger target-overrun rows. It is a separate operating-target lens, "
        "not extra elapsed time to add on top of the critical-path composition."
    )
    if target_rows.empty or delivered_count <= 0:
        st.info("No workflow target rows are available for this selection.")
        return

    target_rows = target_rows.copy()
    overrun_column = "step_target_overrun_minutes" if "step_target_overrun_minutes" in target_rows.columns else "target_overrun_minutes"
    target_rows["known_overrun_minutes"] = pd.to_numeric(target_rows.get(overrun_column), errors="coerce").fillna(0)
    target_rows["high_confidence_known_overrun_minutes"] = pd.to_numeric(
        target_rows.get("high_confidence_step_target_overrun_minutes", pd.Series(0, index=target_rows.index)),
        errors="coerce",
    ).fillna(0)
    target_rows["target_eligible"] = target_rows.get(
        "include_in_target_overrun",
        pd.Series(False, index=target_rows.index),
    ).map(truthy)
    target_rows["target_computable"] = target_rows.get(
        "target_status",
        pd.Series("", index=target_rows.index),
    ).fillna("").astype(str).eq("target_computable")

    process_rollup = (
        target_rows.groupby("comparability_group", dropna=False)
        .agg(
            known_overrun_minutes=("known_overrun_minutes", "sum"),
            high_confidence_known_overrun_minutes=("high_confidence_known_overrun_minutes", "sum"),
            expected_step_rows=("delivery_id", "size"),
            target_eligible_rows=("target_eligible", "sum"),
            target_computable_rows=("target_computable", "sum"),
            missing_event_mapping_rows=("timestamp_status", lambda values: values.fillna("").astype(str).eq("missing_event_mapping").sum()),
            missing_timestamp_rows=("timestamp_status", lambda values: values.fillna("").astype(str).eq("missing_timestamp").sum()),
            invalid_event_order_rows=("timestamp_status", lambda values: values.fillna("").astype(str).eq("invalid_event_order").sum()),
        )
        .reset_index()
    )
    process_rollup["known_overrun_minutes_per_delivery"] = process_rollup["known_overrun_minutes"] / delivered_count
    process_rollup["known_overrun_minutes_per_delivery_label"] = process_rollup[
        "known_overrun_minutes_per_delivery"
    ].map(format_minutes_label)
    process_rollup["known_overrun_minutes_label"] = process_rollup[
        "known_overrun_minutes"
    ].map(format_minutes_label)
    process_rollup["target_computation_rate_pct"] = (
        100.0
        * process_rollup["target_computable_rows"]
        / process_rollup["target_eligible_rows"].replace({0: pd.NA})
    )
    process_rollup["Process area"] = process_rollup["comparability_group"].apply(translate_value)
    process_rollup = process_rollup.sort_values("known_overrun_minutes_per_delivery", ascending=True)

    if go is None:
        display_frame(process_rollup, height=360)
    else:
        fig = go.Figure()
        fig.add_trace(
            go.Bar(
                x=process_rollup["known_overrun_minutes_per_delivery"],
                y=process_rollup["Process area"],
                orientation="h",
                marker={"color": "#0f766e"},
                customdata=process_rollup[
                    [
                        "known_overrun_minutes_label",
                        "known_overrun_minutes_per_delivery_label",
                        "target_computation_rate_pct",
                        "target_computable_rows",
                        "target_eligible_rows",
                    ]
                ].values,
                hovertemplate=(
                    "<b>%{y}</b><br>"
                    "Known overrun per delivery: %{customdata[1]}<br>"
                    "Total known overrun: %{customdata[0]}<br>"
                    "Target computation rate: %{customdata[2]:.1f}%<br>"
                    "Computable rows: %{customdata[3]:,.0f} of %{customdata[4]:,.0f}"
                    "<extra>Workflow target overrun</extra>"
                ),
            )
        )
        fig.update_layout(
            height=max(360, 36 * len(process_rollup) + 120),
            margin={"l": 20, "r": 30, "t": 20, "b": 60},
            xaxis={"title": "Known target-overrun minutes per completed delivery"},
            yaxis={"title": None},
        )
        render_plotly_chart(fig)

    step_rollup = (
        target_rows.groupby(["step_label", "comparability_group", "source_confidence"], dropna=False)
        .agg(
            known_overrun_minutes=("known_overrun_minutes", "sum"),
            high_confidence_known_overrun_minutes=("high_confidence_known_overrun_minutes", "sum"),
            delivered_rows=("delivery_id", "nunique"),
            target_eligible_rows=("target_eligible", "sum"),
            target_computable_rows=("target_computable", "sum"),
        )
        .reset_index()
    )
    step_rollup["known_overrun_minutes_per_delivery"] = step_rollup["known_overrun_minutes"] / delivered_count
    step_rollup["target_computation_rate_pct"] = (
        100.0
        * step_rollup["target_computable_rows"]
        / step_rollup["target_eligible_rows"].replace({0: pd.NA})
    )
    display_columns = [
        "step_label",
        "comparability_group",
        "source_confidence",
        "delivered_rows",
        "target_computation_rate_pct",
        "known_overrun_minutes",
        "known_overrun_minutes_per_delivery",
        "high_confidence_known_overrun_minutes",
    ]
    display_friendly_frame(
        step_rollup.sort_values("known_overrun_minutes", ascending=False).head(20),
        display_columns,
        height=360,
        row_noun="workflow steps",
        raw_expander=debug_mode,
    )


def render_event_completeness_section(filtered_case_file: pd.DataFrame) -> None:
    st.subheader("Event timestamp coverage")
    if filtered_case_file.empty:
        st.info("No deliveries are available for timestamp coverage.")
        return
    origin_values = filtered_case_file.get("time_order_created_local", pd.Series(pd.NA, index=filtered_case_file.index)).map(parse_timestamp)
    records = []
    total_rows = len(filtered_case_file)
    for spec in CRITICAL_PATH_EVENT_SPECS:
        column = str(spec["column"])
        if column not in filtered_case_file.columns:
            continue
        timestamps = filtered_case_file[column].map(parse_timestamp)
        elapsed = (timestamps - origin_values).dt.total_seconds() / 60.0
        records.append(
            {
                "event_label": spec["event_label"],
                "event_source_field": column,
                "present_rows": int(timestamps.notna().sum()),
                "present_rate_pct": 100.0 * timestamps.notna().sum() / total_rows if total_rows else None,
                "p50_elapsed_minutes": quantile_value(elapsed, 0.5),
                "p90_elapsed_minutes": quantile_value(elapsed, 0.9),
            }
        )
    display_friendly_frame(pd.DataFrame(records), height=420, row_noun="events", raw_expander=False)


PICKUP_STAGE_LABELS = {
    "Pickup started -> arrived",
    "Partner prep complete -> runner on site",
    "Pickup arrived -> completed",
}

LOAD_STAGE_LABELS = {
    "Ready to load -> load started",
    "Load started -> completed",
    "Loaded -> picked up [Zipping Point]",
    "Loaded -> takeoff [Kiosk]",
    "Preflight -> launch",
}

ACTOR_CONTEXT_SPECS = [
    ("Pickup task completed by user", "task_partner_pickup_completed_by_user_id", "Pickup", PICKUP_STAGE_LABELS),
    ("Pickup task claimed by user", "task_partner_pickup_claimed_by_user_id", "Pickup", PICKUP_STAGE_LABELS),
    ("Pickup completed by user", "pick_completed_by_user_id", "Pickup", PICKUP_STAGE_LABELS),
    ("Load task completed by user", "task_load_completed_by_user_id", "Load", LOAD_STAGE_LABELS),
    ("Load task claimed by user", "task_load_claimed_by_user_id", "Load", LOAD_STAGE_LABELS),
    ("Load operator", "load_operator_user_id", "Load", LOAD_STAGE_LABELS),
]

ROLE_STAGE_LABELS = {
    "Pickup": PICKUP_STAGE_LABELS,
    "Load": LOAD_STAGE_LABELS,
}

RUNNER_REVIEW_COPY_COLUMNS = [
    "local_order_date",
    "delivery_id",
    "order_id",
    "partner_name",
    "partner_site_name",
    "workflow_process_path",
    "loading_type_label",
    "order_placement_type_candidate",
    "order_to_delivered_minutes",
    "task_partner_pickup_claimed_local",
    "task_partner_pickup_arrived_local",
    "task_partner_pickup_completed_local",
    "task_partner_pickup_due_local",
    "time_partner_pickup_arrived_local",
    "time_partner_pickup_completed_local",
    "time_prep_completed_local",
    "time_ready_to_load_candidate_local",
    "task_load_claimed_local",
    "task_load_completed_local",
    "task_load_due_local",
    "time_load_started_local",
    "time_load_completed_local",
    "task_pickup_claimed_to_arrived_minutes",
    "task_pickup_arrived_to_completed_minutes",
    "task_pickup_claimed_to_completed_minutes",
    "task_pickup_claimed_after_prep_completed_minutes",
    "task_pickup_arrived_to_prep_completed_minutes",
    "task_pickup_completed_after_prep_completed_minutes",
    "task_pickup_completed_after_ready_to_load_minutes",
    "task_load_claimed_to_completed_minutes",
    "task_load_claimed_after_delivery_load_started_minutes",
    "task_load_completed_after_delivery_load_completed_minutes",
    "ready_to_load_to_load_started_minutes",
    "ready_to_load_to_load_completed_minutes",
    "load_started_to_completed_minutes",
]

RUNNER_ROLE_TIMESTAMP_COLUMNS = {
    "Pickup": [
        ("time_prep_completed_local", "Food marked ready"),
        ("time_partner_pickup_arrived_local", "Runner on site"),
        ("time_partner_pickup_completed_local", "Pickup completed"),
        ("task_partner_pickup_claimed_local", "Pickup task claimed"),
        ("task_partner_pickup_arrived_local", "Pickup task arrived"),
        ("task_partner_pickup_completed_local", "Pickup task completed"),
    ],
    "Load": [
        ("time_ready_to_load_candidate_local", "Ready to load"),
        ("time_load_started_local", "Load started"),
        ("time_load_completed_local", "Load completed"),
        ("task_load_claimed_local", "Load task claimed"),
        ("task_load_completed_local", "Load task completed"),
    ],
}

RUNNER_TIMING_SPECS = [
    {
        "role": "Pickup",
        "metric_label": "Task claimed -> runner arrived",
        "column": "task_pickup_claimed_to_arrived_minutes",
        "interpretation_guardrail": "Dispatch, task claiming, geography, and staffing can affect this interval.",
    },
    {
        "role": "Pickup",
        "metric_label": "Runner arrived -> pickup completed",
        "column": "task_pickup_arrived_to_completed_minutes",
        "interpretation_guardrail": "Can include handoff, restaurant readiness, packaging, and on-site coordination.",
    },
    {
        "role": "Pickup",
        "metric_label": "Task claimed -> pickup completed",
        "column": "task_pickup_claimed_to_completed_minutes",
        "interpretation_guardrail": "End-to-end task time; not a clean runner-only measure.",
    },
    {
        "role": "Load",
        "metric_label": "Load task claimed -> completed",
        "column": "task_load_claimed_to_completed_minutes",
        "interpretation_guardrail": "Task duration can include queueing, handoff, hardware, or process constraints.",
    },
    {
        "role": "Load",
        "metric_label": "Ready to load -> load started",
        "column": "ready_to_load_to_load_started_minutes",
        "interpretation_guardrail": "Can reflect availability, queueing, staffing, or signal timing.",
    },
    {
        "role": "Load",
        "metric_label": "Load started -> load completed",
        "column": "load_started_to_completed_minutes",
        "interpretation_guardrail": "Closest load-execution timing, but still workflow- and equipment-dependent.",
    },
    {
        "role": "Load",
        "metric_label": "Ready to load -> load completed",
        "column": "ready_to_load_to_load_completed_minutes",
        "interpretation_guardrail": "End-to-end loading window; not a personal performance score.",
    },
]

RUNNER_LATENESS_SPECS = [
    {
        "role": "Pickup",
        "task_label": "Pickup task",
        "due_column": "task_partner_pickup_due_local",
        "completed_column": "task_partner_pickup_completed_local",
        # TODO: Pickup lateness should become measured once task_partner_pickup_due_local is populated in the export.
        "guardrail": "Pickup due time can reflect dispatch policy, route distance, batching, and restaurant readiness.",
    },
    {
        "role": "Load",
        "task_label": "Load task",
        "due_column": "task_load_due_local",
        "completed_column": "task_load_completed_local",
        "guardrail": "Load due time can reflect queueing, hardware state, staffing, and workflow constraints.",
    },
]

RUNNER_TREND_PERIODS = {
    "7D": 7,
    "1M": 31,
    "3M": 93,
    "6M": 186,
    "All": None,
}


def join_unique_values(values: pd.Series, limit: int = 6) -> str:
    unique_values = []
    for value in values:
        text = format_identifier_value(value)
        if text == "Unavailable" or text in unique_values:
            continue
        unique_values.append(text)
        if len(unique_values) >= limit:
            break
    return ", ".join(unique_values)


def first_meaningful_value(values: pd.Series, default: str = "Unknown") -> str:
    for value in values:
        text = format_identifier_value(value)
        if text not in {"Unavailable", "Unknown"}:
            return text
    return default


def runner_selector_label(row: pd.Series) -> str:
    name = format_identifier_value(row.get("actor_name"))
    actor_id = format_identifier_value(row.get("actor_id"))
    if name in {"Unavailable", "Unknown"}:
        base = actor_id
    else:
        base = f"{name} ({actor_id})"
    return (
        f"{base} - {int(row.get('delivery_count', 0)):,} deliveries, "
        f"{format_identifier_value(row.get('roles'))}"
    )


def build_runner_delivery_facts(
    case_file: pd.DataFrame,
    gaps: pd.DataFrame,
    operator_lookup: pd.DataFrame,
) -> pd.DataFrame:
    if case_file.empty:
        return pd.DataFrame()
    key_column = delivery_key_column(case_file)
    if key_column is None:
        return pd.DataFrame()

    relevant_minutes: dict[tuple[str, str], float] = {}
    if not gaps.empty:
        gap_working = gaps.copy()
        gap_working["gap_minutes"] = pd.to_numeric(gap_working["gap_minutes"], errors="coerce").fillna(0)
        for role, stage_labels in ROLE_STAGE_LABELS.items():
            role_minutes = (
                gap_working[gap_working["assigned_interval_label"].isin(stage_labels)]
                .groupby("delivery_key")["gap_minutes"]
                .sum()
            )
            for delivery_key, minutes in role_minutes.items():
                relevant_minutes[(str(delivery_key), role)] = float(minutes)

    name_map = build_operator_name_map(operator_lookup)
    records = []
    for _, row in case_file.iterrows():
        delivery_key = str(row.get(key_column))
        for actor_source, source_column, actor_role, _ in ACTOR_CONTEXT_SPECS:
            if source_column not in case_file.columns or not valid_identifier(row.get(source_column)):
                continue
            actor_id = format_identifier_value(row.get(source_column))
            record = {
                "actor_id": actor_id,
                "actor_name": name_map.get(actor_id, "Unknown"),
                "actor_role": actor_role,
                "actor_source": actor_source,
                "actor_source_column": source_column,
                "delivery_key": delivery_key,
                "relevant_critical_path_minutes": relevant_minutes.get((delivery_key, actor_role), 0.0),
            }
            for column in RUNNER_REVIEW_COPY_COLUMNS:
                if column in case_file.columns:
                    record[column] = row.get(column)
            records.append(record)

    if not records:
        return pd.DataFrame()

    raw = pd.DataFrame(records)
    grouped_records = []
    for (actor_id, actor_role, delivery_key), group in raw.groupby(
        ["actor_id", "actor_role", "delivery_key"],
        dropna=False,
    ):
        first = group.iloc[0]
        record = {
            "actor_id": actor_id,
            "actor_name": first_meaningful_value(group["actor_name"]),
            "actor_role": actor_role,
            "delivery_key": delivery_key,
            "source_fields": join_unique_values(group["actor_source"], limit=8),
            "source_columns": join_unique_values(group["actor_source_column"], limit=8),
            "source_field_count": int(group["actor_source"].nunique(dropna=True)),
            "relevant_critical_path_minutes": float(
                pd.to_numeric(group["relevant_critical_path_minutes"], errors="coerce").fillna(0).max()
            ),
        }
        for column in RUNNER_REVIEW_COPY_COLUMNS:
            if column in raw.columns:
                record[column] = first.get(column)
        grouped_records.append(record)

    return pd.DataFrame(grouped_records)


def build_runner_catalog(runner_facts: pd.DataFrame) -> pd.DataFrame:
    if runner_facts.empty:
        return pd.DataFrame()
    catalog = (
        runner_facts.groupby("actor_id", dropna=False)
        .agg(
            actor_name=("actor_name", first_meaningful_value),
            delivery_count=("delivery_key", "nunique"),
            role_count=("actor_role", "nunique"),
            roles=("actor_role", lambda values: join_unique_values(values, limit=4)),
            total_relevant_critical_path_minutes=("relevant_critical_path_minutes", "sum"),
        )
        .reset_index()
    )
    catalog["selector_label"] = catalog.apply(runner_selector_label, axis=1)
    return catalog.sort_values(["delivery_count", "total_relevant_critical_path_minutes"], ascending=False)


def filter_runner_review_facts(runner_facts: pd.DataFrame, actor_id: str) -> pd.DataFrame:
    selected = runner_facts[runner_facts["actor_id"].astype(str) == str(actor_id)].copy()
    if selected.empty:
        return selected

    actor_key = re.sub(r"[^a-zA-Z0-9_]+", "_", str(actor_id))
    with st.container(border=True):
        control_cols = st.columns(3)
        site_options = sorted(selected.get("partner_site_name", pd.Series(dtype=object)).dropna().astype(str).unique())
        selected_sites = select_all_multiselect(
            "Restaurant location",
            site_options,
            key=f"runner_review_sites_{actor_key}",
            container=control_cols[0],
        )
        workflow_options = sorted(selected.get("workflow_process_path", pd.Series(dtype=object)).dropna().astype(str).unique())
        selected_workflows = select_all_multiselect(
            "Workflow process",
            workflow_options,
            key=f"runner_review_workflows_{actor_key}",
            container=control_cols[1],
        )
        loading_options = sorted(selected.get("loading_type_label", pd.Series(dtype=object)).dropna().astype(str).unique())
        selected_loading = select_all_multiselect(
            "Loading method",
            loading_options,
            key=f"runner_review_loading_{actor_key}",
            container=control_cols[2],
        )

    if selected_sites and "partner_site_name" in selected.columns:
        selected = selected[selected["partner_site_name"].astype(str).isin(selected_sites)].copy()
    if selected_workflows and "workflow_process_path" in selected.columns:
        selected = selected[selected["workflow_process_path"].astype(str).isin(selected_workflows)].copy()
    if selected_loading and "loading_type_label" in selected.columns:
        selected = selected[selected["loading_type_label"].astype(str).isin(selected_loading)].copy()

    if "local_order_date" in selected.columns and not selected.empty:
        dates = pd.to_datetime(selected["local_order_date"], errors="coerce").dt.date.dropna()
        if not dates.empty:
            with st.container(border=True):
                selected_date_range = st.date_input(
                    "Local order date",
                    value=(dates.min(), dates.max()),
                    min_value=dates.min(),
                    max_value=dates.max(),
                    key=f"runner_review_date_range_{actor_key}",
                )
            if isinstance(selected_date_range, tuple) and len(selected_date_range) == 2:
                start_date, end_date = selected_date_range
                row_dates = pd.to_datetime(selected["local_order_date"], errors="coerce").dt.date
                selected = selected[(row_dates >= start_date) & (row_dates <= end_date)].copy()

    return selected


def build_runner_timestamp_coverage(runner_facts: pd.DataFrame) -> pd.DataFrame:
    records = []
    if runner_facts.empty:
        return pd.DataFrame()
    for role, timestamp_columns in RUNNER_ROLE_TIMESTAMP_COLUMNS.items():
        role_rows = runner_facts[runner_facts["actor_role"] == role]
        role_deliveries = int(role_rows["delivery_key"].nunique())
        if role_rows.empty:
            continue
        for column, label in timestamp_columns:
            if column not in role_rows.columns:
                continue
            timestamps = role_rows[column].map(parse_timestamp)
            present_rows = int(timestamps.notna().sum())
            records.append(
                {
                    "actor_role": role,
                    "timestamp_label": label,
                    "timestamp_field": column,
                    "associated_deliveries": role_deliveries,
                    "present_rows": present_rows,
                    "present_rate_pct": 100.0 * present_rows / role_deliveries if role_deliveries else None,
                }
            )
    return pd.DataFrame(records)


def build_runner_timing_summary(runner_facts: pd.DataFrame) -> pd.DataFrame:
    records = []
    if runner_facts.empty:
        return pd.DataFrame()
    for spec in RUNNER_TIMING_SPECS:
        role = str(spec["role"])
        column = str(spec["column"])
        if column not in runner_facts.columns:
            continue
        role_rows = runner_facts[runner_facts["actor_role"] == role]
        associated_deliveries = int(role_rows["delivery_key"].nunique())
        if role_rows.empty:
            continue
        values = pd.to_numeric(role_rows[column], errors="coerce")
        measured = values.dropna()
        records.append(
            {
                "actor_role": role,
                "metric_label": spec["metric_label"],
                "associated_deliveries": associated_deliveries,
                "measured_deliveries": int(measured.count()),
                "measured_rate_pct": 100.0 * measured.count() / associated_deliveries if associated_deliveries else None,
                "p50_minutes": quantile_value(values, 0.5),
                "p90_minutes": quantile_value(values, 0.9),
                "average_minutes": float(measured.mean()) if not measured.empty else None,
                "max_minutes": float(measured.max()) if not measured.empty else None,
                "interpretation_guardrail": spec["interpretation_guardrail"],
            }
        )
    return pd.DataFrame(records)


def build_runner_lateness_rows(runner_facts: pd.DataFrame) -> pd.DataFrame:
    if runner_facts.empty:
        return pd.DataFrame()
    records = []
    for spec in RUNNER_LATENESS_SPECS:
        role = str(spec["role"])
        due_column = str(spec["due_column"])
        completed_column = str(spec["completed_column"])
        if due_column not in runner_facts.columns or completed_column not in runner_facts.columns:
            continue
        role_rows = runner_facts[runner_facts["actor_role"] == role]
        if role_rows.empty:
            continue
        for _, row in role_rows.iterrows():
            due_ts = parse_timestamp(row.get(due_column))
            completed_ts = parse_timestamp(row.get(completed_column))
            lateness_minutes = None
            status = "measured"
            if pd.isna(due_ts) and pd.isna(completed_ts):
                status = "missing_due_and_completion"
            elif pd.isna(due_ts):
                status = "missing_due"
            elif pd.isna(completed_ts):
                status = "missing_completion"
            else:
                lateness_minutes = (completed_ts - due_ts).total_seconds() / 60.0

            late_minutes = max(lateness_minutes or 0.0, 0.0) if status == "measured" else None
            records.append(
                {
                    "actor_role": role,
                    "task_label": spec["task_label"],
                    "delivery_key": row.get("delivery_key"),
                    "delivery_id": row.get("delivery_id"),
                    "order_id": row.get("order_id"),
                    "local_order_date": row.get("local_order_date"),
                    "partner_site_name": row.get("partner_site_name"),
                    "workflow_process_path": row.get("workflow_process_path"),
                    "loading_type_label": row.get("loading_type_label"),
                    "source_fields": row.get("source_fields"),
                    "due_timestamp": due_ts,
                    "completed_timestamp": completed_ts,
                    "completion_delta_minutes": lateness_minutes,
                    "late_minutes": late_minutes,
                    "completed_late": bool(lateness_minutes > 0) if status == "measured" else False,
                    "lateness_status": status,
                    "interpretation_guardrail": spec["guardrail"],
                }
            )
    return pd.DataFrame(records)


def build_runner_lateness_summary(runner_facts: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    lateness_rows = build_runner_lateness_rows(runner_facts)
    if lateness_rows.empty:
        return pd.DataFrame(), lateness_rows
    records = []
    for (role, task_label), group in lateness_rows.groupby(["actor_role", "task_label"], dropna=False):
        measured = group[group["lateness_status"] == "measured"].copy()
        deltas = pd.to_numeric(measured.get("completion_delta_minutes", pd.Series(dtype=float)), errors="coerce")
        late_minutes = pd.to_numeric(measured.get("late_minutes", pd.Series(dtype=float)), errors="coerce")
        measured_count = int(deltas.notna().sum())
        associated_count = int(group["delivery_key"].nunique())
        late_count = int(pd.to_numeric(measured.get("completion_delta_minutes", pd.Series(dtype=float)), errors="coerce").gt(0).sum())
        guardrail = first_meaningful_value(group["interpretation_guardrail"], default="")
        records.append(
            {
                "actor_role": role,
                "task_label": task_label,
                "associated_deliveries": associated_count,
                "measured_deliveries": measured_count,
                "measured_rate_pct": 100.0 * measured_count / associated_count if associated_count else None,
                "late_deliveries": late_count,
                "late_rate_pct": 100.0 * late_count / measured_count if measured_count else None,
                "average_completion_delta_minutes": float(deltas.mean()) if measured_count else None,
                "average_late_minutes_per_measured_delivery": float(late_minutes.mean()) if measured_count else None,
                "p50_completion_delta_minutes": quantile_value(deltas, 0.5),
                "p90_completion_delta_minutes": quantile_value(deltas, 0.9),
                "max_completion_delta_minutes": float(deltas.max()) if measured_count else None,
                "missing_due_rows": int(group["lateness_status"].eq("missing_due").sum()),
                "missing_completion_rows": int(group["lateness_status"].eq("missing_completion").sum()),
                "interpretation_guardrail": guardrail,
            }
        )
    return pd.DataFrame(records), lateness_rows


def render_runner_lateness_section(runner_facts: pd.DataFrame) -> pd.DataFrame:
    st.subheader("Role completion relative to task due time")
    st.caption(
        "Positive minutes mean the task was completed after its due timestamp. This is an operational lateness signal, "
        "not proof of runner-caused lateness."
    )
    lateness_summary, lateness_rows = build_runner_lateness_summary(runner_facts)
    if lateness_summary.empty:
        metric_columns = st.columns(len(RUNNER_LATENESS_SPECS))
        for idx, spec in enumerate(RUNNER_LATENESS_SPECS):
            with metric_columns[idx]:
                st.metric(f"{spec['task_label']} avg late", "Unavailable")
        st.info("No task due/completion pairs are available for this selection.")
        return lateness_rows
    shown_summary = lateness_summary[
        pd.to_numeric(lateness_summary["measured_deliveries"], errors="coerce").gt(0)
    ].copy()

    metric_columns = st.columns(len(RUNNER_LATENESS_SPECS))
    for idx, spec in enumerate(RUNNER_LATENESS_SPECS):
        row_match = lateness_summary[
            (lateness_summary["actor_role"].astype(str) == str(spec["role"]))
            & (lateness_summary["task_label"].astype(str) == str(spec["task_label"]))
        ]
        with metric_columns[idx]:
            if row_match.empty:
                st.metric(f"{spec['task_label']} avg late", "Unavailable")
                st.caption("No associated role rows in this selection.")
                continue
            row = row_match.iloc[0]
            measured = int(row.get("measured_deliveries") or 0)
            associated = int(row.get("associated_deliveries") or 0)
            late_rate = to_float(row.get("late_rate_pct"))
            p90_delta = to_float(row.get("p90_completion_delta_minutes"))
            if measured <= 0:
                st.metric(f"{row.get('task_label')} avg late", "Unavailable")
                if str(row.get("actor_role")) == "Pickup":
                    st.caption("Pickup due timestamps are not available yet.")
                else:
                    st.caption(f"Measured 0 of {associated:,} associated deliveries.")
                continue
            help_text = (
                f"{row.get('task_label')} / {row.get('actor_role')}. "
                f"Measured {measured:,} of {associated:,} associated deliveries."
            )
            if late_rate is not None:
                help_text += f" Late rate: {late_rate:.1f}%."
            if p90_delta is not None:
                help_text += f" P90 signed completion delta: {format_minutes_label(p90_delta)}."
            metric_card(
                f"{row.get('task_label')} avg late",
                to_float(row.get("average_late_minutes_per_measured_delivery")),
                suffix=" min",
                decimals=2,
                help_text=help_text,
            )

    if shown_summary.empty:
        st.info("No role has both task due and completion timestamps for this selection.")
        return lateness_rows
    return lateness_rows


def render_runner_task_time_metrics(runner_facts: pd.DataFrame) -> None:
    st.subheader("Average task time")
    st.caption("Task time uses full task windows: claimed to completed.")
    specs = [
        ("Pickup", "Average pickup time", "task_pickup_claimed_to_completed_minutes", "pickup"),
        ("Load", "Average load time", "task_load_claimed_to_completed_minutes", "load"),
    ]
    metric_columns = st.columns(len(specs))
    for idx, (role, label, column, noun) in enumerate(specs):
        with metric_columns[idx]:
            if runner_facts.empty or column not in runner_facts.columns:
                st.metric(label, "Unavailable")
                continue
            role_rows = runner_facts[runner_facts["actor_role"] == role].copy()
            minutes = pd.to_numeric(
                role_rows.get(column, pd.Series(dtype=float)),
                errors="coerce",
            ).dropna()
            if minutes.empty:
                st.metric(label, "Unavailable")
                st.caption(f"No measured {noun} task durations are available for this selection.")
                continue
            metric_card(
                label,
                float(minutes.mean()),
                suffix=" min",
                decimals=2,
                help_text=(
                    f"Average of {column} for selected {role} role rows. "
                    f"Measured {len(minutes):,} of {role_rows['delivery_key'].nunique():,} associated {noun} deliveries."
                ),
            )


def filter_runner_trend_period(runner_facts: pd.DataFrame, period_label: str) -> pd.DataFrame:
    if runner_facts.empty or "local_order_date" not in runner_facts.columns:
        return pd.DataFrame()
    working = runner_facts.copy()
    working["trend_date"] = pd.to_datetime(working["local_order_date"], errors="coerce")
    working = working[working["trend_date"].notna()].copy()
    if working.empty:
        return working

    period_days = RUNNER_TREND_PERIODS.get(period_label)
    if period_days is None:
        return working

    max_date = working["trend_date"].max().normalize()
    start_date = max_date - pd.Timedelta(days=period_days - 1)
    return working[working["trend_date"] >= start_date].copy()


def build_runner_time_trend(runner_facts: pd.DataFrame) -> pd.DataFrame:
    if runner_facts.empty or "local_order_date" not in runner_facts.columns:
        return pd.DataFrame()

    records = []
    base = runner_facts.copy()
    base["trend_date"] = pd.to_datetime(base["local_order_date"], errors="coerce").dt.normalize()
    base = base[base["trend_date"].notna()].copy()
    if base.empty:
        return pd.DataFrame()

    if "order_to_delivered_minutes" in base.columns:
        delivery_rows = base[["delivery_key", "trend_date", "order_to_delivered_minutes"]].copy()
        delivery_rows["minutes"] = pd.to_numeric(delivery_rows["order_to_delivered_minutes"], errors="coerce")
        delivery_rows = delivery_rows[delivery_rows["minutes"].notna()].drop_duplicates("delivery_key")
        for _, row in delivery_rows.iterrows():
            records.append(
                {
                    "trend_date": row["trend_date"],
                    "delivery_key": row["delivery_key"],
                    "metric_label": "Delivery time",
                    "minutes": float(row["minutes"]),
                }
            )

    if "task_load_claimed_to_completed_minutes" in base.columns:
        if "actor_role" not in base.columns:
            load_rows = base.iloc[0:0].copy()
        else:
            load_rows = base[base["actor_role"].astype(str) == "Load"].copy()
        load_rows = load_rows[["delivery_key", "trend_date", "task_load_claimed_to_completed_minutes"]].copy()
        load_rows["minutes"] = pd.to_numeric(
            load_rows["task_load_claimed_to_completed_minutes"],
            errors="coerce",
        )
        load_rows = load_rows[load_rows["minutes"].notna()].drop_duplicates("delivery_key")
        for _, row in load_rows.iterrows():
            records.append(
                {
                    "trend_date": row["trend_date"],
                    "delivery_key": row["delivery_key"],
                    "metric_label": "Load time",
                    "minutes": float(row["minutes"]),
                }
            )

    if not records:
        return pd.DataFrame()

    trend_source = pd.DataFrame(records)
    grouped = (
        trend_source.groupby(["trend_date", "metric_label"], dropna=False)
        .agg(
            average_minutes=("minutes", "mean"),
            p50_minutes=("minutes", lambda values: quantile_value(values, 0.5)),
            p90_minutes=("minutes", lambda values: quantile_value(values, 0.9)),
            measured_deliveries=("delivery_key", "nunique"),
        )
        .reset_index()
    )
    grouped["metric_sort"] = grouped["metric_label"].map({"Load time": 0, "Delivery time": 1}).fillna(99)
    return grouped.sort_values(["metric_sort", "trend_date"])


def render_runner_time_trend_chart(runner_facts: pd.DataFrame) -> None:
    st.subheader("Load and delivery time trend")
    st.caption(
        "Daily averages by local order date. Load time uses selected Load role rows; delivery time is order created to delivered."
    )
    if runner_facts.empty:
        st.info("No deliveries match the selected runner/operator filters.")
        return
    if "local_order_date" not in runner_facts.columns:
        st.info("Local order dates are not available for a time trend.")
        return

    period_label = st.radio(
        "Trend period",
        options=list(RUNNER_TREND_PERIODS.keys()),
        index=1,
        horizontal=True,
        key="runner_review_time_trend_period",
    )
    period_rows = filter_runner_trend_period(runner_facts, period_label)
    trend = build_runner_time_trend(period_rows)
    if trend.empty:
        st.info("No measured load or delivery durations are available for this period.")
        return

    if go is None:
        display_friendly_frame(
            trend,
            ["trend_date", "metric_label", "average_minutes", "p50_minutes", "p90_minutes", "measured_deliveries"],
            height=compact_table_height(len(trend), max_height=360),
            row_noun="trend rows",
            raw_expander=False,
        )
        return

    color_by_metric = {
        "Load time": "#059669",
        "Delivery time": "#2563eb",
    }
    fig = go.Figure()
    for metric_label in ["Load time", "Delivery time"]:
        rows = trend[trend["metric_label"] == metric_label].copy()
        if rows.empty:
            continue
        rows["average_minutes_label"] = rows["average_minutes"].map(format_minutes_label)
        rows["p50_minutes_label"] = rows["p50_minutes"].map(format_minutes_label)
        rows["p90_minutes_label"] = rows["p90_minutes"].map(format_minutes_label)
        customdata = rows[
            [
                "average_minutes_label",
                "p50_minutes_label",
                "p90_minutes_label",
                "measured_deliveries",
            ]
        ].to_numpy()
        fig.add_trace(
            go.Scatter(
                x=rows["trend_date"],
                y=rows["average_minutes"],
                mode="lines+markers",
                name=metric_label,
                line={"color": color_by_metric.get(metric_label, "#4b5563"), "width": 2.4},
                marker={"size": 7, "line": {"color": "white", "width": 0.8}},
                customdata=customdata,
                hovertemplate=(
                    f"<b>{metric_label}</b><br>"
                    "Date: %{x|%b %d, %Y}<br>"
                    "Average: %{customdata[0]}<br>"
                    "P50: %{customdata[1]}<br>"
                    "P90: %{customdata[2]}<br>"
                    "Measured deliveries: %{customdata[3]:,.0f}"
                    "<extra>Runner trend</extra>"
                ),
            )
        )

    fig.update_layout(
        height=420,
        margin={"l": 20, "r": 30, "t": 20, "b": 60},
        legend={"orientation": "h", "yanchor": "bottom", "y": 1.02, "xanchor": "left", "x": 0},
        xaxis={"title": "Local order date"},
        yaxis={"title": "Average minutes", "rangemode": "tozero"},
        hovermode="x unified",
    )
    render_plotly_chart(fig)

    missing_metrics = {"Load time", "Delivery time"} - set(trend["metric_label"].astype(str))
    if missing_metrics:
        st.caption(f"No measured {' and '.join(sorted(missing_metrics)).lower()} rows are available in this period.")


def build_runner_context_mix(runner_facts: pd.DataFrame) -> pd.DataFrame:
    if runner_facts.empty:
        return pd.DataFrame()
    group_columns = [
        "actor_role",
        "partner_site_name",
        "workflow_process_path",
        "loading_type_label",
        "order_placement_type_candidate",
    ]
    columns = [column for column in group_columns if column in runner_facts.columns]
    if not columns:
        return pd.DataFrame()
    grouped = (
        runner_facts.groupby(columns, dropna=False)
        .agg(
            associated_deliveries=("delivery_key", "nunique"),
            source_fields=("source_fields", lambda values: join_unique_values(values, limit=6)),
            total_relevant_critical_path_minutes=("relevant_critical_path_minutes", "sum"),
            p50_relevant_critical_path_minutes=("relevant_critical_path_minutes", lambda values: quantile_value(values, 0.5)),
            p90_relevant_critical_path_minutes=("relevant_critical_path_minutes", lambda values: quantile_value(values, 0.9)),
        )
        .reset_index()
    )
    grouped["relevant_minutes_per_associated_delivery"] = (
        grouped["total_relevant_critical_path_minutes"]
        / grouped["associated_deliveries"].replace({0: pd.NA})
    )
    return grouped.sort_values(
        ["total_relevant_critical_path_minutes", "associated_deliveries"],
        ascending=False,
    )


def build_runner_relevant_gap_rows(runner_facts: pd.DataFrame, gaps: pd.DataFrame) -> pd.DataFrame:
    if runner_facts.empty or gaps.empty:
        return pd.DataFrame()
    delivery_roles = runner_facts[["delivery_key", "actor_role"]].drop_duplicates()
    relevant = delivery_roles.merge(gaps, on="delivery_key", how="inner")
    if relevant.empty:
        return pd.DataFrame()
    role_stage_mask = relevant.apply(
        lambda row: row.get("assigned_interval_label") in ROLE_STAGE_LABELS.get(row.get("actor_role"), set()),
        axis=1,
    )
    relevant = relevant[role_stage_mask].copy()
    if relevant.empty:
        return pd.DataFrame()
    relevant["gap_minutes"] = pd.to_numeric(relevant["gap_minutes"], errors="coerce").fillna(0)
    return relevant


def build_runner_delivery_examples(runner_facts: pd.DataFrame, gaps: pd.DataFrame) -> pd.DataFrame:
    if runner_facts.empty:
        return pd.DataFrame()
    examples = runner_facts.copy()
    lateness_rows = build_runner_lateness_rows(runner_facts)
    if not lateness_rows.empty:
        lateness_merge = lateness_rows[
            [
                "delivery_key",
                "actor_role",
                "task_label",
                "completion_delta_minutes",
                "late_minutes",
                "lateness_status",
            ]
        ].copy()
        examples = examples.merge(lateness_merge, on=["delivery_key", "actor_role"], how="left")
    relevant = build_runner_relevant_gap_rows(runner_facts, gaps)
    if not relevant.empty:
        top_stage = (
            relevant.sort_values("gap_minutes", ascending=False)
            .drop_duplicates(["delivery_key", "actor_role"])[
                ["delivery_key", "actor_role", "assigned_interval_label", "gap_minutes"]
            ]
            .rename(
                columns={
                    "assigned_interval_label": "largest_associated_stage",
                    "gap_minutes": "largest_associated_stage_minutes",
                }
            )
        )
        examples = examples.merge(top_stage, on=["delivery_key", "actor_role"], how="left")
    sort_columns = [
        column
        for column in ["completion_delta_minutes", "relevant_critical_path_minutes", "order_to_delivered_minutes"]
        if column in examples.columns
    ]
    if not sort_columns:
        return examples
    return examples.sort_values(sort_columns, ascending=False)


def render_runner_review(
    case_file: pd.DataFrame,
    operator_lookup: pd.DataFrame,
    debug_mode: bool = False,
) -> None:
    st.info(
        "Guardrail: this page shows association with a recorded role, not proof of cause or a personal performance score."
    )

    if case_file.empty:
        st.warning("Delivery case-file export is missing or empty.")
        return

    with st.spinner("Building runner/operator delivery facts..."):
        all_gaps = build_all_critical_path_gap_rows(case_file)
        runner_facts = build_runner_delivery_facts(case_file, all_gaps, operator_lookup)
    if runner_facts.empty:
        st.info("No pickup/load runner or operator identifiers are available in the current case file.")
        return

    catalog = build_runner_catalog(runner_facts)
    if catalog.empty:
        st.info("No runner/operator catalog is available.")
        return

    selected_label = st.selectbox(
        "Runner / operator",
        options=catalog["selector_label"].tolist(),
        key="runner_review_actor",
    )
    selected_actor_id = str(catalog.loc[catalog["selector_label"] == selected_label, "actor_id"].iloc[0])
    selected_facts = filter_runner_review_facts(runner_facts, selected_actor_id)
    if selected_facts.empty:
        st.info("No deliveries match the selected runner/operator filters.")
        return

    actor_name = first_meaningful_value(selected_facts["actor_name"])
    delivery_count = int(selected_facts["delivery_key"].nunique())
    role_count = int(selected_facts["actor_role"].nunique(dropna=True))
    site_count = int(selected_facts.get("partner_site_name", pd.Series(dtype=object)).nunique(dropna=True))
    workflow_count = int(selected_facts.get("workflow_process_path", pd.Series(dtype=object)).nunique(dropna=True))
    loading_count = int(selected_facts.get("loading_type_label", pd.Series(dtype=object)).nunique(dropna=True))
    timestamp_coverage = build_runner_timestamp_coverage(selected_facts)
    min_coverage = (
        quantile_value(timestamp_coverage.get("present_rate_pct", pd.Series(dtype=float)), 0.0)
        if not timestamp_coverage.empty
        else None
    )

    st.caption(f"Selected: {actor_name} ({selected_actor_id})")
    metric_cols = st.columns(6)
    with metric_cols[0]:
        metric_card("Associated deliveries", delivery_count)
    with metric_cols[1]:
        metric_card("Recorded roles", role_count)
    with metric_cols[2]:
        metric_card("Sites", site_count)
    with metric_cols[3]:
        metric_card("Workflow processes", workflow_count)
    with metric_cols[4]:
        metric_card("Loading methods", loading_count)
    with metric_cols[5]:
        metric_card("Min timestamp coverage", min_coverage, suffix="%", decimals=1)

    if delivery_count < 10:
        st.warning(
            "Small sample: this selection has fewer than 10 associated deliveries. Treat the metrics as examples to inspect, "
            "not as a stable pattern."
        )
    if min_coverage is not None and min_coverage < 80:
        st.warning(
            "Low timestamp coverage: at least one relevant timestamp is present on fewer than 80% of associated deliveries. "
            "Missing timestamps are not treated as zero time."
        )

    render_runner_lateness_section(selected_facts)
    render_runner_task_time_metrics(selected_facts)
    render_runner_time_trend_chart(selected_facts)

    st.subheader("Role timing summary")
    st.caption(
        "P50 and P90 summarize observed role-related intervals. Use these as inspection signals, not scorecard rows."
    )
    timing_summary = build_runner_timing_summary(selected_facts)
    if timing_summary.empty:
        st.info("No role-specific timing fields are available for this selection.")
    else:
        display_friendly_frame(
            timing_summary,
            [
                "actor_role",
                "metric_label",
                "p50_minutes",
                "p90_minutes",
                "associated_deliveries",
                "measured_deliveries",
                "measured_rate_pct",
            ],
            height=compact_table_height(len(timing_summary), max_height=340),
            row_noun="timing rows",
            raw_expander=False,
        )
    if debug_mode:
        st.subheader("Deliveries to inspect")
        st.caption(
            "These examples prioritize late task completions, then associated critical-path minutes. Open the delivery in "
            "the single-delivery page before making any operational judgment."
        )
        examples = build_runner_delivery_examples(selected_facts, all_gaps)
        shown_examples = examples.head(25)
        display_friendly_frame(
            shown_examples,
            [
                "local_order_date",
                "actor_role",
                "source_fields",
                "partner_site_name",
                "workflow_process_path",
                "loading_type_label",
                "delivery_id",
                "order_id",
                "task_label",
                "completion_delta_minutes",
                "lateness_status",
                "relevant_critical_path_minutes",
                "largest_associated_stage",
                "largest_associated_stage_minutes",
                "order_to_delivered_minutes",
            ],
            height=compact_table_height(len(shown_examples), max_height=420),
            row_noun="deliveries",
            raw_expander=False,
        )


PROFILE_GROUP_COLUMNS = [
    "partner_name",
    "partner_site_name",
    "workflow_process_path",
    "loading_type_label",
    "order_placement_type_candidate",
]


def expected_event_columns_for_profile(row: pd.Series) -> list[str]:
    workflow = "" if pd.isna(row.get("workflow_process_path")) else str(row.get("workflow_process_path"))
    order_path = "" if pd.isna(row.get("order_placement_type_candidate")) else str(row.get("order_placement_type_candidate"))

    columns = [
        "time_order_created_local",
        "time_prep_completed_local",
        "time_ready_to_load_candidate_local",
        "time_load_started_local",
        "time_began_preflight_local",
        "time_launched_local",
        "time_load_completed_local",
        "time_delivered_local",
    ]
    if "Partner Loading" not in workflow:
        columns.extend(
            [
                "time_partner_pickup_started_local",
                "time_partner_pickup_arrived_local",
                "time_partner_pickup_completed_local",
            ]
        )
    if order_path == "Human API / Manual":
        columns.extend(
            [
                "time_order_placing_started_local",
                "time_order_placing_completed_local",
            ]
        )
    return columns


def profile_label_from_row(row: pd.Series) -> str:
    parts = []
    for column in PROFILE_GROUP_COLUMNS:
        value = row.get(column)
        parts.append("Unknown" if pd.isna(value) else str(value))
    return " | ".join(parts)


def profile_display_label_from_row(
    row: pd.Series,
    include_site: bool = False,
    include_order_path: bool = False,
) -> str:
    parts = []
    if include_site:
        parts.append(format_identifier_value(row.get("partner_site_name")))
    parts.extend(
        [
            format_identifier_value(row.get("loading_type_label")),
            format_identifier_value(row.get("workflow_process_path")),
        ]
    )
    if include_order_path:
        parts.append(format_identifier_value(row.get("order_placement_type_candidate")))
    return " · ".join(part for part in parts if part != "Unavailable")


def build_profile_case_summary(filtered_case_file: pd.DataFrame) -> pd.DataFrame:
    key_column = delivery_key_column(filtered_case_file)
    if filtered_case_file.empty or key_column is None:
        return pd.DataFrame()

    case_rows = filtered_case_file.copy()
    case_rows["delivery_key"] = case_rows[key_column].astype(str)
    for column in PROFILE_GROUP_COLUMNS:
        if column not in case_rows.columns:
            case_rows[column] = "Unknown"
    case_rows["profile_label"] = case_rows.apply(profile_label_from_row, axis=1)

    records = []
    for profile_label, group in case_rows.groupby("profile_label", dropna=False):
        first = group.iloc[0]
        expected_columns = [
            column for column in expected_event_columns_for_profile(first) if column in group.columns
        ]
        coverage_values = []
        for column in expected_columns:
            coverage_values.append(float(group[column].notna().mean() * 100.0))
        records.append(
            {
                "profile_label": profile_label,
                "partner_name": first.get("partner_name"),
                "partner_site_name": first.get("partner_site_name"),
                "workflow_process_path": first.get("workflow_process_path"),
                "loading_type_label": first.get("loading_type_label"),
                "order_placement_type_candidate": first.get("order_placement_type_candidate"),
                "delivered_rows": int(group["delivery_key"].nunique()),
                "expected_event_count": len(expected_columns),
                "min_expected_event_coverage_pct": min(coverage_values) if coverage_values else None,
                "p50_order_to_delivered_minutes": quantile_value(
                    group.get("order_to_delivered_minutes", pd.Series(dtype=float)),
                    0.5,
                ),
                "p90_order_to_delivered_minutes": quantile_value(
                    group.get("order_to_delivered_minutes", pd.Series(dtype=float)),
                    0.9,
                ),
            }
        )
    return pd.DataFrame(records)


def build_safe_critical_path_profile_rows(
    gaps: pd.DataFrame,
    filtered_case_file: pd.DataFrame,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    if gaps.empty or filtered_case_file.empty:
        return pd.DataFrame(), pd.DataFrame()
    key_column = delivery_key_column(filtered_case_file)
    if key_column is None:
        return pd.DataFrame(), pd.DataFrame()

    profile_summary = build_profile_case_summary(filtered_case_file)
    if profile_summary.empty:
        return pd.DataFrame(), pd.DataFrame()

    case_profiles = filtered_case_file.copy()
    case_profiles["delivery_key"] = case_profiles[key_column].astype(str)
    for column in PROFILE_GROUP_COLUMNS:
        if column not in case_profiles.columns:
            case_profiles[column] = "Unknown"
    case_profiles["profile_label"] = case_profiles.apply(profile_label_from_row, axis=1)
    case_profiles = case_profiles[["delivery_key", "profile_label"]].drop_duplicates()

    delivery_stage = build_delivery_stage_minutes(gaps)
    if delivery_stage.empty:
        return pd.DataFrame(), profile_summary
    delivery_stage = delivery_stage.merge(case_profiles, on="delivery_key", how="inner")
    if delivery_stage.empty:
        return pd.DataFrame(), profile_summary

    stage_rows = (
        delivery_stage.groupby(
            ["profile_label", "assigned_interval", "assigned_interval_label"],
            dropna=False,
        )
        .agg(
            total_stage_minutes=("stage_minutes", "sum"),
            deliveries_with_stage=("delivery_key", "nunique"),
            gap_count=("gap_count", "sum"),
            p50_stage_minutes=("stage_minutes", lambda values: quantile_value(values, 0.5)),
            p90_stage_minutes=("stage_minutes", lambda values: quantile_value(values, 0.9)),
            max_stage_minutes=("stage_minutes", "max"),
            stage_sort_value=("stage_sort_value", "min"),
        )
        .reset_index()
    )
    stage_rows = stage_rows.merge(profile_summary, on="profile_label", how="left")
    stage_rows["stage_coverage_pct"] = (
        100.0
        * stage_rows["deliveries_with_stage"]
        / stage_rows["delivered_rows"].replace({0: pd.NA})
    )
    stage_rows["avg_minutes_per_delivery"] = (
        stage_rows["total_stage_minutes"] / stage_rows["delivered_rows"].replace({0: pd.NA})
    )
    profile_totals = (
        stage_rows.groupby("profile_label", as_index=False)["avg_minutes_per_delivery"]
        .sum()
        .rename(columns={"avg_minutes_per_delivery": "profile_avg_critical_path_minutes"})
    )
    profile_summary = profile_summary.merge(profile_totals, on="profile_label", how="left")
    return stage_rows, profile_summary


def render_safe_critical_path_profiles(
    gaps: pd.DataFrame,
    filtered_case_file: pd.DataFrame,
    debug_mode: bool = False,
) -> None:
    st.subheader("Typical critical-path profiles")
    st.caption(
        "Profiles are split by restaurant, location, workflow, loading method, and order path. "
        "Bars use average non-overlapping minutes per completed delivery, so the stacked profile remains additive; "
        "hover details include P50 and P90 measured stage durations."
    )
    if gaps.empty or filtered_case_file.empty:
        st.info("No critical-path gap rows are available for profile construction.")
        return

    stage_rows, profile_summary = build_safe_critical_path_profile_rows(gaps, filtered_case_file)
    if stage_rows.empty or profile_summary.empty:
        st.info("No profile rows are available for this selection.")
        return

    shown_profiles = profile_summary.sort_values(
        ["profile_avg_critical_path_minutes", "delivered_rows"],
        ascending=False,
    ).copy()
    include_site_in_label = shown_profiles["partner_site_name"].nunique(dropna=True) > 1
    include_order_path_in_label = shown_profiles["order_placement_type_candidate"].nunique(dropna=True) > 1
    shown_profiles["profile_display_label"] = shown_profiles.apply(
        lambda row: profile_display_label_from_row(
            row,
            include_site=include_site_in_label,
            include_order_path=include_order_path_in_label,
        ),
        axis=1,
    )
    shown_profile_labels = shown_profiles["profile_label"].tolist()
    display_label_by_profile = dict(
        zip(shown_profiles["profile_label"], shown_profiles["profile_display_label"], strict=False)
    )
    chart_rows = stage_rows[stage_rows["profile_label"].isin(shown_profile_labels)].copy()

    profile_count_cols = st.columns(3)
    with profile_count_cols[0]:
        metric_card("Profile groups", len(shown_profiles))
    with profile_count_cols[1]:
        metric_card(
            "Lowest profile timestamp coverage",
            quantile_value(shown_profiles["min_expected_event_coverage_pct"], 0.0),
            suffix="%",
            decimals=1,
        )
    with profile_count_cols[2]:
        metric_card(
            "Lowest stage coverage",
            quantile_value(chart_rows["stage_coverage_pct"], 0.0),
            suffix="%",
            decimals=1,
        )

    if chart_rows.empty:
        st.info("No stage rows are available for this selection.")
        return

    stage_order = (
        chart_rows.groupby(["assigned_interval_label"], as_index=False)
        .agg(
            stage_sort_value=("stage_sort_value", "min"),
            total_stage_minutes=("total_stage_minutes", "sum"),
        )
        .sort_values(["stage_sort_value", "total_stage_minutes"], ascending=[True, False])
    )["assigned_interval_label"].tolist()

    if go is None:
        display_frame(
            chart_rows[
                [
                    "profile_label",
                    "assigned_interval_label",
                    "avg_minutes_per_delivery",
                    "p50_stage_minutes",
                    "p90_stage_minutes",
                    "stage_coverage_pct",
                    "delivered_rows",
                ]
            ],
            height=420,
        )
        return

    y_values = list(reversed(shown_profile_labels))
    fig = go.Figure()
    color_palette = [
        "#2563eb",
        "#059669",
        "#d97706",
        "#7c3aed",
        "#dc2626",
        "#0891b2",
        "#4b5563",
        "#be123c",
        "#65a30d",
        "#9333ea",
        "#0f766e",
        "#b45309",
    ]
    for idx, stage_label in enumerate(stage_order):
        rows = chart_rows[chart_rows["assigned_interval_label"] == stage_label].set_index("profile_label")
        x_values = [to_float(rows["avg_minutes_per_delivery"].get(profile)) or 0 for profile in y_values]
        customdata = []
        for profile in y_values:
            if profile in rows.index:
                row = rows.loc[profile]
                customdata.append(
                    [
                        format_minutes_label(row.get("avg_minutes_per_delivery")),
                        format_minutes_label(row.get("p50_stage_minutes")),
                        format_minutes_label(row.get("p90_stage_minutes")),
                        row.get("stage_coverage_pct"),
                        row.get("deliveries_with_stage"),
                        row.get("delivered_rows"),
                        format_minutes_label(row.get("total_stage_minutes")),
                        display_label_by_profile.get(profile, profile),
                        profile,
                    ]
                )
            else:
                customdata.append(["n/a", "n/a", "n/a", 0, 0, 0, "n/a", display_label_by_profile.get(profile, profile), profile])
        fig.add_trace(
            go.Bar(
                x=x_values,
                y=y_values,
                orientation="h",
                name=str(stage_label),
                marker={"color": color_palette[idx % len(color_palette)]},
                customdata=customdata,
                hovertemplate=(
                    "<b>%{customdata[7]}</b><br>"
                    "Profile: %{customdata[8]}<br>"
                    f"Stage: {stage_label}<br>"
                    "Avg minutes per delivery: %{customdata[0]}<br>"
                    "P50 measured stage minutes: %{customdata[1]}<br>"
                    "P90 measured stage minutes: %{customdata[2]}<br>"
                    "Stage coverage: %{customdata[3]:.1f}% "
                    "(%{customdata[4]:,.0f} of %{customdata[5]:,.0f} deliveries)<br>"
                    "Total stage minutes: %{customdata[6]}"
                    "<extra>Typical profile</extra>"
                ),
            )
        )

    fig.update_layout(
        height=max(440, 70 * len(y_values) + 150),
        barmode="stack",
        margin={"l": 20, "r": 30, "t": 20, "b": 70},
        legend={
            "orientation": "h",
            "yanchor": "bottom",
            "y": 1.02,
            "xanchor": "left",
            "x": 0,
            "traceorder": "normal",
        },
        xaxis={"title": "Average non-overlapping critical-path minutes per completed delivery"},
        yaxis={
            "title": "Profile",
            "tickmode": "array",
            "tickvals": y_values,
            "ticktext": [display_label_by_profile.get(profile, profile) for profile in y_values],
        },
    )
    render_plotly_chart(fig)

    if not debug_mode:
        return

    with st.expander("Profile source table"):
        display_friendly_frame(
            chart_rows.sort_values(["profile_label", "stage_sort_value"]),
            [
                "profile_label",
                "assigned_interval_label",
                "delivered_rows",
                "deliveries_with_stage",
                "stage_coverage_pct",
                "avg_minutes_per_delivery",
                "p50_stage_minutes",
                "p90_stage_minutes",
                "max_stage_minutes",
                "min_expected_event_coverage_pct",
            ],
            height=420,
            row_noun="profile stages",
        )


def build_actor_context_table(
    filtered_case_file: pd.DataFrame,
    gaps: pd.DataFrame,
    operator_lookup: pd.DataFrame,
) -> pd.DataFrame:
    if filtered_case_file.empty:
        return pd.DataFrame()
    key_column = delivery_key_column(filtered_case_file)
    if key_column is None:
        return pd.DataFrame()

    relevant_minutes: dict[tuple[str, str], float] = {}
    if not gaps.empty:
        gap_working = gaps.copy()
        gap_working["gap_minutes"] = pd.to_numeric(gap_working["gap_minutes"], errors="coerce").fillna(0)
        for role, stage_labels in [("Pickup", PICKUP_STAGE_LABELS), ("Load", LOAD_STAGE_LABELS)]:
            role_minutes = (
                gap_working[gap_working["assigned_interval_label"].isin(stage_labels)]
                .groupby("delivery_key")["gap_minutes"]
                .sum()
            )
            for delivery_key, minutes in role_minutes.items():
                relevant_minutes[(str(delivery_key), role)] = float(minutes)

    records = []
    for _, row in filtered_case_file.iterrows():
        delivery_key = str(row.get(key_column))
        for actor_source, column, actor_role, _ in ACTOR_CONTEXT_SPECS:
            if column not in filtered_case_file.columns or not valid_identifier(row.get(column)):
                continue
            records.append(
                {
                    "actor_id": format_identifier_value(row.get(column)),
                    "actor_name": operator_name_for_id(row.get(column), operator_lookup),
                    "actor_role": actor_role,
                    "actor_source": actor_source,
                    "delivery_key": delivery_key,
                    "partner_site_name": row.get("partner_site_name"),
                    "workflow_process_path": row.get("workflow_process_path"),
                    "loading_type_label": row.get("loading_type_label"),
                    "relevant_critical_path_minutes": relevant_minutes.get((delivery_key, actor_role), 0.0),
                }
            )

    if not records:
        return pd.DataFrame()
    actor_rows = pd.DataFrame(records)

    def top_mix(values: pd.Series) -> str:
        counts = values.fillna("Unknown").astype(str).value_counts().head(3)
        return ", ".join(f"{name} ({count})" for name, count in counts.items())

    source_fields_by_actor = (
        actor_rows.groupby(["actor_role", "actor_id"], dropna=False)["actor_source"]
        .apply(top_mix)
        .to_dict()
    )
    delivery_actor_rows = actor_rows.drop_duplicates(["actor_role", "actor_id", "delivery_key"]).copy()

    records = []
    for (actor_role, actor_id), group in delivery_actor_rows.groupby(["actor_role", "actor_id"], dropna=False):
        delivered_rows = int(group["delivery_key"].nunique())
        total_minutes = pd.to_numeric(
            group["relevant_critical_path_minutes"],
            errors="coerce",
        ).fillna(0)
        records.append(
            {
                "actor_role": actor_role,
                "actor_id": actor_id,
                "actor_name": first_available_identifier(group.iloc[0], ["actor_name"]),
                "source_fields": source_fields_by_actor.get((actor_role, actor_id), ""),
                "delivered_rows": delivered_rows,
                "restaurant_site_count": int(group["partner_site_name"].nunique(dropna=True)),
                "workflow_mix": top_mix(group.drop_duplicates(["delivery_key", "workflow_process_path"])["workflow_process_path"]),
                "loading_mix": top_mix(group.drop_duplicates(["delivery_key", "loading_type_label"])["loading_type_label"]),
                "total_relevant_critical_path_minutes": float(total_minutes.sum()),
                "p50_relevant_critical_path_minutes": quantile_value(total_minutes, 0.5),
                "p90_relevant_critical_path_minutes": quantile_value(total_minutes, 0.9),
            }
        )

    grouped = pd.DataFrame(records)
    grouped["relevant_minutes_per_delivery"] = (
        grouped["total_relevant_critical_path_minutes"] / grouped["delivered_rows"].replace({0: pd.NA})
    )
    return grouped


def render_actor_context_section(
    filtered_case_file: pd.DataFrame,
    gaps: pd.DataFrame,
    operator_lookup: pd.DataFrame,
) -> None:
    st.subheader("Runner / operator context across deliveries")
    st.caption("Actor rows are review clues only. They mix sites and workflows unless the filters above narrow the population.")
    actor_table = build_actor_context_table(filtered_case_file, gaps, operator_lookup)
    if actor_table.empty:
        st.info("No actor identifiers are available for this selection.")
        return
    min_deliveries = st.number_input(
        "Minimum deliveries per actor row",
        min_value=1,
        max_value=100,
        value=3,
        step=1,
        key="chain_actor_min_deliveries",
    )
    shown = actor_table[actor_table["delivered_rows"] >= min_deliveries].copy()
    if shown.empty:
        st.info("No actor rows meet the selected minimum delivery count.")
        return
    display_columns = [
        "actor_role",
        "actor_name",
        "actor_id",
        "source_fields",
        "delivered_rows",
        "restaurant_site_count",
        "workflow_mix",
        "loading_mix",
        "relevant_minutes_per_delivery",
        "p50_relevant_critical_path_minutes",
        "p90_relevant_critical_path_minutes",
        "total_relevant_critical_path_minutes",
    ]
    display_friendly_frame(
        shown.sort_values(["total_relevant_critical_path_minutes", "delivered_rows"], ascending=False).head(40),
        display_columns,
        height=360,
        row_noun="actor rows",
    )


def render_chain_data_quality_section(gaps: pd.DataFrame, target_rows: pd.DataFrame, delivered_count: int) -> None:
    st.subheader("Coverage and ambiguity checks")
    gap_minutes = pd.to_numeric(gaps.get("gap_minutes", pd.Series(dtype=float)), errors="coerce").fillna(0)
    unexplained_minutes = 0.0
    ambiguous_minutes = 0.0
    low_confidence_minutes = 0.0
    multi_active_gap_rows = 0
    if not gaps.empty:
        assigned = gaps["assigned_interval"].fillna("").astype(str)
        confidence = gaps["assignment_confidence"].fillna("").astype(str)
        unexplained_minutes = float(gap_minutes[assigned.isin(["unexplained_gap", "missing_signal_gap"])].sum())
        ambiguous_minutes = float(gap_minutes[assigned.eq("ambiguous_overlap")].sum())
        low_confidence_minutes = float(gap_minutes[confidence.eq("low")].sum())
        multi_active_gap_rows = int(pd.to_numeric(gaps.get("active_interval_count"), errors="coerce").fillna(0).gt(1).sum())

    target_status = target_rows.get("target_status", pd.Series("", index=target_rows.index)).fillna("").astype(str) if not target_rows.empty else pd.Series(dtype=str)
    timestamp_status = target_rows.get("timestamp_status", pd.Series("", index=target_rows.index)).fillna("").astype(str) if not target_rows.empty else pd.Series(dtype=str)
    target_issue_rows = int(
        (
            target_status.isin(["tbd_target", "missing_target", "missing_or_invalid_actual"])
            | timestamp_status.isin(["missing_event_mapping", "missing_timestamp", "invalid_event_order"])
        ).sum()
    ) if not target_rows.empty else 0

    cols = st.columns(5)
    with cols[0]:
        metric_card("Unexplained minutes / delivery", unexplained_minutes / delivered_count if delivered_count else None, suffix=" min", decimals=2)
    with cols[1]:
        metric_card("Ambiguous minutes / delivery", ambiguous_minutes / delivered_count if delivered_count else None, suffix=" min", decimals=2)
    with cols[2]:
        metric_card("Low-confidence minutes / delivery", low_confidence_minutes / delivered_count if delivered_count else None, suffix=" min", decimals=2)
    with cols[3]:
        metric_card("Gaps with multiple active intervals", multi_active_gap_rows)
    with cols[4]:
        metric_card("Missing / invalid / TBD target rows", target_issue_rows)


def render_top_delivery_examples(
    filtered_case_file: pd.DataFrame,
    gaps: pd.DataFrame,
    debug_mode: bool = False,
) -> None:
    st.subheader("Top deliveries to inspect in the single-delivery page")
    if filtered_case_file.empty or gaps.empty:
        st.info("No examples are available for this selection.")
        return
    key_column = delivery_key_column(filtered_case_file)
    if key_column is None:
        return
    delivery_totals = (
        gaps.assign(gap_minutes=pd.to_numeric(gaps["gap_minutes"], errors="coerce").fillna(0))
        .groupby("delivery_key")
        .agg(
            actual_critical_path_minutes=("gap_minutes", "sum"),
            unexplained_minutes=(
                "gap_minutes",
                lambda values: values[gaps.loc[values.index, "assigned_interval"].astype(str).isin(["unexplained_gap", "missing_signal_gap"])].sum(),
            ),
        )
        .reset_index()
    )
    top_stage = (
        gaps.assign(gap_minutes=pd.to_numeric(gaps["gap_minutes"], errors="coerce").fillna(0))
        .sort_values("gap_minutes", ascending=False)
        .drop_duplicates("delivery_key")[["delivery_key", "assigned_interval_label", "gap_minutes"]]
        .rename(columns={"assigned_interval_label": "largest_critical_path_stage", "gap_minutes": "largest_stage_minutes"})
    )
    case_rows = filtered_case_file.copy()
    case_rows["delivery_key"] = case_rows[key_column].astype(str)
    examples = case_rows.merge(delivery_totals, on="delivery_key", how="left").merge(top_stage, on="delivery_key", how="left")
    display_columns = [
        "local_order_date",
        "partner_name",
        "partner_site_name",
        "workflow_process_path",
        "loading_type_label",
        "delivery_id",
        "order_id",
        "actual_critical_path_minutes",
        "order_to_delivered_minutes",
        "largest_critical_path_stage",
        "largest_stage_minutes",
        "unexplained_minutes",
    ]
    display_friendly_frame(
        examples.sort_values("actual_critical_path_minutes", ascending=False).head(30),
        display_columns,
        height=360,
        row_noun="deliveries",
        raw_expander=debug_mode,
    )


def render_chain_overview(
    case_file: pd.DataFrame,
    workflow_ledger: pd.DataFrame,
    operator_lookup: pd.DataFrame,
    debug_mode: bool = False,
) -> None:
    if case_file.empty:
        st.warning("Delivery case-file export is missing or empty.")
        return

    filtered_case_file = filter_chain_case_file(case_file)
    if filtered_case_file.empty:
        if filtered_case_file.attrs.get("needs_location"):
            st.info("Select at least one restaurant location to load the chain overview.")
        else:
            st.info("No delivery rows match the selected filters.")
        return

    key_column = delivery_key_column(filtered_case_file)
    if key_column is None:
        st.warning("No delivery_id, order_id, or mission_id is available for aggregate matching.")
        return

    with st.spinner("Building delivery-level critical-path gap facts..."):
        all_gaps = build_all_critical_path_gap_rows(case_file)
    gaps = filtered_gap_rows(all_gaps, filtered_case_file)
    target_rows = filtered_workflow_ledger_rows(workflow_ledger, filtered_case_file)
    delivered_count = int(filtered_case_file[key_column].astype(str).nunique())

    workflow_count = filtered_case_file.get("workflow_process_path", pd.Series(dtype=object)).nunique(dropna=True)

    metric_cols = st.columns(5)
    with metric_cols[0]:
        metric_card("Completed deliveries", delivered_count)
    with metric_cols[1]:
        metric_card("Restaurant locations", filtered_case_file.get("partner_site_name", pd.Series(dtype=object)).nunique(dropna=True))
    with metric_cols[2]:
        metric_card("Workflow processes", workflow_count)
    with metric_cols[3]:
        metric_card("P50 order-to-delivered", quantile_value(filtered_case_file.get("order_to_delivered_minutes", pd.Series(dtype=float)), 0.5), suffix=" min", decimals=2)
    with metric_cols[4]:
        metric_card("P90 order-to-delivered", quantile_value(filtered_case_file.get("order_to_delivered_minutes", pd.Series(dtype=float)), 0.9), suffix=" min", decimals=2)

    render_chain_data_quality_section(gaps, target_rows, delivered_count)
    render_safe_critical_path_profiles(gaps, filtered_case_file, debug_mode=debug_mode)

    delivery_stage = build_delivery_stage_minutes(gaps)
    render_stage_distribution_chart(delivery_stage)
    render_target_overrun_section(target_rows, delivered_count, debug_mode=debug_mode)
    if debug_mode:
        render_event_completeness_section(filtered_case_file)
        render_actor_context_section(filtered_case_file, gaps, operator_lookup)
    render_top_delivery_examples(filtered_case_file, gaps, debug_mode=debug_mode)


def render_case_file(
    case_file: pd.DataFrame,
    workflow_ledger: pd.DataFrame,
    operator_lookup: pd.DataFrame,
    debug_mode: bool = False,
) -> None:
    case_file = add_group_label(case_file)
    workflow_ledger = add_group_label(workflow_ledger)
    if case_file.empty:
        st.warning("Delivery case-file export is missing or empty.")
        return

    filtered_case_file = case_file.copy()
    filter_specs = [
        ("partner_site_name", "Restaurant location"),
        ("loading_type_label", "Loading method"),
    ]
    if "workflow_process_path" in filtered_case_file.columns:
        filter_specs.append(("workflow_process_path", "Slide workflow process"))
    filter_specs.append(("order_placement_type_candidate", "How the order reached the restaurant"))

    with st.container(border=True):
        filter_columns = st.columns(len(filter_specs))
        for idx, (column, label) in enumerate(filter_specs):
            if column not in filtered_case_file.columns:
                continue
            options = sorted(value for value in filtered_case_file[column].dropna().unique())
            selected_values = select_all_multiselect(
                label,
                options,
                key=f"case_file_filter_{column}",
                container=filter_columns[idx],
            )
            if selected_values:
                filtered_case_file = filtered_case_file[filtered_case_file[column].isin(selected_values)]
            else:
                filtered_case_file = filtered_case_file.iloc[0:0].copy()

    if filtered_case_file.empty:
        st.info("No delivery rows match the selected filters.")
        return

    groups = sorted(filtered_case_file["group_label"].dropna().unique())
    selected_group = st.selectbox("Restaurant / loading / workflow group", groups, key="case_group")
    group_rows = filtered_case_file[filtered_case_file["group_label"] == selected_group].copy()
    if "total_known_mart_eta_loss_minutes" in group_rows.columns:
        group_rows["total_known_mart_eta_loss_minutes"] = pd.to_numeric(
            group_rows["total_known_mart_eta_loss_minutes"], errors="coerce"
        ).fillna(0)
        group_rows = group_rows.sort_values("total_known_mart_eta_loss_minutes", ascending=False)

    case_columns = [
        "local_order_date",
        "delivery_id",
        "delivery_intent_id",
        "order_id",
        "mission_id",
        "workflow_process_path",
        "delivery_status",
        "delivery_outcome",
        "loss_coverage_quality_label",
    ]
    display_friendly_frame(
        group_rows,
        case_columns,
        height=compact_table_height(len(group_rows), max_height=260),
        row_noun="deliveries",
        raw_expander=False,
    )

    if "delivery_id" not in group_rows.columns and "order_id" not in group_rows.columns:
        st.info("No delivery_id or order_id is available for row-level ledger matching.")
        return

    id_column = "delivery_id" if "delivery_id" in group_rows.columns else "order_id"
    selected_id = st.selectbox("Selected delivery", group_rows[id_column].astype(str).tolist(), key="case_id")
    selected_case = group_rows[group_rows[id_column].astype(str) == selected_id].head(1)

    render_runner_identifier_section(selected_case, operator_lookup, debug_mode=debug_mode)

    st.subheader("Guided timeline")
    timeline_map = [
        ("Order created", "time_order_created_local"),
        ("Food marked ready", "time_prep_completed_local"),
        ("Runner started pickup", "time_partner_pickup_started_local"),
        ("Runner arrived", "time_partner_pickup_arrived_local"),
        ("Pickup completed", "time_partner_pickup_completed_local"),
        ("Ready to load", "time_ready_to_load_candidate_local"),
        ("Loading started", "time_load_started_local"),
        ("Launch", "time_launched_local"),
        ("Delivered", "time_delivered_local"),
    ]
    timeline_rows = []
    for label, column in timeline_map:
        if column not in selected_case.columns:
            continue
        row = {"Event": label, "Timestamp": selected_case.iloc[0].get(column)}
        if debug_mode:
            row["Raw field"] = column
        timeline_rows.append(row)
    display_frame(
        pd.DataFrame(timeline_rows),
        height=compact_table_height(len(timeline_rows), max_height=260),
    )

    render_critical_path_overlap_chart(selected_case, workflow_ledger, debug_mode=debug_mode)


def main() -> None:
    st.set_page_config(page_title="P2 Delivery Timing Dashboard", layout="wide")
    inject_dashboard_style()
    metadata = load_metadata()
    delivery_case_file = load_csv("delivery_case_file")
    workflow_ledger_source = "workflow_ledger"
    if OUTPUT_FILES["workflow_ledger"].exists():
        workflow_ledger = load_csv("workflow_ledger")
    else:
        workflow_ledger = load_csv("workflow_ledger_sample")
        workflow_ledger_source = "workflow_ledger_sample"
    operator_lookup = load_optional_csv("operator_lookup")
    with st.sidebar:
        page = st.radio(
            "Dashboard section",
            ["Single delivery", "Chain overview", "Runner / operator review"],
            index=0,
            key="dashboard_section",
            format_func=lambda value: "Runner review" if value == "Runner / operator review" else value,
        )
        st.header("Case File Mode")
        st.caption(
            "Exploratory timing review using the case file and workflow timing ledger."
        )
        refresh_status = poll_refresh_status()
        refresh_running = bool(refresh_status and refresh_status.get("running"))
        if st.button(
            "Refresh data",
            key="refresh_local_exports",
            help="Run the Snowflake export and reload the local CSV cache.",
            disabled=refresh_running,
        ):
            st.session_state["last_export_refresh"] = start_local_export_refresh()
            st.rerun()
        render_refresh_status()
        with st.expander("Data status", expanded=False):
            loaded = {
                "delivery_case_file": not delivery_case_file.empty,
                workflow_ledger_source: not workflow_ledger.empty,
                "operator_lookup": not operator_lookup.empty,
            }
            for name, is_loaded in loaded.items():
                st.write(f"{name}: {'loaded' if is_loaded else 'missing'}")
            if "local_order_date" in delivery_case_file.columns and not delivery_case_file.empty:
                cache_dates = pd.to_datetime(
                    delivery_case_file["local_order_date"],
                    errors="coerce",
                ).dt.date.dropna()
                if not cache_dates.empty:
                    st.caption(
                        f"Cached local dates: {cache_dates.min()} through {cache_dates.max()}"
                    )
            if metadata:
                st.caption(f"Generated: {metadata.get('generated_at', 'unknown')}")
                source_filter = metadata.get("source_date_filter")
                if source_filter:
                    st.caption(f"Source window: {source_filter}")
            st.caption(
                "Refresh with `./venv/bin/python run_manager_view.py`, or pass "
                "`--source-start-date`, `--source-end-date`, or `--full-refresh`."
            )

    if page == "Chain overview":
        debug_mode = page_header_with_debug_toggle(
            "Chain timing overview",
            "Compare delivery-level critical-path composition and workflow target overrun across a selected restaurant location.",
            key="chain_overview_debug_mode",
            help_text="Show audit/provenance tables such as profile source rows, timestamp coverage, and actor context.",
        )
        render_chain_overview(delivery_case_file, workflow_ledger, operator_lookup, debug_mode=debug_mode)
    elif page == "Runner / operator review":
        debug_mode = page_header_with_debug_toggle(
            "Runner / operator review",
            "Review role-associated timing for one selected fulfillment user ID. Exploratory only; not a performance score.",
            key="runner_review_debug_mode",
            help_text="Show row-level inspection tables and source-field provenance for the selected runner/operator.",
        )
        render_runner_review(delivery_case_file, operator_lookup, debug_mode=debug_mode)
    else:
        debug_mode = page_header_with_debug_toggle(
            "Single delivery review",
            "Pick one completed delivery and compare observed timing against workflow fixed targets.",
            key="single_delivery_debug_mode",
            help_text="Show raw provenance tables, timestamp-difference rows, and target-step issue details.",
        )
        render_case_file(
            delivery_case_file,
            workflow_ledger,
            operator_lookup,
            debug_mode=debug_mode,
        )


if __name__ == "__main__":
    main()
