-- Initial exploratory summaries.
--
-- These summaries intentionally aggregate delivered rows only. Failed and
-- cancelled deliveries remain available in the detail views for exception
-- analysis, but should not be mixed into ordinary completed-delivery durations.
--
-- V1.1 loss semantics:
-- - Additive ETA-loss totals use mart exceeded-estimate fields after segment
--   eligibility checks in 04_loss_metrics.sql.
-- - Duration-over-estimate fields are diagnostic comparisons only.

CREATE OR REPLACE TEMPORARY VIEW p2_step_timing_summary_partner_site AS
SELECT
    partner_site_name,
    partner_name,
    loading_type_label,
    order_placement_type_candidate,
    zipline_site_name,
    is_partner_loaded,
    can_load_from_dock,

    COUNT(*) AS "rows",
    COUNT_IF(is_delivered) AS delivered_count,

    PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY order_to_delivered_minutes) AS p50_order_to_delivered_minutes,
    PERCENTILE_CONT(0.9) WITHIN GROUP (ORDER BY order_to_delivered_minutes) AS p90_order_to_delivered_minutes,
    PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY order_to_prep_completed_minutes) AS p50_order_to_prep_completed_minutes,
    PERCENTILE_CONT(0.9) WITHIN GROUP (ORDER BY order_to_prep_completed_minutes) AS p90_order_to_prep_completed_minutes,
    PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY partner_pickup_arrived_to_completed_minutes) AS p50_pickup_arrived_to_completed_minutes,
    PERCENTILE_CONT(0.9) WITHIN GROUP (ORDER BY partner_pickup_arrived_to_completed_minutes) AS p90_pickup_arrived_to_completed_minutes,
    PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY ready_to_load_to_load_completed_minutes) AS p50_ready_to_load_to_load_completed_minutes,
    PERCENTILE_CONT(0.9) WITHIN GROUP (ORDER BY ready_to_load_to_load_completed_minutes) AS p90_ready_to_load_to_load_completed_minutes,
    PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY load_started_to_completed_minutes) AS p50_load_started_to_completed_minutes,
    PERCENTILE_CONT(0.9) WITHIN GROUP (ORDER BY load_started_to_completed_minutes) AS p90_load_started_to_completed_minutes,
    PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY launch_to_attempted_minutes) AS p50_launch_to_attempted_minutes,
    PERCENTILE_CONT(0.9) WITHIN GROUP (ORDER BY launch_to_attempted_minutes) AS p90_launch_to_attempted_minutes,

    SUM(mart_partner_prep_eta_loss_minutes_for_total) AS total_mart_partner_prep_eta_loss_minutes,
    SUM(mart_load_eta_loss_minutes_for_total) AS total_mart_load_eta_loss_minutes,
    SUM(mart_preflight_eta_loss_minutes_for_total) AS total_mart_preflight_eta_loss_minutes,
    SUM(mart_delivery_eta_loss_minutes_for_total) AS total_mart_delivery_eta_loss_minutes,
    SUM(mart_known_eta_loss_minutes_for_total) AS total_known_mart_eta_loss_minutes,

    PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY mart_partner_prep_eta_loss_minutes_for_total) AS p50_mart_partner_prep_eta_loss_minutes,
    PERCENTILE_CONT(0.9) WITHIN GROUP (ORDER BY mart_partner_prep_eta_loss_minutes_for_total) AS p90_mart_partner_prep_eta_loss_minutes,
    PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY mart_load_eta_loss_minutes_for_total) AS p50_mart_load_eta_loss_minutes,
    PERCENTILE_CONT(0.9) WITHIN GROUP (ORDER BY mart_load_eta_loss_minutes_for_total) AS p90_mart_load_eta_loss_minutes,
    PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY mart_preflight_eta_loss_minutes_for_total) AS p50_mart_preflight_eta_loss_minutes,
    PERCENTILE_CONT(0.9) WITHIN GROUP (ORDER BY mart_preflight_eta_loss_minutes_for_total) AS p90_mart_preflight_eta_loss_minutes,
    PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY mart_delivery_eta_loss_minutes_for_total) AS p50_mart_delivery_eta_loss_minutes,
    PERCENTILE_CONT(0.9) WITHIN GROUP (ORDER BY mart_delivery_eta_loss_minutes_for_total) AS p90_mart_delivery_eta_loss_minutes,

    PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY duration_over_partner_prep_estimate_minutes) AS p50_diagnostic_duration_over_partner_prep_estimate_minutes,
    PERCENTILE_CONT(0.9) WITHIN GROUP (ORDER BY duration_over_partner_prep_estimate_minutes) AS p90_diagnostic_duration_over_partner_prep_estimate_minutes,
    PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY duration_over_load_estimate_minutes) AS p50_diagnostic_duration_over_load_estimate_minutes,
    PERCENTILE_CONT(0.9) WITHIN GROUP (ORDER BY duration_over_load_estimate_minutes) AS p90_diagnostic_duration_over_load_estimate_minutes,
    PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY duration_over_flight_estimate_minutes) AS p50_diagnostic_duration_over_flight_estimate_minutes,
    PERCENTILE_CONT(0.9) WITHIN GROUP (ORDER BY duration_over_flight_estimate_minutes) AS p90_diagnostic_duration_over_flight_estimate_minutes,

    COUNT_IF(NOT has_valid_order_to_delivered) AS missing_or_invalid_order_to_delivered_count,
    COUNT_IF(NOT has_valid_order_to_prep) AS missing_or_invalid_order_to_prep_count,
    COUNT_IF(NOT has_valid_pickup_arrived_to_completed) AS missing_or_invalid_pickup_arrived_to_completed_count,
    COUNT_IF(NOT has_valid_ready_to_load_to_load_completed) AS missing_or_invalid_ready_to_load_to_load_completed_count,
    COUNT_IF(NOT has_valid_load_started_to_completed) AS missing_or_invalid_load_started_to_completed_count,
    COUNT_IF(NOT has_valid_launch_to_attempted) AS missing_or_invalid_launch_to_attempted_count
