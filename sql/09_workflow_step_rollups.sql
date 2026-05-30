-- Workflow fixed-target step rollups.
--
-- These views intentionally keep target-overrun metrics separate from the
-- existing mart ETA-timeline loss outputs.

CREATE OR REPLACE TEMPORARY VIEW p2_workflow_step_timing_step_rollup AS
WITH delivered_ledger AS (
    SELECT *
    FROM p2_workflow_step_timing_ledger
    WHERE is_delivered
)
SELECT
    partner_site_name,
    partner_name,
    loading_type_label,
    order_placement_type_candidate,
    step_sequence,
    step_key,
    step_label,
    comparability_group,
    target_type,
    include_in_target_overrun,
    source_confidence,

    COUNT(DISTINCT delivery_id) AS delivered_rows,
    COUNT(*) AS expected_delivered_step_rows,
    COUNT_IF(timestamp_status IN ('valid', 'valid_early_or_late')) AS computed_actual_step_rows,
    COUNT_IF(timestamp_status = 'missing_event_mapping') AS missing_event_mapping_rows,
    COUNT_IF(timestamp_status = 'missing_timestamp') AS missing_timestamp_rows,
    COUNT_IF(timestamp_status = 'invalid_event_order') AS invalid_event_order_rows,
    COUNT_IF(include_in_target_overrun) AS target_eligible_step_rows,
    COUNT_IF(target_status = 'target_computable') AS target_computable_rows,
    100.0
        * COUNT_IF(target_status = 'target_computable')
        / NULLIF(COUNT_IF(include_in_target_overrun), 0)
        AS target_computation_rate_pct,

    AVG(CASE
        WHEN timestamp_status IN ('valid', 'valid_early_or_late')
            THEN actual_minutes
    END) AS avg_actual_minutes,
    MEDIAN(CASE
        WHEN timestamp_status IN ('valid', 'valid_early_or_late')
            THEN actual_minutes
    END) AS p50_actual_minutes,
    MAX(CASE
        WHEN timestamp_status IN ('valid', 'valid_early_or_late')
            THEN actual_minutes
    END) AS max_actual_minutes,
    AVG(CASE
        WHEN target_status = 'target_computable'
            THEN target_minutes
    END) AS avg_target_minutes,

    SUM(CASE
        WHEN comparability_group = 'runner_arrival'
         AND timestamp_status = 'valid_early_or_late'
         AND actual_minutes < 0
            THEN ABS(actual_minutes)
        ELSE 0
    END) AS runner_arrived_before_prep_minutes,
    SUM(CASE
        WHEN comparability_group = 'runner_arrival'
         AND timestamp_status IN ('valid', 'valid_early_or_late')
         AND actual_minutes > 0
            THEN actual_minutes
        ELSE 0
    END) AS runner_arrived_after_prep_minutes,

    SUM(COALESCE(step_target_overrun_minutes, 0)) AS known_step_target_overrun_minutes,
    SUM(COALESCE(high_confidence_step_target_overrun_minutes, 0))
        AS high_confidence_known_step_target_overrun_minutes
FROM delivered_ledger
GROUP BY 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11;

