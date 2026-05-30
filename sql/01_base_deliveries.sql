-- V1 exploratory base spine for P2 restaurant timing analysis.
--
-- Grain: one row per delivery_id / mission_id from fct_p2_deliveries.
-- This file intentionally keeps candidate labels and raw/audit fields because
-- final source-of-truth definitions are still being validated.

CREATE OR REPLACE TEMPORARY VIEW p2_step_timing_base_deliveries AS
WITH source_rows AS (
    SELECT
        d.delivery_id,
        d.delivery_intent_id,
        d.order_id,
        d.mission_id,
        d.vehicle_id,
        d.partner_site_id,

        d.partner_name,
        d.partner_site_name,
        COALESCE(d.zipline_site_name, ps.zipline_site_name) AS zipline_site_name,
        d.partner_site_timezone,
        d.loading_type_label,
        d.order_type,

        ps.order_integration,
        ps.enable_merchant_tablet,
        ps.prep_flow_variant,
        ps.is_partner_loaded,
        ps.can_load_from_dock,
        ps.partner_prep_time_minutes,

        -- Candidate, not official, fulfillment-interface classification.
        -- Integration is checked first because some integrated partners may
        -- also have tablet-related configuration flags.
        CASE
            WHEN ps.order_integration IS NOT NULL THEN 'Integration'
            WHEN ps.enable_merchant_tablet = TRUE THEN 'Tablet'
            ELSE 'Human API / Manual'
        END AS order_placement_type_candidate,

        d.delivery_status,
        d.delivery_outcome,
        di.delivery_intent_status,
        di.delivery_intent_outcome,

        d.time_delivery_created_utc,
        d.time_delivery_created_local,
        di.time_order_created_local,
        di.time_order_placing_started_local,
        di.time_order_placing_completed_local,
        di.time_prep_completed_local,
        di.time_partner_pickup_started_local,
        di.time_partner_pickup_arrived_local,
        di.time_partner_pickup_completed_local,

        -- time_ready_to_load_utc is the strongest current candidate for the
        -- loading-availability concept, but its exact source logic is still
        -- unconfirmed. Keep candidate in the field name.
        CONVERT_TIMEZONE(
            d.partner_site_timezone,
            d.time_ready_to_load_utc
        )::TIMESTAMP_NTZ AS time_ready_to_load_candidate_local,

        d.time_load_started_local,
        d.time_load_completed_local,
        d.time_began_preflight_local,
        d.time_launched_local,
        CONVERT_TIMEZONE(
            d.partner_site_timezone,
            d.time_delivery_attempted_utc
        )::TIMESTAMP_NTZ AS time_delivery_attempted_local,
        d.time_delivered_local,

        CONVERT_TIMEZONE(
            d.partner_site_timezone,
            d.time_zipping_point_selected_utc
        )::TIMESTAMP_NTZ AS time_zipping_point_selected_local,
        CONVERT_TIMEZONE(
            d.partner_site_timezone,
            d.time_zipping_point_pickup_start_utc
        )::TIMESTAMP_NTZ AS time_zipping_point_pickup_start_local,
        CONVERT_TIMEZONE(
            d.partner_site_timezone,
            d.time_zipping_point_pickup_end_utc
        )::TIMESTAMP_NTZ AS time_zipping_point_pickup_end_local,

        di.estimate_partner_prep_seconds,
        di.estimate_pick_seconds,
        di.estimate_prep_seconds,
        di.estimate_load_seconds,
        di.estimate_flight_seconds,

        di.time_estimated_partner_prep_start_local,
        di.time_estimated_partner_prep_end_local,
        di.time_estimated_pick_start_local,
        di.time_estimated_pick_end_local,
        di.time_estimated_prep_start_local,
        di.time_estimated_prep_end_local,
        di.time_estimated_load_start_local,
        di.time_estimated_load_end_local,
        di.time_estimated_flight_start_local,
        di.time_estimated_flight_end_local,
        di.time_delivery_eta_start_local,
        di.time_delivery_eta_end_local,
        di.time_delivery_eta_midpoint_local,
        CONVERT_TIMEZONE(
            d.partner_site_timezone,
            di.time_prep_deadline_utc
        )::TIMESTAMP_NTZ AS time_prep_deadline_local,

        -- loaded_by_user_id is delivery-scoped and useful for exploratory
        -- operator analysis, but it should not be treated as full-workflow
        -- runner identity.
        d.loaded_by_user_id AS load_operator_user_id,
        d.portal_user_id,
        di.pick_completed_by_user_id,
        di.prep_completed_by_user_id,

        d.delivery_cancellation_reason,
        d.delivery_failure_reason,
        di.cancellation_reason_category,
        di.cancellation_reason,
        di.delay_reason,
        di.unsuccessful_reason,
        di.downtime_during_order,
        di.downtime_event_ids,
        di.downtime_reasons,
        di.did_have_zipping_point_loading_failure,
        d.zipping_point_loading_status,
        d.did_zipping_point_droid_left_behind,
        CONVERT_TIMEZONE(
            d.partner_site_timezone,
            d.time_portal_app_failure_utc
        )::TIMESTAMP_NTZ AS time_portal_app_failure_local,
        d.portal_app_failure_reason,
        d.portal_app_errors,
        CONVERT_TIMEZONE(
            d.partner_site_timezone,
            d.time_failed_utc
        )::TIMESTAMP_NTZ AS time_failed_local,

        -- Existing precomputed exceeded fields are kept raw. In v1.1, the
        -- mart exceeded-estimate fields are the preferred ETA-baseline loss
        -- source after applying eligibility checks in 04_loss_metrics.sql.
        di.exceeded_partner_prep_estimate_by_minutes,
        di.exceeded_pick_estimate_by_minutes,
        di.exceeded_prep_estimate_by_minutes,
        di.exceeded_load_estimate_by_minutes,
        di.exceeded_preflight_estimate_by_minutes,
        di.missed_delivery_eta_by_minutes
        -- Delivery-level exceeded_*_slo_by_minutes fields are deprecated and
        -- intentionally excluded from new manager-facing outputs.
    FROM BIZ.dbt.fct_p2_deliveries d
    JOIN BIZ.dbt.fct_p2_delivery_intents di
        ON d.delivery_intent_id = di.delivery_intent_id
    JOIN BIZ.dbt.dim_partner_sites ps
        ON d.partner_site_id = ps.partner_site_id
    WHERE ps.partner_vertical = 'RESTAURANT'
      AND d.order_type = 'Live'
      {{ source_date_filter }}
)
SELECT
    source_rows.*,
    COUNT(*) OVER (PARTITION BY delivery_id) AS delivery_id_row_count_in_base,
    COUNT(*) OVER (PARTITION BY mission_id) AS mission_id_row_count_in_base,
    COUNT(*) OVER (PARTITION BY order_id) AS order_id_row_count_in_base,
    COUNT(*) OVER (PARTITION BY delivery_intent_id) AS delivery_intent_id_row_count_in_base
FROM source_rows;