FROM p2_step_timing_loss_metrics
WHERE is_delivered
GROUP BY 1, 2, 3, 4, 5, 6, 7
HAVING COUNT(*) >= 10
ORDER BY total_known_mart_eta_loss_minutes DESC, "rows" DESC;

CREATE OR REPLACE TEMPORARY VIEW p2_step_timing_summary_order_hour AS
SELECT
    DATE_TRUNC('hour', time_order_created_local) AS order_created_local_hour,
    loading_type_label,
    order_placement_type_candidate,
    zipline_site_name,
    is_partner_loaded,
    can_load_from_dock,

    COUNT(*) AS "rows",
    COUNT_IF(is_delivered) AS delivered_count,

    PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY order_to_delivered_minutes) AS p50_order_to_delivered_minutes,
    PERCENTILE_CONT(0.9) WITHIN GROUP (ORDER BY order_to_delivered_minutes) AS p90_order_to_delivered_minutes,
    PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY order_to_prep_completed_minutes) AS p50_order_to_prep_completed_minutes,
    PERCENTILE_CONT(0.9) WITHIN GROUP (ORDER BY order_to_prep_completed_minutes) AS p90_order_to_prep_completed_minutes,
    PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY partner_pickup_arrived_to_completed_minutes) AS p50_pickup_arrived_to_completed_minutes,
    PERCENTILE_CONT(0.9) WITHIN GROUP (ORDER BY partner_pickup_arrived_to_completed_minutes) AS p90_pickup_arrived_to_completed_minutes,
    PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY ready_to_load_to_load_completed_minutes) AS p50_ready_to_load_to_load_completed_minutes,
    PERCENTILE_CONT(0.9) WITHIN GROUP (ORDER BY ready_to_load_to_load_completed_minutes) AS p90_ready_to_load_to_load_completed_minutes,
    PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY load_started_to_completed_minutes) AS p50_load_started_to_completed_minutes,
    PERCENTILE_CONT(0.9) WITHIN GROUP (ORDER BY load_started_to_completed_minutes) AS p90_load_started_to_completed_minutes,
    PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY launch_to_attempted_minutes) AS p50_launch_to_attempted_minutes,
    PERCENTILE_CONT(0.9) WITHIN GROUP (ORDER BY launch_to_attempted_minutes) AS p90_launch_to_attempted_minutes,

    SUM(mart_partner_prep_eta_loss_minutes_for_total) AS total_mart_partner_prep_eta_loss_minutes,
    SUM(mart_load_eta_loss_minutes_for_total) AS total_mart_load_eta_loss_minutes,
    SUM(mart_preflight_eta_loss_minutes_for_total) AS total_mart_preflight_eta_loss_minutes,
    SUM(mart_delivery_eta_loss_minutes_for_total) AS total_mart_delivery_eta_loss_minutes,
    SUM(mart_known_eta_loss_minutes_for_total) AS total_known_mart_eta_loss_minutes,

    PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY duration_over_partner_prep_estimate_minutes) AS p50_diagnostic_duration_over_partner_prep_estimate_minutes,
    PERCENTILE_CONT(0.9) WITHIN GROUP (ORDER BY duration_over_partner_prep_estimate_minutes) AS p90_diagnostic_duration_over_partner_prep_estimate_minutes,
    PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY duration_over_load_estimate_minutes) AS p50_diagnostic_duration_over_load_estimate_minutes,
    PERCENTILE_CONT(0.9) WITHIN GROUP (ORDER BY duration_over_load_estimate_minutes) AS p90_diagnostic_duration_over_load_estimate_minutes,
    PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY duration_over_flight_estimate_minutes) AS p50_diagnostic_duration_over_flight_estimate_minutes,
    PERCENTILE_CONT(0.9) WITHIN GROUP (ORDER BY duration_over_flight_estimate_minutes) AS p90_diagnostic_duration_over_flight_estimate_minutes,

    COUNT_IF(NOT has_valid_order_to_delivered) AS missing_or_invalid_order_to_delivered_count,
    COUNT_IF(NOT has_valid_order_to_prep) AS missing_or_invalid_order_to_prep_count,
    COUNT_IF(NOT has_valid_pickup_arrived_to_completed) AS missing_or_invalid_pickup_arrived_to_completed_count,
    COUNT_IF(NOT has_valid_ready_to_load_to_load_completed) AS missing_or_invalid_ready_to_load_to_load_completed_count,
    COUNT_IF(NOT has_valid_load_started_to_completed) AS missing_or_invalid_load_started_to_completed_count,
    COUNT_IF(NOT has_valid_launch_to_attempted) AS missing_or_invalid_launch_to_attempted_count
