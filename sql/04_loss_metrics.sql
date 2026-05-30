-- V1.1 loss metrics layer.
--
-- Slack-confirmed semantics:
-- - For ETA-baseline restaurant segment loss, prefer the mart-level
--   exceeded_*_estimate_by_minutes fields from fct_p2_delivery_intents.
-- - Do not treat duration-over-estimate recomputations as official loss.
-- - Raw mart nulls are preserved because null can mean either "not exceeded"
--   or "not computable/not applicable".
-- - Coalesce raw mart loss to zero only after an eligible/completed segment
--   filter has established that the loss field is additive for totals.

CREATE OR REPLACE TEMPORARY VIEW p2_step_timing_loss_metrics AS
WITH eligible_rows AS (
    SELECT
        f.*,

        f.estimate_partner_prep_seconds / 60.0 AS estimate_partner_prep_minutes,
        f.estimate_load_seconds / 60.0 AS estimate_load_minutes,
        f.estimate_flight_seconds / 60.0 AS estimate_flight_minutes,

        -- Raw mart ETA-loss fields. Preserve nulls for coverage/null-semantics
        -- checks. Do not globally coalesce these fields.
        f.exceeded_partner_prep_estimate_by_minutes AS mart_partner_prep_eta_loss_minutes_raw,
        f.exceeded_load_estimate_by_minutes AS mart_load_eta_loss_minutes_raw,
        f.exceeded_preflight_estimate_by_minutes AS mart_preflight_eta_loss_minutes_raw,
        f.missed_delivery_eta_by_minutes AS mart_delivery_eta_loss_minutes_raw,

        (
            f.is_delivered
            AND f.has_valid_order_to_prep
            AND f.estimate_partner_prep_seconds IS NOT NULL
        ) AS is_mart_partner_prep_eta_loss_eligible,

        (
            f.is_delivered
            AND f.has_valid_load_started_to_completed
            AND f.estimate_load_seconds IS NOT NULL
        ) AS is_mart_load_eta_loss_eligible,

        (
            f.is_delivered
            AND f.has_valid_preflight_to_launch
            AND (
                f.exceeded_preflight_estimate_by_minutes IS NOT NULL
                OR (
                    f.time_began_preflight_local IS NOT NULL
                    AND f.time_launched_local IS NOT NULL
                )
            )
        ) AS is_mart_preflight_eta_loss_eligible,

        (
            f.is_delivered
            AND f.time_delivered_local IS NOT NULL
        ) AS is_mart_delivery_eta_loss_eligible,

        -- Diagnostic duration-over-estimate fields. These are simple actual
        -- duration minus estimate comparisons and are not the mart ETA-loss
        -- source of truth.
        CASE
            WHEN f.has_valid_order_to_prep
             AND f.estimate_partner_prep_seconds IS NOT NULL
                THEN GREATEST(
                    0,
                    f.order_to_prep_completed_minutes - f.estimate_partner_prep_seconds / 60.0
                )
        END AS duration_over_partner_prep_estimate_minutes,

        CASE
            WHEN f.has_valid_load_started_to_completed
             AND f.estimate_load_seconds IS NOT NULL
                THEN GREATEST(
                    0,
                    f.load_started_to_completed_minutes - f.estimate_load_seconds / 60.0
                )
        END AS duration_over_load_estimate_minutes,

        CASE
            WHEN f.has_valid_launch_to_attempted
             AND f.estimate_flight_seconds IS NOT NULL
                THEN GREATEST(
                    0,
                    f.launch_to_attempted_minutes - f.estimate_flight_seconds / 60.0
                )
        END AS duration_over_flight_estimate_minutes
    FROM p2_step_timing_segment_quality_flags f
)
,
additive_rows AS (
    SELECT
    eligible_rows.*,

    -- Coalesced additive fields. These intentionally return null for
    -- ineligible/incomplete segments, and zero only for eligible rows where the
    -- raw mart value is null.
    CASE
        WHEN is_mart_partner_prep_eta_loss_eligible
            THEN COALESCE(mart_partner_prep_eta_loss_minutes_raw, 0)
    END AS mart_partner_prep_eta_loss_minutes_for_total,

    CASE
        WHEN is_mart_load_eta_loss_eligible
            THEN COALESCE(mart_load_eta_loss_minutes_raw, 0)
    END AS mart_load_eta_loss_minutes_for_total,

    CASE
        WHEN is_mart_preflight_eta_loss_eligible
            THEN COALESCE(mart_preflight_eta_loss_minutes_raw, 0)
    END AS mart_preflight_eta_loss_minutes_for_total,

    CASE
        WHEN is_mart_delivery_eta_loss_eligible
            THEN COALESCE(mart_delivery_eta_loss_minutes_raw, 0)
    END AS mart_delivery_eta_loss_minutes_for_total
    FROM eligible_rows
)
SELECT
    additive_rows.*,

    COALESCE(mart_partner_prep_eta_loss_minutes_for_total, 0)
    + COALESCE(mart_load_eta_loss_minutes_for_total, 0)
    + COALESCE(mart_preflight_eta_loss_minutes_for_total, 0)
    + COALESCE(mart_delivery_eta_loss_minutes_for_total, 0)
        AS mart_known_eta_loss_minutes_for_total
FROM additive_rows;
