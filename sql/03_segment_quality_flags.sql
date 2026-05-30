-- Segment and workflow quality flags.
--
-- Flags are deliberately explicit so analysts can inspect missing, invalid,
-- and workflow-inapplicable segments rather than silently filtering them away.

CREATE OR REPLACE TEMPORARY VIEW p2_step_timing_segment_quality_flags AS
SELECT
    s.*,

    COALESCE(UPPER(s.delivery_status) = 'DELIVERED', FALSE) AS is_delivered,
    COALESCE(UPPER(s.delivery_status) = 'FAILED', FALSE) AS is_failed,
    COALESCE(UPPER(s.delivery_status) = 'CANCELLED', FALSE) AS is_cancelled,

    s.order_id_row_count_in_base > 1 AS has_duplicate_order_id,
    s.delivery_intent_id_row_count_in_base > 1 AS has_duplicate_delivery_intent_id,
    s.delivery_id_row_count_in_base > 1 AS has_duplicate_delivery_id,
    s.mission_id_row_count_in_base > 1 AS has_duplicate_mission_id,

    (
        s.time_order_placing_started_local IS NOT NULL
        OR s.time_order_placing_completed_local IS NOT NULL
    ) AS has_manual_order_placement_candidate,

    s.time_ready_to_load_candidate_local IS NOT NULL AS has_ready_to_load_candidate,
    COALESCE(s.loading_type_label = 'DRONE_LOADING', FALSE) AS is_drone_loading_overlap_model,
    COALESCE(s.loading_type_label IN ('ZIPPING_POINT', 'KIOSK_PORTAL'), FALSE) AS is_zipping_point_or_kiosk_preflight_model,

    (
        s.time_order_created_local IS NOT NULL
        AND s.time_order_placing_started_local IS NOT NULL
        AND s.time_order_placing_started_local >= s.time_order_created_local
    ) AS has_valid_order_to_order_placing_started,

    (
        s.time_order_placing_started_local IS NOT NULL
        AND s.time_order_placing_completed_local IS NOT NULL
        AND s.time_order_placing_completed_local >= s.time_order_placing_started_local
    ) AS has_valid_manual_order_placement,

    (
        s.time_order_created_local IS NOT NULL
        AND s.time_prep_completed_local IS NOT NULL
        AND s.time_prep_completed_local >= s.time_order_created_local
    ) AS has_valid_order_to_prep,

    (
        s.time_partner_pickup_started_local IS NOT NULL
        AND s.time_partner_pickup_arrived_local IS NOT NULL
        AND s.time_partner_pickup_arrived_local >= s.time_partner_pickup_started_local
    ) AS has_valid_pickup_started_to_arrived,

    (
        s.time_partner_pickup_arrived_local IS NOT NULL
        AND s.time_partner_pickup_completed_local IS NOT NULL
        AND s.time_partner_pickup_completed_local >= s.time_partner_pickup_arrived_local
    ) AS has_valid_pickup_arrived_to_completed,

    (
        s.time_ready_to_load_candidate_local IS NOT NULL
        AND s.time_load_started_local IS NOT NULL
        AND s.time_load_started_local >= s.time_ready_to_load_candidate_local
    ) AS has_valid_ready_to_load_to_load_started,

    (
        s.time_ready_to_load_candidate_local IS NOT NULL
        AND s.time_load_completed_local IS NOT NULL
        AND s.time_load_completed_local >= s.time_ready_to_load_candidate_local
    ) AS has_valid_ready_to_load_to_load_completed,

    (
        s.time_load_started_local IS NOT NULL
        AND s.time_load_completed_local IS NOT NULL
        AND s.time_load_completed_local >= s.time_load_started_local
    ) AS has_valid_load_started_to_completed,

    (
        COALESCE(s.loading_type_label IN ('ZIPPING_POINT', 'KIOSK_PORTAL'), FALSE)
        AND s.time_load_completed_local IS NOT NULL
        AND s.time_began_preflight_local IS NOT NULL
        AND s.time_began_preflight_local >= s.time_load_completed_local
    ) AS has_valid_load_completed_to_preflight,

    (
        s.time_began_preflight_local IS NOT NULL
        AND s.time_launched_local IS NOT NULL
        AND s.time_launched_local >= s.time_began_preflight_local
    ) AS has_valid_preflight_to_launch,

    (
        s.time_launched_local IS NOT NULL
        AND s.time_delivery_attempted_local IS NOT NULL
        AND s.time_delivery_attempted_local >= s.time_launched_local
    ) AS has_valid_launch_to_attempted,

    (
        s.time_order_created_local IS NOT NULL
        AND s.time_delivered_local IS NOT NULL
        AND s.time_delivered_local >= s.time_order_created_local
    ) AS has_valid_order_to_delivered
FROM p2_step_timing_delivery_segments s;