FROM p2_step_timing_loss_metrics
WHERE is_delivered
GROUP BY 1, 2, 3, 4, 5, 6
ORDER BY "rows" DESC;

CREATE OR REPLACE TEMPORARY VIEW p2_step_timing_summary_load_hour AS
SELECT
    DATE_TRUNC('hour', time_load_started_local) AS load_started_local_hour,
    loading_type_label,
    order_placement_type_candidate,
    zipline_site_name,
    is_partner_loaded,
    can_load_from_dock,

    COUNT(*) AS "rows",
    COUNT_IF(is_delivered) AS delivered_count,

    PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY order_to_delivered_minutes) AS p50_order_to_delivered_minutes,
    PERCENTILE_CONT(0.9) WITHIN GROUP (ORDER BY order_to_delivered_minutes) AS p90_order_to_delivered_minutes,
    PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY order_to_prep_completed_minutes) AS p50_order_to_prep_completed_minutes,
    PERCENTILE_CONT(0.9) WITHIN GROUP (ORDER BY order_to_prep_completed_minutes) AS p90_order_to_prep_completed_minutes,
    PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY partner_pickup_arrived_to_completed_minutes) AS p50_pickup_arrived_to_completed_minutes,
    PERCENTILE_CONT(0.9) WITHIN GROUP (ORDER BY partner_pickup_arrived_to_completed_minutes) AS p90_pickup_arrived_to_completed_minutes,
    PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY ready_to_load_to_load_completed_minutes) AS p50_ready_to_load_to_load_completed_minutes,
    PERCENTILE_CONT(0.9) WITHIN GROUP (ORDER BY ready_to_load_to_load_completed_minutes) AS p90_ready_to_load_to_load_completed_minutes,
    PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY load_started_to_completed_minutes) AS p50_load_started_to_completed_minutes,
    PERCENTILE_CONT(0.9) WITHIN GROUP (ORDER BY load_started_to_completed_minutes) AS p90_load_started_to_completed_minutes,
    PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY launch_to_attempted_minutes) AS p50_launch_to_attempted_minutes,
    PERCENTILE_CONT(0.9) WITHIN GROUP (ORDER BY launch_to_attempted_minutes) AS p90_launch_to_attempted_minutes,

    SUM(mart_partner_prep_eta_loss_minutes_for_total) AS total_mart_partner_prep_eta_loss_minutes,
    SUM(mart_load_eta_loss_minutes_for_total) AS total_mart_load_eta_loss_minutes,
    SUM(mart_preflight_eta_loss_minutes_for_total) AS total_mart_preflight_eta_loss_minutes,
    SUM(mart_delivery_eta_loss_minutes_for_total) AS total_mart_delivery_eta_loss_minutes,
    SUM(mart_known_eta_loss_minutes_for_total) AS total_known_mart_eta_loss_minutes,

    PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY duration_over_partner_prep_estimate_minutes) AS p50_diagnostic_duration_over_partner_prep_estimate_minutes,
    PERCENTILE_CONT(0.9) WITHIN GROUP (ORDER BY duration_over_partner_prep_estimate_minutes) AS p90_diagnostic_duration_over_partner_prep_estimate_minutes,
    PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY duration_over_load_estimate_minutes) AS p50_diagnostic_duration_over_load_estimate_minutes,
    PERCENTILE_CONT(0.9) WITHIN GROUP (ORDER BY duration_over_load_estimate_minutes) AS p90_diagnostic_duration_over_load_estimate_minutes,
    PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY duration_over_flight_estimate_minutes) AS p50_diagnostic_duration_over_flight_estimate_minutes,
    PERCENTILE_CONT(0.9) WITHIN GROUP (ORDER BY duration_over_flight_estimate_minutes) AS p90_diagnostic_duration_over_flight_estimate_minutes,

    COUNT_IF(NOT has_valid_order_to_delivered) AS missing_or_invalid_order_to_delivered_count,
    COUNT_IF(NOT has_valid_order_to_prep) AS missing_or_invalid_order_to_prep_count,
    COUNT_IF(NOT has_valid_pickup_arrived_to_completed) AS missing_or_invalid_pickup_arrived_to_completed_count,
    COUNT_IF(NOT has_valid_ready_to_load_to_load_completed) AS missing_or_invalid_ready_to_load_to_load_completed_count,
    COUNT_IF(NOT has_valid_load_started_to_completed) AS missing_or_invalid_load_started_to_completed_count,
    COUNT_IF(NOT has_valid_launch_to_attempted) AS missing_or_invalid_launch_to_attempted_count
