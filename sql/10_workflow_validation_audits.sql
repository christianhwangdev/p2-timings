-- Validation guardrails for workflow fixed-target overrun.
--
-- These views help determine whether target-overrun totals are being inflated
-- by overlapping included steps and expose examples where pickup handoff event
-- ordering is invalid under the current timestamp mapping.

CREATE OR REPLACE TEMPORARY VIEW p2_workflow_step_timing_overlap_audit AS
WITH included_steps AS (
    SELECT
        delivery_id,
        order_id,
        delivery_intent_id,
        partner_site_name,
        loading_type_label,
        order_placement_type_candidate,
        step_sequence,
        step_key,
        step_label,
        source_confidence,
        start_timestamp_local,
        end_timestamp_local,
        (
            source_confidence <> 'missing_source'
            AND source_confidence NOT ILIKE '%low%'
            AND source_confidence NOT ILIKE '%fallback%'
        ) AS high_confidence_flag
    FROM p2_workflow_step_timing_ledger
    WHERE is_delivered
      AND include_in_target_overrun
      AND target_status = 'target_computable'
      AND start_timestamp_local IS NOT NULL
      AND end_timestamp_local IS NOT NULL
      AND start_timestamp_local < end_timestamp_local
)
SELECT
    a.delivery_id,
    a.order_id,
    a.delivery_intent_id,
    a.partner_site_name,
    a.loading_type_label,
    a.order_placement_type_candidate,

    a.step_key AS step_key_a,
    a.step_label AS step_label_a,
    a.source_confidence AS source_confidence_a,
    a.start_timestamp_local AS start_ts_a,
    a.end_timestamp_local AS end_ts_a,

    b.step_key AS step_key_b,
    b.step_label AS step_label_b,
    b.source_confidence AS source_confidence_b,
    b.start_timestamp_local AS start_ts_b,
    b.end_timestamp_local AS end_ts_b,

    DATEDIFF(
        'second',
        GREATEST(a.start_timestamp_local, b.start_timestamp_local),
        LEAST(a.end_timestamp_local, b.end_timestamp_local)
    ) / 60.0 AS overlap_minutes,
    (a.high_confidence_flag AND b.high_confidence_flag) AS both_high_confidence_flag
FROM included_steps a
JOIN included_steps b
    ON a.delivery_id = b.delivery_id
   AND (
        a.step_sequence < b.step_sequence
        OR (
            a.step_sequence = b.step_sequence
            AND a.step_key < b.step_key
        )
   )
WHERE a.start_timestamp_local < b.end_timestamp_local
  AND b.start_timestamp_local < a.end_timestamp_local;

CREATE OR REPLACE TEMPORARY VIEW p2_workflow_step_timing_overlap_group_rollup AS
SELECT
    partner_site_name,
    loading_type_label,
    order_placement_type_candidate,
    COUNT(*) AS overlap_pair_count,
    SUM(overlap_minutes) AS total_overlap_minutes,
    SUM(IFF(both_high_confidence_flag, overlap_minutes, 0)) AS high_confidence_overlap_minutes
FROM p2_workflow_step_timing_overlap_audit
GROUP BY 1, 2, 3;

CREATE OR REPLACE TEMPORARY VIEW p2_workflow_invalid_event_order_examples AS
SELECT
    ROW_NUMBER() OVER (
        ORDER BY ABS(actual_minutes) DESC, partner_site_name, delivery_id
    ) AS invalid_event_order_rank,
    delivery_id,
    order_id,
    delivery_intent_id,
    mission_id,
    partner_site_name,
    partner_name,
    loading_type_label,
    order_placement_type_candidate,
    step_key,
    step_label,
    source_confidence,
    timestamp_status,
    target_status,
    start_event_name,
    end_event_name,
    start_timestamp_local,
    end_timestamp_local,
    actual_minutes,
    target_minutes,
    time_order_created_local,
    time_prep_completed_local,
    time_partner_pickup_started_local,
    time_partner_pickup_arrived_local,
    time_partner_pickup_completed_local,
    time_ready_to_load_candidate_local,
    time_load_started_local,
    time_load_completed_local
FROM p2_workflow_step_timing_ledger
WHERE comparability_group = 'pickup_handoff'
  AND timestamp_status = 'invalid_event_order';
