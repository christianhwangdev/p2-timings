-- Slide-aligned workflow-specific fixed-target step definitions.
--
-- This layer is intentionally separate from the mart ETA-loss model. It
-- represents the manager timing-diagram lens: did a workflow-specific step
-- exceed a fixed/configured target, and is the mapping trustworthy enough to
-- compare?
--
-- Workflow paths match the timing-target slides:
-- - Integrated w/ Runner
-- - Human API w/ Runner
-- - Tablet + Runner
-- - Human API + Partner Loading
-- - Tablet + Partner Loading

CREATE OR REPLACE TEMPORARY VIEW p2_workflow_step_definitions AS
WITH workflow_loading_paths AS (
    SELECT
        column1::VARCHAR AS workflow_path,
        column2::VARCHAR AS order_placement_path,
        column3::VARCHAR AS loading_type_label,
        column4::BOOLEAN AS is_partner_loading_process
    FROM VALUES
        ('Integrated w/ Runner', 'Integration', 'KIOSK_PORTAL', FALSE),
        ('Integrated w/ Runner', 'Integration', 'ZIPPING_POINT', FALSE),
        ('Integrated w/ Runner', 'Integration', 'DRONE_LOADING', FALSE),
        ('Human API w/ Runner', 'Human API / Manual', 'KIOSK_PORTAL', FALSE),
        ('Human API w/ Runner', 'Human API / Manual', 'ZIPPING_POINT', FALSE),
        ('Human API w/ Runner', 'Human API / Manual', 'DRONE_LOADING', FALSE),
        ('Tablet + Runner', 'Tablet', 'KIOSK_PORTAL', FALSE),
        ('Tablet + Runner', 'Tablet', 'ZIPPING_POINT', FALSE),
        ('Tablet + Runner', 'Tablet', 'DRONE_LOADING', FALSE),
        ('Human API + Partner Loading', 'Human API / Manual', 'ZIPPING_POINT', TRUE),
        ('Human API + Partner Loading', 'Human API / Manual', 'DRONE_LOADING', TRUE),
        ('Tablet + Partner Loading', 'Tablet', 'ZIPPING_POINT', TRUE),
        ('Tablet + Partner Loading', 'Tablet', 'DRONE_LOADING', TRUE)
)
,
order_path_steps AS (
    SELECT
        v.step_sequence::NUMBER AS step_sequence,
        w.workflow_path,
        w.order_placement_path,
        w.loading_type_label,
        w.is_partner_loading_process,
        v.step_key::VARCHAR AS step_key,
        v.step_label::VARCHAR AS step_label,
        v.comparability_group::VARCHAR AS comparability_group,
        v.start_event_name::VARCHAR AS start_event_name,
        v.end_event_name::VARCHAR AS end_event_name,
        v.target_minutes_default::FLOAT AS target_minutes_default,
        v.target_type::VARCHAR AS target_type,
        v.include_in_target_overrun::BOOLEAN AS include_in_target_overrun,
        v.source_confidence::VARCHAR AS source_confidence,
        v.notes::VARCHAR AS notes
    FROM workflow_loading_paths w
    JOIN (
        SELECT *
        FROM VALUES
            (
                'Integrated w/ Runner',
                10,
                'integrated_click_to_order_sent_to_partner',
                'Click to order sent to partner',
                'upstream_ordering',
                'time_order_created_local',
                'unmapped_order_sent_to_partner_local',
                NULL,
                'tbd_target',
                FALSE,
                'missing_source',
                'Order-sent timestamp is not mapped yet. Keep visible but exclude from target overrun.'
            ),
            (
                'Integrated w/ Runner',
                20,
                'integrated_order_sent_to_partner_to_partner_prep_complete',
                'Order sent to partner to partner prep complete',
                'partner_prep',
                'time_order_created_local',
                'time_prep_completed_local',
                NULL,
                'vendor_dependent_partner_prep_config',
                TRUE,
                'medium_candidate',
                'Slide step is order-sent to prep complete. Temporary fallback uses order created until the true order-sent timestamp is mapped.'
            ),
            (
                'Human API w/ Runner',
                10,
                'human_runner_click_to_order_claimed_by_cx',
                'Click to order claimed by CX',
                'upstream_ordering',
                'time_order_created_local',
                'time_order_placing_started_local',
                NULL,
                'tbd_target',
                FALSE,
                'medium_candidate',
                'Uses order placing started as the current candidate for CX claim.'
            ),
            (
                'Human API w/ Runner',
                20,
                'human_runner_order_claimed_by_cx_to_order_placed_by_cx',
                'Order claimed by CX to order placed by CX',
                'manual_ordering',
                'time_order_placing_started_local',
                'time_order_placing_completed_local',
                4.0,
                'fixed_minutes',
                TRUE,
                'high_candidate',
                'Manager timing diagram fixed target for Human API order placement.'
            ),
            (
                'Human API w/ Runner',
                30,
                'human_runner_order_placed_by_cx_to_partner_prep_complete',
                'Order placed by CX to partner prep complete',
                'partner_prep',
                'time_order_placing_completed_local',
                'time_prep_completed_local',
                NULL,
                'vendor_dependent_partner_prep_config',
                TRUE,
                'medium_candidate',
                'Uses partner prep configured target after Human API order placement completes.'
            ),
            (
                'Human API + Partner Loading',
                10,
                'human_partner_loading_click_to_order_received_by_customer_support',
                'Click to order received by customer support',
                'upstream_ordering',
                'time_order_created_local',
                'time_order_placing_started_local',
                NULL,
                'tbd_target',
                FALSE,
                'medium_candidate',
                'Uses order placing started as the current candidate for customer-support receipt.'
            ),
            (
                'Human API + Partner Loading',
                20,
                'human_partner_loading_order_received_by_cx_to_order_placed',
                'Order received by CX to order placed (Human API)',
                'manual_ordering',
                'time_order_placing_started_local',
                'time_order_placing_completed_local',
                4.0,
                'fixed_minutes',
                TRUE,
                'high_candidate',
                'Manager timing diagram fixed target for Human API order placement.'
            ),
            (
                'Human API + Partner Loading',
                30,
                'human_partner_loading_order_placed_to_vendor_prep_complete',
                'Order placed (Human API) to vendor prep complete',
                'partner_prep',
                'time_order_placing_completed_local',
                'time_prep_completed_local',
                NULL,
                'vendor_dependent_partner_prep_config',
                TRUE,
                'medium_candidate',
                'Uses partner prep configured target after Human API order placement completes.'
            ),
            (
                'Tablet + Runner',
                10,
                'tablet_runner_click_to_order_sent_to_partner',
                'Click to order sent to partner',
                'upstream_ordering',
                'time_order_created_local',
                'unmapped_order_sent_to_partner_local',
                NULL,
                'tbd_target',
                FALSE,
                'missing_source',
                'Tablet order-sent source is not mapped yet.'
            ),
            (
                'Tablet + Runner',
                20,
                'tablet_runner_order_sent_to_order_ack_by_partner',
                'Order sent to partner to order acknowledged by partner',
                'upstream_ordering',
                'unmapped_order_sent_to_partner_local',
                'unmapped_tablet_order_ack_local',
                NULL,
                'tbd_target',
                FALSE,
                'missing_source',
                'Tablet acknowledgement source is not mapped yet. Slide target split is vendor-dependent but not mapped, so this step stays TBD to avoid double-counting partner prep config.'
            ),
            (
                'Tablet + Runner',
                30,
                'tablet_runner_order_ack_by_partner_to_partner_prep_complete',
                'Order acknowledged by partner to partner prep complete',
                'partner_prep',
                'unmapped_tablet_order_ack_local',
                'time_prep_completed_local',
                NULL,
                'vendor_dependent_partner_prep_config',
                TRUE,
                'missing_source',
                'Tablet acknowledgement timestamp is not mapped yet. Target uses partner prep config for the ideal path, but actual cannot be computed.'
            ),
            (
                'Tablet + Partner Loading',
                10,
                'tablet_partner_loading_click_to_order_received_by_partner',
                'Click to order received by partner',
                'upstream_ordering',
                'time_order_created_local',
                'unmapped_order_received_by_partner_local',
                NULL,
                'tbd_target',
                FALSE,
                'missing_source',
                'Tablet partner-received source is not mapped yet.'
            ),
            (
                'Tablet + Partner Loading',
                20,
                'tablet_partner_loading_order_received_by_partner_to_order_ack',
                'Order received by partner to order acknowledged by partner',
                'upstream_ordering',
                'unmapped_order_received_by_partner_local',
                'unmapped_tablet_order_ack_local',
                NULL,
                'tbd_target',
                FALSE,
                'missing_source',
                'Tablet acknowledgement source is not mapped yet. Slide target split is vendor-dependent but not mapped, so this step stays TBD to avoid double-counting partner prep config.'
            ),
            (
                'Tablet + Partner Loading',
                30,
                'tablet_partner_loading_order_ack_by_partner_to_vendor_prep_complete',
                'Order acknowledged by partner to vendor prep complete',
                'partner_prep',
                'unmapped_tablet_order_ack_local',
                'time_prep_completed_local',
                NULL,
                'vendor_dependent_partner_prep_config',
                TRUE,
                'missing_source',
                'Tablet acknowledgement timestamp is not mapped yet. Target uses partner prep config for the ideal path, but actual cannot be computed.'
            )
    ) AS v(
        workflow_path,
        step_sequence,
        step_key,
        step_label,
        comparability_group,
        start_event_name,
        end_event_name,
        target_minutes_default,
        target_type,
        include_in_target_overrun,
        source_confidence,
        notes
    )
        ON w.workflow_path = v.workflow_path
)
,
runner_steps AS (
    SELECT
        v.step_sequence::NUMBER AS step_sequence,
        w.workflow_path,
        w.order_placement_path,
        w.loading_type_label,
        w.is_partner_loading_process,
        v.step_key::VARCHAR AS step_key,
        v.step_label::VARCHAR AS step_label,
        v.comparability_group::VARCHAR AS comparability_group,
        v.start_event_name::VARCHAR AS start_event_name,
        v.end_event_name::VARCHAR AS end_event_name,
        v.target_minutes_default::FLOAT AS target_minutes_default,
        v.target_type::VARCHAR AS target_type,
        v.include_in_target_overrun::BOOLEAN AS include_in_target_overrun,
        v.source_confidence::VARCHAR AS source_confidence,
        v.notes::VARCHAR AS notes
    FROM workflow_loading_paths w
    JOIN (
        SELECT *
        FROM VALUES
            (
                'Integrated w/ Runner',
                40,
                'integrated_partner_prep_complete_to_runner_on_site',
                'Partner prep complete to runner on site',
                'runner_arrival',
                'time_prep_completed_local',
                'time_partner_pickup_arrived_local',
                0.0,
                'fixed_minutes',
                TRUE,
                'high_candidate',
                'Negative duration means the runner was already on site. Clamp actual to zero for overrun.'
            ),
            (
                'Integrated w/ Runner',
                50,
                'integrated_max_runner_on_site_prep_complete_to_runner_pickup_complete',
                'Max (runner on site, prep complete) to runner pickup complete',
                'pickup_handoff',
                'max_prep_completed_pickup_arrived',
                'time_partner_pickup_completed_local',
                1.0,
                'fixed_minutes',
                TRUE,
                'high_candidate',
                'Starts only after both prep is complete and the runner is on site, matching the integrated runner slide.'
            ),
            (
                'Human API w/ Runner',
                40,
                'human_runner_partner_prep_complete_to_runner_on_site',
                'Partner prep complete to runner on site',
                'runner_arrival',
                'time_prep_completed_local',
                'time_partner_pickup_arrived_local',
                0.0,
                'fixed_minutes',
                TRUE,
                'high_candidate',
                'Negative duration means the runner was already on site. Clamp actual to zero for overrun.'
            ),
            (
                'Human API w/ Runner',
                50,
                'human_runner_runner_on_site_to_runner_pickup_complete',
                'Runner on site to runner pickup complete',
                'pickup_handoff',
                'time_partner_pickup_arrived_local',
                'time_partner_pickup_completed_local',
                1.0,
                'fixed_minutes',
                TRUE,
                'high_candidate',
                'Matches the Human API with Runner timing-target slide.'
            ),
            (
                'Tablet + Runner',
                40,
                'tablet_runner_partner_prep_complete_to_runner_on_site',
                'Partner prep complete to runner on site',
                'runner_arrival',
                'time_prep_completed_local',
                'time_partner_pickup_arrived_local',
                0.0,
                'fixed_minutes',
                TRUE,
                'high_candidate',
                'Negative duration means the runner was already on site. Clamp actual to zero for overrun.'
            ),
            (
                'Tablet + Runner',
                50,
                'tablet_runner_runner_on_site_to_runner_pickup_complete',
                'Runner on site to runner pickup complete',
                'pickup_handoff',
                'time_partner_pickup_arrived_local',
                'time_partner_pickup_completed_local',
                1.0,
                'fixed_minutes',
                TRUE,
                'high_candidate',
                'Matches the Tablet with Runner timing-target slide.'
            )
    ) AS v(
        workflow_path,
        step_sequence,
        step_key,
        step_label,
        comparability_group,
        start_event_name,
        end_event_name,
        target_minutes_default,
        target_type,
        include_in_target_overrun,
        source_confidence,
        notes
    )
        ON w.workflow_path = v.workflow_path
       AND w.is_partner_loading_process = FALSE

    UNION ALL

    SELECT
        60 AS step_sequence,
        w.workflow_path,
        w.order_placement_path,
        w.loading_type_label,
        w.is_partner_loading_process,
        'runner_pickup_complete_to_loading_option_available' AS step_key,
        'Runner pickup complete to loading option available [Zipping Points]' AS step_label,
        'loading_readiness' AS comparability_group,
        'time_partner_pickup_completed_local' AS start_event_name,
        'time_ready_to_load_candidate_local' AS end_event_name,
        0.0 AS target_minutes_default,
        'fixed_minutes' AS target_type,
        TRUE AS include_in_target_overrun,
        'medium_candidate' AS source_confidence,
        'Uses time_ready_to_load_utc as the current loading option availability candidate.' AS notes
    FROM workflow_loading_paths w
    WHERE w.is_partner_loading_process = FALSE
)
,
partner_loading_steps AS (
    SELECT
        40 AS step_sequence,
        w.workflow_path,
        w.order_placement_path,
        w.loading_type_label,
        w.is_partner_loading_process,
        'vendor_prep_complete_to_loading_option_available' AS step_key,
        'Vendor prep complete to loading option available [Zipping Points]' AS step_label,
        'loading_readiness' AS comparability_group,
        'time_prep_completed_local' AS start_event_name,
        'time_ready_to_load_candidate_local' AS end_event_name,
        0.0 AS target_minutes_default,
        'fixed_minutes' AS target_type,
        TRUE AS include_in_target_overrun,
        'medium_candidate' AS source_confidence,
        'Partner-loading slide step. Uses time_ready_to_load_utc as the current loading option availability candidate.' AS notes
    FROM workflow_loading_paths w
    WHERE w.is_partner_loading_process = TRUE
)
,
loading_steps AS (
    SELECT
        v.step_sequence::NUMBER AS step_sequence,
        w.workflow_path,
        w.order_placement_path,
        w.loading_type_label,
        w.is_partner_loading_process,
        v.step_key::VARCHAR AS step_key,
        v.step_label::VARCHAR AS step_label,
        v.comparability_group::VARCHAR AS comparability_group,
        v.start_event_name::VARCHAR AS start_event_name,
        v.end_event_name::VARCHAR AS end_event_name,
        v.target_minutes_default::FLOAT AS target_minutes_default,
        v.target_type::VARCHAR AS target_type,
        v.include_in_target_overrun::BOOLEAN AS include_in_target_overrun,
        v.source_confidence::VARCHAR AS source_confidence,
        v.notes::VARCHAR AS notes
    FROM workflow_loading_paths w
    JOIN (
        SELECT *
        FROM VALUES
            (
                70,
                'KIOSK_PORTAL',
                'kiosk_loading_option_available_to_loaded',
                'Loading option available to loaded [Kiosk]',
                'loading_execution',
                'time_ready_to_load_candidate_local',
                'time_load_completed_local',
                5.0,
                'fixed_minutes',
                TRUE,
                'medium_candidate',
                'Kiosk loading execution target from the timing-target slide.'
            ),
            (
                80,
                'KIOSK_PORTAL',
                'kiosk_loaded_to_takeoff',
                'Loaded to takeoff [Kiosk]',
                'flight_release',
                'time_load_completed_local',
                'time_launched_local',
                0.75,
                'fixed_minutes',
                TRUE,
                'medium_candidate',
                'Kiosk loaded-to-takeoff fixed target from the timing-target slide.'
            ),
            (
                90,
                'KIOSK_PORTAL',
                'kiosk_takeoff_to_delivered',
                'Takeoff to delivered [Kiosk]',
                'delivery_flight',
                'time_launched_local',
                'time_delivered_local',
                NULL,
                'tbd_target',
                FALSE,
                'medium_candidate',
                'Delivery-flight target is TBD and excluded from target overrun.'
            ),
            (
                70,
                'ZIPPING_POINT',
                'zp_loading_option_available_to_loaded',
                'Loading option available to loaded [Zipping Points]',
                'loading_execution',
                'time_ready_to_load_candidate_local',
                'time_load_completed_local',
                2.0,
                'fixed_minutes',
                TRUE,
                'medium_candidate',
                'Zipping Point loading execution target from the timing-target slide.'
            ),
            (
                80,
                'ZIPPING_POINT',
                'zp_loaded_to_picked_up',
                'Loaded to picked up [Zipping Point]',
                'flight_release',
                'time_load_completed_local',
                'time_zipping_point_pickup_end_local',
                4.0,
                'fixed_minutes',
                TRUE,
                'medium_candidate',
                'Zipping Point loaded-to-picked-up fixed target from the timing-target slide.'
            ),
            (
                90,
                'ZIPPING_POINT',
                'zp_picked_up_to_delivered',
                'Picked up to delivered [Zipping Point]',
                'delivery_flight',
                'time_zipping_point_pickup_end_local',
                'time_delivered_local',
                NULL,
                'tbd_target',
                FALSE,
                'medium_candidate',
                'Delivery-flight target is TBD and excluded from target overrun.'
            ),
            (
                70,
                'DRONE_LOADING',
                'drone_loading_option_available_to_summoned_candidate',
                'Loading option available to summoned [Drone Loading]',
                'loading_execution',
                'time_ready_to_load_candidate_local',
                'time_load_started_local',
                2.0,
                'fixed_minutes',
                TRUE,
                'low_confidence_candidate',
                'Temporary Drone Loading summoned mapping from time_load_started_local. Validate before attribution.'
            ),
            (
                80,
                'DRONE_LOADING',
                'drone_summoned_to_picked_up_candidate',
                'Summoned to picked up [Drone Loading]',
                'flight_release',
                'time_load_started_local',
                'time_load_completed_local',
                4.0,
                'fixed_minutes',
                TRUE,
                'low_confidence_candidate',
                'Temporary Drone Loading picked-up mapping from time_load_completed_local. Validate before attribution.'
            ),
            (
                90,
                'DRONE_LOADING',
                'drone_picked_up_to_delivered',
                'Picked up to delivered [Drone Loading]',
                'delivery_flight',
                'time_load_completed_local',
                'time_delivered_local',
                NULL,
                'tbd_target',
                FALSE,
                'low_confidence_candidate',
                'Drone Loading delivery-flight target is TBD and excluded from target overrun.'
            )
    ) AS v(
        step_sequence,
        loading_type_label,
        step_key,
        step_label,
        comparability_group,
        start_event_name,
        end_event_name,
        target_minutes_default,
        target_type,
        include_in_target_overrun,
        source_confidence,
        notes
    )
        ON w.loading_type_label = v.loading_type_label
)
SELECT *
FROM order_path_steps
UNION ALL
SELECT *
FROM runner_steps
UNION ALL
SELECT *
FROM partner_loading_steps
UNION ALL
SELECT *
FROM loading_steps;