FROM p2_step_timing_loss_metrics
WHERE is_delivered
GROUP BY 1, 2, 3, 4, 5, 6
ORDER BY "rows" DESC;

CREATE OR REPLACE TEMPORARY VIEW p2_step_timing_summary_load_operator AS
SELECT
    load_operator_user_id,
    loading_type_label,
    order_placement_type_candidate,
    zipline_site_name,
    is_partner_loaded,
    can_load_from_dock,

    COUNT(*) AS "rows",
    COUNT_IF(is_delivered) AS delivered_count,
    COUNT(DISTINCT partner_site_name) AS partner_site_count,

    PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY order_to_delivered_minutes) AS p50_order_to_delivered_minutes,
    PERCENTILE_CONT(0.9) WITHIN GROUP (ORDER BY order_to_delivered_minutes) AS p90_order_to_delivered_minutes,
    PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY order_to_prep_completed_minutes) AS p50_order_to_prep_completed_minutes,
    PERCENTILE_CONT(0.9) WITHIN GROUP (ORDER BY order_to_prep_completed_minutes) AS p90_order_to_prep_completed_minutes,
    PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY partner_pickup_arrived_to_completed_minutes) AS p50_pickup_arrived_to_completed_minutes,
    PERCENTILE_CONT(0.9) WITHIN GROUP (ORDER BY partner_pickup_arrived_to_completed_minutes) AS p90_pickup_arrived_to_completed_minutes,
    PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY ready_to_load_to_load_completed_minutes) AS p50_ready_to_load_to_load_completed_minutes,
    PERCENTILE_CONT(0.9) WITHIN GROUP (ORDER BY ready_to_load_to_load_completed_minutes) AS p90_ready_to_load_to_load_completed_minutes,
    PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY load_started_to_completed_minutes) AS p50_load_started_to_completed_minutes,
    PERCENTILE_CONT(0.9) WITHIN GROUP (ORDER BY load_started_to_completed_minutes) AS p90_load_started_to_completed_minutes,
    PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY launch_to_attempted_minutes) AS p50_launch_to_attempted_minutes,
    PERCENTILE_CONT(0.9) WITHIN GROUP (ORDER BY launch_to_attempted_minutes) AS p90_launch_to_attempted_minutes,

    SUM(mart_partner_prep_eta_loss_minutes_for_total) AS total_mart_partner_prep_eta_loss_minutes,
    SUM(mart_load_eta_loss_minutes_for_total) AS total_mart_load_eta_loss_minutes,
    SUM(mart_preflight_eta_loss_minutes_for_total) AS total_mart_preflight_eta_loss_minutes,
    SUM(mart_delivery_eta_loss_minutes_for_total) AS total_mart_delivery_eta_loss_minutes,
    SUM(mart_known_eta_loss_minutes_for_total) AS total_known_mart_eta_loss_minutes,

    PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY duration_over_partner_prep_estimate_minutes) AS p50_diagnostic_duration_over_partner_prep_estimate_minutes,
    PERCENTILE_CONT(0.9) WITHIN GROUP (ORDER BY duration_over_partner_prep_estimate_minutes) AS p90_diagnostic_duration_over_partner_prep_estimate_minutes,
    PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY duration_over_load_estimate_minutes) AS p50_diagnostic_duration_over_load_estimate_minutes,
    PERCENTILE_CONT(0.9) WITHIN GROUP (ORDER BY duration_over_load_estimate_minutes) AS p90_diagnostic_duration_over_load_estimate_minutes,
    PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY duration_over_flight_estimate_minutes) AS p50_diagnostic_duration_over_flight_estimate_minutes,
    PERCENTILE_CONT(0.9) WITHIN GROUP (ORDER BY duration_over_flight_estimate_minutes) AS p90_diagnostic_duration_over_flight_estimate_minutes,

    COUNT_IF(NOT has_valid_order_to_delivered) AS missing_or_invalid_order_to_delivered_count,
    COUNT_IF(NOT has_valid_order_to_prep) AS missing_or_invalid_order_to_prep_count,
    COUNT_IF(NOT has_valid_pickup_arrived_to_completed) AS missing_or_invalid_pickup_arrived_to_completed_count,
    COUNT_IF(NOT has_valid_ready_to_load_to_load_completed) AS missing_or_invalid_ready_to_load_to_load_completed_count,
    COUNT_IF(NOT has_valid_load_started_to_completed) AS missing_or_invalid_load_started_to_completed_count,
    COUNT_IF(NOT has_valid_launch_to_attempted) AS missing_or_invalid_launch_to_attempted_count
