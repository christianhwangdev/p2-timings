-- Actual duration layer.
--
-- Durations are only populated when both endpoints exist and the end is not
-- before the start. Invalid or missing segments are left null and explained by
-- flags in 03_segment_quality_flags.sql.

CREATE OR REPLACE TEMPORARY VIEW p2_step_timing_delivery_segments AS
SELECT
    b.*,

    CASE
        WHEN b.time_order_created_local IS NOT NULL
         AND b.time_order_placing_started_local IS NOT NULL
         AND b.time_order_placing_started_local >= b.time_order_created_local
            THEN DATEDIFF('second', b.time_order_created_local, b.time_order_placing_started_local) / 60.0
    END AS order_created_to_order_placing_started_minutes,

    -- Candidate manual order-placement segment. This should not be renamed to
    -- official Human API delay until the production classification is approved.
    CASE
        WHEN b.time_order_placing_started_local IS NOT NULL
         AND b.time_order_placing_completed_local IS NOT NULL
         AND b.time_order_placing_completed_local >= b.time_order_placing_started_local
            THEN DATEDIFF('second', b.time_order_placing_started_local, b.time_order_placing_completed_local) / 60.0
    END AS manual_order_placement_minutes,

    CASE
        WHEN b.time_order_created_local IS NOT NULL
         AND b.time_prep_completed_local IS NOT NULL
         AND b.time_prep_completed_local >= b.time_order_created_local
            THEN DATEDIFF('second', b.time_order_created_local, b.time_prep_completed_local) / 60.0
    END AS order_to_prep_completed_minutes,

    CASE
        WHEN b.time_partner_pickup_started_local IS NOT NULL
         AND b.time_partner_pickup_arrived_local IS NOT NULL
         AND b.time_partner_pickup_arrived_local >= b.time_partner_pickup_started_local
            THEN DATEDIFF('second', b.time_partner_pickup_started_local, b.time_partner_pickup_arrived_local) / 60.0
    END AS partner_pickup_started_to_arrived_minutes,

    CASE
        WHEN b.time_partner_pickup_arrived_local IS NOT NULL
         AND b.time_partner_pickup_completed_local IS NOT NULL
         AND b.time_partner_pickup_completed_local >= b.time_partner_pickup_arrived_local
            THEN DATEDIFF('second', b.time_partner_pickup_arrived_local, b.time_partner_pickup_completed_local) / 60.0
    END AS partner_pickup_arrived_to_completed_minutes,

    CASE
        WHEN b.time_ready_to_load_candidate_local IS NOT NULL
         AND b.time_load_started_local IS NOT NULL
         AND b.time_load_started_local >= b.time_ready_to_load_candidate_local
            THEN DATEDIFF('second', b.time_ready_to_load_candidate_local, b.time_load_started_local) / 60.0
    END AS ready_to_load_to_load_started_minutes,

    CASE
        WHEN b.time_ready_to_load_candidate_local IS NOT NULL
         AND b.time_load_completed_local IS NOT NULL
         AND b.time_load_completed_local >= b.time_ready_to_load_candidate_local
            THEN DATEDIFF('second', b.time_ready_to_load_candidate_local, b.time_load_completed_local) / 60.0
    END AS ready_to_load_to_load_completed_minutes,

    CASE
        WHEN b.time_load_started_local IS NOT NULL
         AND b.time_load_completed_local IS NOT NULL
         AND b.time_load_completed_local >= b.time_load_started_local
            THEN DATEDIFF('second', b.time_load_started_local, b.time_load_completed_local) / 60.0
    END AS load_started_to_completed_minutes,

    -- Only applicable to Zipping Point and Kiosk/Portal in v1. Drone Loading
    -- can validly overlap load/preflight, so this segment is not computed there.
    CASE
        WHEN b.loading_type_label IN ('ZIPPING_POINT', 'KIOSK_PORTAL')
         AND b.time_load_completed_local IS NOT NULL
         AND b.time_began_preflight_local IS NOT NULL
         AND b.time_began_preflight_local >= b.time_load_completed_local
            THEN DATEDIFF('second', b.time_load_completed_local, b.time_began_preflight_local) / 60.0
    END AS load_completed_to_preflight_minutes,

    CASE
        WHEN b.time_began_preflight_local IS NOT NULL
         AND b.time_launched_local IS NOT NULL
         AND b.time_launched_local >= b.time_began_preflight_local
            THEN DATEDIFF('second', b.time_began_preflight_local, b.time_launched_local) / 60.0
    END AS preflight_to_launch_minutes,

    CASE
        WHEN b.time_launched_local IS NOT NULL
         AND b.time_delivery_attempted_local IS NOT NULL
         AND b.time_delivery_attempted_local >= b.time_launched_local
            THEN DATEDIFF('second', b.time_launched_local, b.time_delivery_attempted_local) / 60.0
    END AS launch_to_attempted_minutes,

    CASE
        WHEN b.time_order_created_local IS NOT NULL
         AND b.time_delivered_local IS NOT NULL
         AND b.time_delivered_local >= b.time_order_created_local
            THEN DATEDIFF('second', b.time_order_created_local, b.time_delivered_local) / 60.0
    END AS order_to_delivered_minutes,

    -- Actual-vs-estimated deadline gaps. Positive values mean the actual
    -- endpoint happened after the estimated endpoint and negative values mean it
    -- happened before. These are diagnostic context, not the official mart
    -- ETA-loss fields.
    CASE
        WHEN b.time_estimated_partner_prep_end_local IS NOT NULL
         AND b.time_prep_completed_local IS NOT NULL
            THEN DATEDIFF('second', b.time_estimated_partner_prep_end_local, b.time_prep_completed_local) / 60.0
    END AS prep_completed_after_estimated_partner_prep_end_minutes,

    CASE
        WHEN b.time_prep_deadline_local IS NOT NULL
         AND b.time_prep_completed_local IS NOT NULL
            THEN DATEDIFF('second', b.time_prep_deadline_local, b.time_prep_completed_local) / 60.0
    END AS prep_completed_after_prep_deadline_minutes,

    CASE
        WHEN b.time_estimated_pick_end_local IS NOT NULL
         AND b.time_partner_pickup_completed_local IS NOT NULL
            THEN DATEDIFF('second', b.time_estimated_pick_end_local, b.time_partner_pickup_completed_local) / 60.0
    END AS pickup_completed_after_estimated_pick_end_minutes,

    CASE
        WHEN b.time_estimated_load_start_local IS NOT NULL
         AND b.time_load_started_local IS NOT NULL
            THEN DATEDIFF('second', b.time_estimated_load_start_local, b.time_load_started_local) / 60.0
    END AS load_started_after_estimated_load_start_minutes,

    CASE
        WHEN b.time_estimated_load_end_local IS NOT NULL
         AND b.time_load_completed_local IS NOT NULL
            THEN DATEDIFF('second', b.time_estimated_load_end_local, b.time_load_completed_local) / 60.0
    END AS load_completed_after_estimated_load_end_minutes,

    CASE
        WHEN b.time_estimated_flight_start_local IS NOT NULL
         AND b.time_launched_local IS NOT NULL
            THEN DATEDIFF('second', b.time_estimated_flight_start_local, b.time_launched_local) / 60.0
    END AS launch_after_estimated_flight_start_minutes,

    CASE
        WHEN b.time_estimated_flight_end_local IS NOT NULL
         AND b.time_delivery_attempted_local IS NOT NULL
            THEN DATEDIFF('second', b.time_estimated_flight_end_local, b.time_delivery_attempted_local) / 60.0
    END AS delivery_attempted_after_estimated_flight_end_minutes,

    CASE
        WHEN b.time_delivery_eta_end_local IS NOT NULL
         AND b.time_delivered_local IS NOT NULL
            THEN DATEDIFF('second', b.time_delivery_eta_end_local, b.time_delivered_local) / 60.0
    END AS delivered_after_delivery_eta_end_minutes
FROM p2_step_timing_base_deliveries b;