CREATE OR REPLACE TEMPORARY VIEW p2_workflow_step_timing_group_rollup AS
WITH delivered_ledger AS (
    SELECT *
    FROM p2_workflow_step_timing_ledger
    WHERE is_delivered
)
,
delivery_target_rollup AS (
    SELECT
        partner_site_name,
        partner_name,
        loading_type_label,
        order_placement_type_candidate,
        delivery_id,
        order_id,
        delivery_intent_id,
        mission_id,
        SUM(COALESCE(step_target_overrun_minutes, 0)) AS delivery_workflow_overrun_minutes,
        SUM(COALESCE(high_confidence_step_target_overrun_minutes, 0))
            AS delivery_high_confidence_workflow_overrun_minutes
    FROM delivered_ledger
    GROUP BY 1, 2, 3, 4, 5, 6, 7, 8
)
,
order_target_rollup AS (
    SELECT
        partner_site_name,
        partner_name,
        loading_type_label,
        order_placement_type_candidate,
        order_id,
        MAX(delivery_workflow_overrun_minutes) AS order_workflow_overrun_minutes
    FROM delivery_target_rollup
    GROUP BY 1, 2, 3, 4, 5
)
,
delivery_intent_target_rollup AS (
    SELECT
        partner_site_name,
        partner_name,
        loading_type_label,
        order_placement_type_candidate,
        delivery_intent_id,
        MAX(delivery_workflow_overrun_minutes) AS delivery_intent_workflow_overrun_minutes
    FROM delivery_target_rollup
    GROUP BY 1, 2, 3, 4, 5
)
,
order_group_rollup AS (
    SELECT
        partner_site_name,
        partner_name,
        loading_type_label,
        order_placement_type_candidate,
        SUM(order_workflow_overrun_minutes) AS order_level_max_workflow_overrun_minutes
    FROM order_target_rollup
    GROUP BY 1, 2, 3, 4
)
,
delivery_intent_group_rollup AS (
    SELECT
        partner_site_name,
        partner_name,
        loading_type_label,
        order_placement_type_candidate,
        SUM(delivery_intent_workflow_overrun_minutes)
            AS delivery_intent_level_max_workflow_overrun_minutes
    FROM delivery_intent_target_rollup
    GROUP BY 1, 2, 3, 4
)
,
group_delivery_rollup AS (
    SELECT
        d.partner_site_name,
        d.partner_name,
        d.loading_type_label,
        d.order_placement_type_candidate,
        o.order_level_max_workflow_overrun_minutes,
        i.delivery_intent_level_max_workflow_overrun_minutes
    FROM (
        SELECT DISTINCT
            partner_site_name,
            partner_name,
            loading_type_label,
            order_placement_type_candidate
        FROM delivery_target_rollup
    ) d
    LEFT JOIN order_group_rollup o
        ON d.partner_site_name = o.partner_site_name
       AND d.partner_name = o.partner_name
       AND d.loading_type_label = o.loading_type_label
       AND d.order_placement_type_candidate = o.order_placement_type_candidate
    LEFT JOIN delivery_intent_group_rollup i
        ON d.partner_site_name = i.partner_site_name
       AND d.partner_name = i.partner_name
       AND d.loading_type_label = i.loading_type_label
       AND d.order_placement_type_candidate = i.order_placement_type_candidate
)
,
grouped AS (
    SELECT
        partner_site_name,
        partner_name,
        loading_type_label,
        order_placement_type_candidate,

        COUNT(DISTINCT delivery_id) AS delivered_rows,
        COUNT(DISTINCT order_id) AS order_count,
        COUNT(DISTINCT delivery_intent_id) AS delivery_intent_count,
        COUNT(DISTINCT mission_id) AS mission_count,

        COUNT(*) AS expected_delivered_step_rows,
        COUNT_IF(timestamp_status IN ('valid', 'valid_early_or_late')) AS computed_actual_step_rows,
        COUNT_IF(timestamp_status = 'missing_event_mapping') AS missing_event_mapping_rows,
        COUNT_IF(timestamp_status = 'missing_timestamp') AS missing_timestamp_rows,
        COUNT_IF(timestamp_status = 'invalid_event_order') AS invalid_event_order_rows,
        COUNT_IF(include_in_target_overrun) AS target_eligible_step_rows,
        COUNT_IF(target_status = 'target_computable') AS target_computable_step_rows,
        100.0
            * COUNT_IF(target_status = 'target_computable')
            / NULLIF(COUNT_IF(include_in_target_overrun), 0)
            AS target_computation_rate_pct,

        SUM(COALESCE(step_target_overrun_minutes, 0)) AS known_target_overrun_minutes,
        SUM(COALESCE(high_confidence_step_target_overrun_minutes, 0))
            AS high_confidence_known_target_overrun_minutes,

        SUM(IFF(comparability_group = 'upstream_ordering', COALESCE(step_target_overrun_minutes, 0), 0))
            AS upstream_ordering_target_overrun_minutes,
        SUM(IFF(comparability_group = 'manual_ordering', COALESCE(step_target_overrun_minutes, 0), 0))
            AS manual_ordering_target_overrun_minutes,
        SUM(IFF(comparability_group = 'partner_prep', COALESCE(step_target_overrun_minutes, 0), 0))
            AS partner_prep_target_overrun_minutes,
        SUM(IFF(comparability_group = 'runner_arrival', COALESCE(step_target_overrun_minutes, 0), 0))
            AS runner_arrival_target_overrun_minutes,
        SUM(IFF(comparability_group = 'pickup_handoff', COALESCE(step_target_overrun_minutes, 0), 0))
            AS pickup_handoff_target_overrun_minutes,
        SUM(IFF(comparability_group = 'loading_readiness', COALESCE(step_target_overrun_minutes, 0), 0))
            AS loading_readiness_target_overrun_minutes,
        SUM(IFF(comparability_group = 'loading_execution', COALESCE(step_target_overrun_minutes, 0), 0))
            AS loading_execution_target_overrun_minutes,
        SUM(IFF(comparability_group = 'flight_release', COALESCE(step_target_overrun_minutes, 0), 0))
            AS flight_release_target_overrun_minutes,
        SUM(IFF(comparability_group = 'delivery_flight', COALESCE(step_target_overrun_minutes, 0), 0))
            AS delivery_flight_target_overrun_minutes
    FROM delivered_ledger
    GROUP BY 1, 2, 3, 4
)
SELECT
    grouped.*,
    known_target_overrun_minutes / NULLIF(delivered_rows, 0)
        AS known_target_overrun_minutes_per_delivered_row,
    high_confidence_known_target_overrun_minutes / NULLIF(delivered_rows, 0)
        AS high_confidence_target_overrun_minutes_per_delivered_row,
    group_delivery_rollup.order_level_max_workflow_overrun_minutes,
    group_delivery_rollup.delivery_intent_level_max_workflow_overrun_minutes,
    known_target_overrun_minutes
        - COALESCE(group_delivery_rollup.order_level_max_workflow_overrun_minutes, 0)
        AS delivery_vs_order_workflow_overrun_delta_minutes,
    CASE
        WHEN GREATEST(
            upstream_ordering_target_overrun_minutes,
            manual_ordering_target_overrun_minutes,
            partner_prep_target_overrun_minutes,
            runner_arrival_target_overrun_minutes,
            pickup_handoff_target_overrun_minutes,
            loading_readiness_target_overrun_minutes,
            loading_execution_target_overrun_minutes,
            flight_release_target_overrun_minutes,
            delivery_flight_target_overrun_minutes
        ) = 0
            THEN 'No known target overrun'
        WHEN partner_prep_target_overrun_minutes = GREATEST(
            upstream_ordering_target_overrun_minutes,
            manual_ordering_target_overrun_minutes,
            partner_prep_target_overrun_minutes,
            runner_arrival_target_overrun_minutes,
            pickup_handoff_target_overrun_minutes,
            loading_readiness_target_overrun_minutes,
            loading_execution_target_overrun_minutes,
            flight_release_target_overrun_minutes,
            delivery_flight_target_overrun_minutes
        )
            THEN 'Partner prep'
        WHEN runner_arrival_target_overrun_minutes = GREATEST(
            upstream_ordering_target_overrun_minutes,
            manual_ordering_target_overrun_minutes,
            partner_prep_target_overrun_minutes,
            runner_arrival_target_overrun_minutes,
            pickup_handoff_target_overrun_minutes,
            loading_readiness_target_overrun_minutes,
            loading_execution_target_overrun_minutes,
            flight_release_target_overrun_minutes,
            delivery_flight_target_overrun_minutes
        )
            THEN 'Runner arrival'
        WHEN loading_execution_target_overrun_minutes = GREATEST(
            upstream_ordering_target_overrun_minutes,
            manual_ordering_target_overrun_minutes,
            partner_prep_target_overrun_minutes,
            runner_arrival_target_overrun_minutes,
            pickup_handoff_target_overrun_minutes,
            loading_readiness_target_overrun_minutes,
            loading_execution_target_overrun_minutes,
            flight_release_target_overrun_minutes,
            delivery_flight_target_overrun_minutes
        )
            THEN 'Loading execution'
        WHEN flight_release_target_overrun_minutes = GREATEST(
            upstream_ordering_target_overrun_minutes,
            manual_ordering_target_overrun_minutes,
            partner_prep_target_overrun_minutes,
            runner_arrival_target_overrun_minutes,
            pickup_handoff_target_overrun_minutes,
            loading_readiness_target_overrun_minutes,
            loading_execution_target_overrun_minutes,
            flight_release_target_overrun_minutes,
            delivery_flight_target_overrun_minutes
        )
            THEN 'Flight release'
        WHEN pickup_handoff_target_overrun_minutes = GREATEST(
            upstream_ordering_target_overrun_minutes,
            manual_ordering_target_overrun_minutes,
            partner_prep_target_overrun_minutes,
            runner_arrival_target_overrun_minutes,
            pickup_handoff_target_overrun_minutes,
            loading_readiness_target_overrun_minutes,
            loading_execution_target_overrun_minutes,
            flight_release_target_overrun_minutes,
            delivery_flight_target_overrun_minutes
        )
            THEN 'Pickup handoff'
        WHEN manual_ordering_target_overrun_minutes = GREATEST(
            upstream_ordering_target_overrun_minutes,
            manual_ordering_target_overrun_minutes,
            partner_prep_target_overrun_minutes,
            runner_arrival_target_overrun_minutes,
            pickup_handoff_target_overrun_minutes,
            loading_readiness_target_overrun_minutes,
            loading_execution_target_overrun_minutes,
            flight_release_target_overrun_minutes,
            delivery_flight_target_overrun_minutes
        )
            THEN 'Manual ordering'
        WHEN loading_readiness_target_overrun_minutes = GREATEST(
            upstream_ordering_target_overrun_minutes,
            manual_ordering_target_overrun_minutes,
            partner_prep_target_overrun_minutes,
            runner_arrival_target_overrun_minutes,
            pickup_handoff_target_overrun_minutes,
            loading_readiness_target_overrun_minutes,
            loading_execution_target_overrun_minutes,
            flight_release_target_overrun_minutes,
            delivery_flight_target_overrun_minutes
        )
            THEN 'Loading readiness'
        WHEN upstream_ordering_target_overrun_minutes = GREATEST(
            upstream_ordering_target_overrun_minutes,
            manual_ordering_target_overrun_minutes,
            partner_prep_target_overrun_minutes,
            runner_arrival_target_overrun_minutes,
            pickup_handoff_target_overrun_minutes,
            loading_readiness_target_overrun_minutes,
            loading_execution_target_overrun_minutes,
            flight_release_target_overrun_minutes,
            delivery_flight_target_overrun_minutes
        )
            THEN 'Upstream ordering'
        ELSE 'Delivery flight'
    END AS dominant_target_overrun_segment