FROM p2_step_timing_loss_metrics
WHERE is_delivered
  AND load_operator_user_id IS NOT NULL
GROUP BY 1, 2, 3, 4, 5, 6
HAVING COUNT(*) >= 20
ORDER BY total_known_mart_eta_loss_minutes DESC, "rows" DESC;

CREATE OR REPLACE TEMPORARY VIEW p2_step_timing_loss_coverage_by_partner_site AS
WITH grouped AS (
SELECT
    loading_type_label,
    order_placement_type_candidate,
    partner_site_name,
    partner_name,

    COUNT(*) AS "rows",
    COUNT_IF(is_delivered) AS delivered_count,

    COUNT_IF(is_mart_partner_prep_eta_loss_eligible) AS partner_prep_loss_eligible_count,
    COUNT_IF(is_mart_partner_prep_eta_loss_eligible AND mart_partner_prep_eta_loss_minutes_raw IS NULL)
        AS partner_prep_raw_null_count,

    COUNT_IF(is_mart_load_eta_loss_eligible) AS load_loss_eligible_count,
    COUNT_IF(is_mart_load_eta_loss_eligible AND mart_load_eta_loss_minutes_raw IS NULL)
        AS load_raw_null_count,

    COUNT_IF(is_mart_preflight_eta_loss_eligible) AS preflight_loss_eligible_count,
    COUNT_IF(is_mart_preflight_eta_loss_eligible AND mart_preflight_eta_loss_minutes_raw IS NULL)
        AS preflight_raw_null_count,

    COUNT_IF(is_mart_delivery_eta_loss_eligible) AS delivery_eta_loss_eligible_count,
    COUNT_IF(is_mart_delivery_eta_loss_eligible AND mart_delivery_eta_loss_minutes_raw IS NULL)
        AS delivery_eta_raw_null_count
FROM p2_step_timing_loss_metrics
GROUP BY 1, 2, 3, 4
)
SELECT
    grouped.*,
    partner_prep_raw_null_count / NULLIF(partner_prep_loss_eligible_count, 0)
        AS partner_prep_raw_null_rate,
    load_raw_null_count / NULLIF(load_loss_eligible_count, 0)
        AS load_raw_null_rate,
    preflight_raw_null_count / NULLIF(preflight_loss_eligible_count, 0)
        AS preflight_raw_null_rate,
    delivery_eta_raw_null_count / NULLIF(delivery_eta_loss_eligible_count, 0)
        AS delivery_eta_raw_null_rate
FROM grouped
ORDER BY "rows" DESC;

CREATE OR REPLACE TEMPORARY VIEW p2_step_timing_loss_top_site_segment_breakdown AS
WITH grouped AS (
    SELECT
        partner_site_name,
        partner_name,
        loading_type_label,
        order_placement_type_candidate,

        COUNT(*) AS delivered_rows,
        COUNT(DISTINCT order_id) AS order_count,
        COUNT(DISTINCT delivery_intent_id) AS delivery_intent_count,
        COUNT(DISTINCT mission_id) AS mission_count,
        COUNT_IF(has_duplicate_order_id OR has_duplicate_delivery_intent_id)
            AS duplicate_order_or_intent_delivery_rows,

        SUM(mart_known_eta_loss_minutes_for_total) AS total_known_mart_eta_loss_minutes,
        SUM(mart_partner_prep_eta_loss_minutes_for_total) AS total_partner_prep_eta_loss_minutes,
        SUM(mart_load_eta_loss_minutes_for_total) AS total_load_eta_loss_minutes,
        SUM(mart_preflight_eta_loss_minutes_for_total) AS total_preflight_eta_loss_minutes,
        SUM(mart_delivery_eta_loss_minutes_for_total) AS total_delivery_eta_loss_minutes,

        PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY order_to_delivered_minutes) AS p50_order_to_delivered_minutes,
        PERCENTILE_CONT(0.9) WITHIN GROUP (ORDER BY order_to_delivered_minutes) AS p90_order_to_delivered_minutes,
        PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY order_to_prep_completed_minutes) AS p50_order_to_prep_completed_minutes,
        PERCENTILE_CONT(0.9) WITHIN GROUP (ORDER BY order_to_prep_completed_minutes) AS p90_order_to_prep_completed_minutes,
        PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY partner_pickup_arrived_to_completed_minutes) AS p50_pickup_arrived_to_completed_minutes,
        PERCENTILE_CONT(0.9) WITHIN GROUP (ORDER BY partner_pickup_arrived_to_completed_minutes) AS p90_pickup_arrived_to_completed_minutes,
        PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY load_started_to_completed_minutes) AS p50_load_started_to_completed_minutes,
        PERCENTILE_CONT(0.9) WITHIN GROUP (ORDER BY load_started_to_completed_minutes) AS p90_load_started_to_completed_minutes,
        PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY ready_to_load_to_load_completed_minutes) AS p50_ready_to_load_to_load_completed_minutes,
        PERCENTILE_CONT(0.9) WITHIN GROUP (ORDER BY ready_to_load_to_load_completed_minutes) AS p90_ready_to_load_to_load_completed_minutes,
        PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY launch_to_attempted_minutes) AS p50_launch_to_attempted_minutes,
        PERCENTILE_CONT(0.9) WITHIN GROUP (ORDER BY launch_to_attempted_minutes) AS p90_launch_to_attempted_minutes,

        PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY duration_over_partner_prep_estimate_minutes)
            AS p50_diagnostic_duration_over_partner_prep_estimate_minutes,
        PERCENTILE_CONT(0.9) WITHIN GROUP (ORDER BY duration_over_partner_prep_estimate_minutes)
            AS p90_diagnostic_duration_over_partner_prep_estimate_minutes,
        PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY duration_over_load_estimate_minutes)
            AS p50_diagnostic_duration_over_load_estimate_minutes,
        PERCENTILE_CONT(0.9) WITHIN GROUP (ORDER BY duration_over_load_estimate_minutes)
            AS p90_diagnostic_duration_over_load_estimate_minutes,
        PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY duration_over_flight_estimate_minutes)
            AS p50_diagnostic_duration_over_flight_estimate_minutes,
        PERCENTILE_CONT(0.9) WITHIN GROUP (ORDER BY duration_over_flight_estimate_minutes)
            AS p90_diagnostic_duration_over_flight_estimate_minutes,

        PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY prep_completed_after_estimated_partner_prep_end_minutes)
            AS p50_prep_completed_after_estimated_partner_prep_end_minutes,
        PERCENTILE_CONT(0.9) WITHIN GROUP (ORDER BY prep_completed_after_estimated_partner_prep_end_minutes)
            AS p90_prep_completed_after_estimated_partner_prep_end_minutes,
        PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY pickup_completed_after_estimated_pick_end_minutes)
            AS p50_pickup_completed_after_estimated_pick_end_minutes,
        PERCENTILE_CONT(0.9) WITHIN GROUP (ORDER BY pickup_completed_after_estimated_pick_end_minutes)
            AS p90_pickup_completed_after_estimated_pick_end_minutes,
        PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY load_completed_after_estimated_load_end_minutes)
            AS p50_load_completed_after_estimated_load_end_minutes,
        PERCENTILE_CONT(0.9) WITHIN GROUP (ORDER BY load_completed_after_estimated_load_end_minutes)
            AS p90_load_completed_after_estimated_load_end_minutes,
        PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY launch_after_estimated_flight_start_minutes)
            AS p50_launch_after_estimated_flight_start_minutes,
        PERCENTILE_CONT(0.9) WITHIN GROUP (ORDER BY launch_after_estimated_flight_start_minutes)
            AS p90_launch_after_estimated_flight_start_minutes,
        PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY delivered_after_delivery_eta_end_minutes)
            AS p50_delivered_after_delivery_eta_end_minutes,
        PERCENTILE_CONT(0.9) WITHIN GROUP (ORDER BY delivered_after_delivery_eta_end_minutes)
            AS p90_delivered_after_delivery_eta_end_minutes,

        COUNT_IF(is_mart_partner_prep_eta_loss_eligible) AS partner_prep_loss_eligible_count,
        COUNT_IF(is_mart_partner_prep_eta_loss_eligible AND mart_partner_prep_eta_loss_minutes_raw IS NULL)
            AS partner_prep_raw_null_count,
        COUNT_IF(is_mart_load_eta_loss_eligible) AS load_loss_eligible_count,
        COUNT_IF(is_mart_load_eta_loss_eligible AND mart_load_eta_loss_minutes_raw IS NULL)
            AS load_raw_null_count,
        COUNT_IF(is_mart_preflight_eta_loss_eligible) AS preflight_loss_eligible_count,
        COUNT_IF(is_mart_preflight_eta_loss_eligible AND mart_preflight_eta_loss_minutes_raw IS NULL)
            AS preflight_raw_null_count,
        COUNT_IF(is_mart_delivery_eta_loss_eligible) AS delivery_eta_loss_eligible_count,
        COUNT_IF(is_mart_delivery_eta_loss_eligible AND mart_delivery_eta_loss_minutes_raw IS NULL)
            AS delivery_eta_raw_null_count
    FROM p2_step_timing_loss_metrics
    WHERE is_delivered
    GROUP BY 1, 2, 3, 4
    HAVING COUNT(*) >= 10
)
SELECT
    partner_site_name,
    partner_name,
    loading_type_label,
    order_placement_type_candidate,
    delivered_rows,
    order_count,
    delivery_intent_count,
    mission_count,
    duplicate_order_or_intent_delivery_rows,
    duplicate_order_or_intent_delivery_rows > 0 AS has_duplicate_order_or_intent,

    total_known_mart_eta_loss_minutes,
    total_partner_prep_eta_loss_minutes,
    total_load_eta_loss_minutes,
    total_preflight_eta_loss_minutes,
    total_delivery_eta_loss_minutes,

    total_partner_prep_eta_loss_minutes / NULLIF(total_known_mart_eta_loss_minutes, 0)
        AS pct_partner_prep_eta_loss,
    total_load_eta_loss_minutes / NULLIF(total_known_mart_eta_loss_minutes, 0)
        AS pct_load_eta_loss,
    total_preflight_eta_loss_minutes / NULLIF(total_known_mart_eta_loss_minutes, 0)
        AS pct_preflight_eta_loss,
    total_delivery_eta_loss_minutes / NULLIF(total_known_mart_eta_loss_minutes, 0)
        AS pct_delivery_eta_loss,

    p50_order_to_delivered_minutes,
    p90_order_to_delivered_minutes,
    p50_order_to_prep_completed_minutes,
    p90_order_to_prep_completed_minutes,
    p50_pickup_arrived_to_completed_minutes,
    p90_pickup_arrived_to_completed_minutes,
    p50_load_started_to_completed_minutes,
    p90_load_started_to_completed_minutes,
    p50_ready_to_load_to_load_completed_minutes,
    p90_ready_to_load_to_load_completed_minutes,
    p50_launch_to_attempted_minutes,
    p90_launch_to_attempted_minutes,

    p50_diagnostic_duration_over_partner_prep_estimate_minutes,
    p90_diagnostic_duration_over_partner_prep_estimate_minutes,
    p50_diagnostic_duration_over_load_estimate_minutes,
    p90_diagnostic_duration_over_load_estimate_minutes,
    p50_diagnostic_duration_over_flight_estimate_minutes,
    p90_diagnostic_duration_over_flight_estimate_minutes,

    p50_prep_completed_after_estimated_partner_prep_end_minutes,
    p90_prep_completed_after_estimated_partner_prep_end_minutes,
    p50_pickup_completed_after_estimated_pick_end_minutes,
    p90_pickup_completed_after_estimated_pick_end_minutes,
    p50_load_completed_after_estimated_load_end_minutes,
    p90_load_completed_after_estimated_load_end_minutes,
    p50_launch_after_estimated_flight_start_minutes,
    p90_launch_after_estimated_flight_start_minutes,
    p50_delivered_after_delivery_eta_end_minutes,
    p90_delivered_after_delivery_eta_end_minutes,

    partner_prep_raw_null_count / NULLIF(partner_prep_loss_eligible_count, 0)
        AS partner_prep_raw_null_rate,
    load_raw_null_count / NULLIF(load_loss_eligible_count, 0)
        AS load_raw_null_rate,
    preflight_raw_null_count / NULLIF(preflight_loss_eligible_count, 0)
        AS preflight_raw_null_rate,
    delivery_eta_raw_null_count / NULLIF(delivery_eta_loss_eligible_count, 0)
        AS delivery_eta_raw_null_rate,
    CASE
        WHEN IFF(COALESCE(partner_prep_raw_null_count / NULLIF(partner_prep_loss_eligible_count, 0), 1) > 0.60, 1, 0)
           + IFF(COALESCE(load_raw_null_count / NULLIF(load_loss_eligible_count, 0), 1) > 0.60, 1, 0)
           + IFF(COALESCE(preflight_raw_null_count / NULLIF(preflight_loss_eligible_count, 0), 1) > 0.60, 1, 0)
           + IFF(COALESCE(delivery_eta_raw_null_count / NULLIF(delivery_eta_loss_eligible_count, 0), 1) > 0.60, 1, 0) > 0
            THEN 'Low'
        WHEN IFF(COALESCE(partner_prep_raw_null_count / NULLIF(partner_prep_loss_eligible_count, 0), 1) <= 0.25, 1, 0)
           + IFF(COALESCE(load_raw_null_count / NULLIF(load_loss_eligible_count, 0), 1) <= 0.25, 1, 0)
           + IFF(COALESCE(preflight_raw_null_count / NULLIF(preflight_loss_eligible_count, 0), 1) <= 0.25, 1, 0)
           + IFF(COALESCE(delivery_eta_raw_null_count / NULLIF(delivery_eta_loss_eligible_count, 0), 1) <= 0.25, 1, 0) >= 3
            THEN 'High'
        ELSE 'Medium'
    END AS loss_coverage_quality_label
FROM grouped
ORDER BY total_known_mart_eta_loss_minutes DESC;

CREATE OR REPLACE TEMPORARY VIEW p2_step_timing_loss_manager_top10 AS
SELECT
    *
FROM p2_step_timing_loss_top_site_segment_breakdown
ORDER BY total_known_mart_eta_loss_minutes DESC
LIMIT 10;