FROM grouped
LEFT JOIN group_delivery_rollup
    ON grouped.partner_site_name = group_delivery_rollup.partner_site_name
   AND grouped.partner_name = group_delivery_rollup.partner_name
   AND grouped.loading_type_label = group_delivery_rollup.loading_type_label
   AND grouped.order_placement_type_candidate = group_delivery_rollup.order_placement_type_candidate;

CREATE OR REPLACE TEMPORARY VIEW p2_workflow_step_timing_audit AS
SELECT
    workflow_path,
    order_placement_path AS order_placement_type_candidate,
    loading_type_label,
    is_partner_loading_process,
    COUNT(*) AS modeled_step_count,
    COUNT_IF(source_confidence = 'missing_source') AS missing_source_step_count,
    COUNT_IF(source_confidence ILIKE '%low%' OR source_confidence ILIKE '%fallback%')
        AS low_confidence_or_fallback_step_count,
    COUNT_IF(include_in_target_overrun) AS target_overrun_step_count,
    LISTAGG(
        LPAD(step_sequence::VARCHAR, 3, '0') || ':' || step_key,
        ' -> '
    ) WITHIN GROUP (ORDER BY step_sequence, step_key) AS modeled_step_sequence
FROM p2_workflow_step_definitions
GROUP BY 1, 2, 3, 4;
