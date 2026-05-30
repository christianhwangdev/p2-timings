-- Workflow-specific fixed-target timing ledger.
--
-- Grain: one row per delivery_id / modeled workflow step. Missing mappings,
-- missing timestamps, and invalid event ordering stay explicit so they cannot
-- be compared as zero-duration steps.

CREATE OR REPLACE TEMPORARY VIEW p2_workflow_step_timing_ledger AS
WITH base_deliveries AS (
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

        CASE
            WHEN ps.order_integration IS NOT NULL THEN 'Integration'
            WHEN COALESCE(ps.enable_merchant_tablet, FALSE) = TRUE THEN 'Tablet'
            ELSE 'Human API / Manual'
        END AS order_placement_type_candidate,

        CASE
            WHEN COALESCE(ps.is_partner_loaded, FALSE) = TRUE
             AND d.loading_type_label IN ('ZIPPING_POINT', 'DRONE_LOADING')
                THEN TRUE
            ELSE FALSE
        END AS is_partner_loading_process_candidate,

        CASE
            WHEN ps.order_integration IS NOT NULL
                THEN 'Integrated w/ Runner'
            WHEN COALESCE(ps.enable_merchant_tablet, FALSE) = TRUE
             AND COALESCE(ps.is_partner_loaded, FALSE) = TRUE
             AND d.loading_type_label IN ('ZIPPING_POINT', 'DRONE_LOADING')
                THEN 'Tablet + Partner Loading'
            WHEN COALESCE(ps.enable_merchant_tablet, FALSE) = TRUE
                THEN 'Tablet + Runner'
            WHEN COALESCE(ps.is_partner_loaded, FALSE) = TRUE
             AND d.loading_type_label IN ('ZIPPING_POINT', 'DRONE_LOADING')
                THEN 'Human API + Partner Loading'
            ELSE 'Human API w/ Runner'
        END AS workflow_process_path,

        d.delivery_status,
        d.delivery_outcome,
        di.delivery_intent_status,
        di.delivery_intent_outcome,
        COALESCE(UPPER(d.delivery_status) = 'DELIVERED', FALSE) AS is_delivered,

        d.time_delivery_created_utc,
        d.time_delivery_created_local,
        di.time_order_created_local,
        di.time_order_placing_started_local,
        di.time_order_placing_completed_local,
        di.time_prep_completed_local,
        di.time_partner_pickup_started_local,
        di.time_partner_pickup_arrived_local,
        di.time_partner_pickup_completed_local,

        CONVERT_TIMEZONE(
            COALESCE(d.partner_site_timezone, 'UTC'),
            d.time_ready_to_load_utc
        )::TIMESTAMP_NTZ AS time_ready_to_load_candidate_local,

        d.time_load_started_local,
        d.time_load_completed_local,
        d.time_began_preflight_local,
        d.time_launched_local,
        NULL::TIMESTAMP_NTZ AS time_delivery_attempted_local,
        d.time_delivered_local,

        CONVERT_TIMEZONE(
            COALESCE(d.partner_site_timezone, 'UTC'),
            d.time_zipping_point_pickup_start_utc
        )::TIMESTAMP_NTZ AS time_zipping_point_pickup_start_local,
        CONVERT_TIMEZONE(
            COALESCE(d.partner_site_timezone, 'UTC'),
            d.time_zipping_point_pickup_end_utc
        )::TIMESTAMP_NTZ AS time_zipping_point_pickup_end_local,

        CASE
            WHEN di.time_prep_completed_local IS NOT NULL
             AND di.time_partner_pickup_arrived_local IS NOT NULL
                THEN GREATEST(
                    di.time_prep_completed_local,
                    di.time_partner_pickup_arrived_local
                )
        END AS max_prep_completed_pickup_arrived
    FROM BIZ.dbt.fct_p2_deliveries d
    JOIN BIZ.dbt.fct_p2_delivery_intents di
        ON d.delivery_intent_id = di.delivery_intent_id
    JOIN BIZ.dbt.dim_partner_sites ps
        ON d.partner_site_id = ps.partner_site_id
    WHERE ps.partner_vertical = 'RESTAURANT'
      AND d.order_type = 'Live'
      {{ source_date_filter }}
)
,
definition_joined AS (
    SELECT
        b.*,
        def.step_sequence,
        def.workflow_path,
        def.order_placement_path,
        def.is_partner_loading_process,
        def.step_key,
        def.step_label,
        def.comparability_group,
        def.start_event_name,
        def.end_event_name,
        def.target_minutes_default,
        def.target_type,
        def.include_in_target_overrun,
        def.source_confidence,
        def.notes
    FROM base_deliveries b
    JOIN p2_workflow_step_definitions def
        ON b.workflow_process_path = def.workflow_path
       AND b.loading_type_label = def.loading_type_label
)
,
event_resolved AS (
    SELECT
        definition_joined.*,

        start_event_name IN (
            'time_order_created_local',
            'time_order_placing_started_local',
            'time_order_placing_completed_local',
            'time_prep_completed_local',
            'time_partner_pickup_arrived_local',
            'time_partner_pickup_completed_local',
            'max_prep_completed_pickup_arrived',
            'time_ready_to_load_candidate_local',
            'time_load_started_local',
            'time_load_completed_local',
            'time_launched_local',
            'time_zipping_point_pickup_end_local',
            'time_delivered_local'
        ) AS start_event_is_mapped,

        end_event_name IN (
            'time_order_created_local',
            'time_order_placing_started_local',
            'time_order_placing_completed_local',
            'time_prep_completed_local',
            'time_partner_pickup_arrived_local',
            'time_partner_pickup_completed_local',
            'max_prep_completed_pickup_arrived',
            'time_ready_to_load_candidate_local',
            'time_load_started_local',
            'time_load_completed_local',
            'time_launched_local',
            'time_zipping_point_pickup_end_local',
            'time_delivered_local'
        ) AS end_event_is_mapped,

        CASE start_event_name
            WHEN 'time_order_created_local' THEN time_order_created_local
            WHEN 'time_order_placing_started_local' THEN time_order_placing_started_local
            WHEN 'time_order_placing_completed_local' THEN time_order_placing_completed_local
            WHEN 'time_prep_completed_local' THEN time_prep_completed_local
            WHEN 'time_partner_pickup_arrived_local' THEN time_partner_pickup_arrived_local
            WHEN 'time_partner_pickup_completed_local' THEN time_partner_pickup_completed_local
            WHEN 'max_prep_completed_pickup_arrived' THEN max_prep_completed_pickup_arrived
            WHEN 'time_ready_to_load_candidate_local' THEN time_ready_to_load_candidate_local
            WHEN 'time_load_started_local' THEN time_load_started_local
            WHEN 'time_load_completed_local' THEN time_load_completed_local
            WHEN 'time_launched_local' THEN time_launched_local
            WHEN 'time_zipping_point_pickup_end_local' THEN time_zipping_point_pickup_end_local
            WHEN 'time_delivered_local' THEN time_delivered_local
        END AS start_timestamp_local,

        CASE end_event_name
            WHEN 'time_order_created_local' THEN time_order_created_local
            WHEN 'time_order_placing_started_local' THEN time_order_placing_started_local
            WHEN 'time_order_placing_completed_local' THEN time_order_placing_completed_local
            WHEN 'time_prep_completed_local' THEN time_prep_completed_local
            WHEN 'time_partner_pickup_arrived_local' THEN time_partner_pickup_arrived_local
            WHEN 'time_partner_pickup_completed_local' THEN time_partner_pickup_completed_local
            WHEN 'max_prep_completed_pickup_arrived' THEN max_prep_completed_pickup_arrived
            WHEN 'time_ready_to_load_candidate_local' THEN time_ready_to_load_candidate_local
            WHEN 'time_load_started_local' THEN time_load_started_local
            WHEN 'time_load_completed_local' THEN time_load_completed_local
            WHEN 'time_launched_local' THEN time_launched_local
            WHEN 'time_zipping_point_pickup_end_local' THEN time_zipping_point_pickup_end_local
            WHEN 'time_delivered_local' THEN time_delivered_local
        END AS end_timestamp_local
    FROM definition_joined
)
,
event_statused AS (
    SELECT
        event_resolved.*,
        CASE
            WHEN NOT start_event_is_mapped
              OR NOT end_event_is_mapped
                THEN 'missing_event_mapping'
            WHEN start_timestamp_local IS NULL
              OR end_timestamp_local IS NULL
                THEN 'missing_timestamp'
            WHEN comparability_group = 'runner_arrival'
             AND end_timestamp_local < start_timestamp_local
                THEN 'valid_early_or_late'
            WHEN end_timestamp_local < start_timestamp_local
                THEN 'invalid_event_order'
            ELSE 'valid'
        END AS timestamp_status
    FROM event_resolved
)
,
durationed AS (
    SELECT
        event_statused.*,

        CASE
            WHEN start_event_is_mapped
             AND end_event_is_mapped
             AND start_timestamp_local IS NOT NULL
             AND end_timestamp_local IS NOT NULL
                THEN DATEDIFF('second', start_timestamp_local, end_timestamp_local) / 60.0
        END AS actual_minutes,

        CASE
            WHEN target_type = 'fixed_minutes'
                THEN target_minutes_default
            WHEN target_type = 'vendor_dependent_partner_prep_config'
                THEN partner_prep_time_minutes
        END AS target_minutes
    FROM event_statused
)
,
targeted AS (
    SELECT
        durationed.*,

        CASE
            WHEN timestamp_status IN ('valid', 'valid_early_or_late')
             AND comparability_group = 'runner_arrival'
                THEN GREATEST(actual_minutes, 0)
            WHEN timestamp_status IN ('valid', 'valid_early_or_late')
                THEN actual_minutes
        END AS actual_minutes_for_target,

        CASE
            WHEN target_type = 'tbd_target'
                THEN 'tbd_target'
            WHEN include_in_target_overrun = FALSE
                THEN 'not_in_target_overrun'
            WHEN timestamp_status NOT IN ('valid', 'valid_early_or_late')
                THEN 'missing_or_invalid_actual'
            WHEN target_minutes IS NULL
                THEN 'missing_target'
            ELSE 'target_computable'
        END AS target_status
    FROM durationed
)
,
finaled AS (
    SELECT
        targeted.*,

        CASE
            WHEN target_status = 'target_computable'
                THEN GREATEST(actual_minutes_for_target - target_minutes, 0)
        END AS step_target_overrun_minutes,

        CASE
            WHEN target_status = 'target_computable'
             AND source_confidence <> 'missing_source'
             AND source_confidence NOT ILIKE '%low%'
             AND source_confidence NOT ILIKE '%fallback%'
                THEN GREATEST(actual_minutes_for_target - target_minutes, 0)
        END AS high_confidence_step_target_overrun_minutes
    FROM targeted
)
SELECT
    finaled.*,

    start_timestamp_local AS actual_start_ts,
    end_timestamp_local AS actual_end_ts,
    CASE
        WHEN time_order_created_local IS NOT NULL
         AND start_timestamp_local IS NOT NULL
            THEN DATEDIFF('second', time_order_created_local, start_timestamp_local) / 60.0
    END AS actual_start_elapsed_minutes,
    CASE
        WHEN time_order_created_local IS NOT NULL
         AND end_timestamp_local IS NOT NULL
            THEN DATEDIFF('second', time_order_created_local, end_timestamp_local) / 60.0
    END AS actual_end_elapsed_minutes,
    actual_minutes AS actual_duration_minutes,
    target_minutes AS target_duration_minutes,
    step_target_overrun_minutes AS target_overrun_minutes,
    notes AS caveat,

    COALESCE(
        SUM(
            CASE
                WHEN target_minutes IS NOT NULL
                 AND target_minutes >= 0
                    THEN target_minutes
                ELSE 0
            END
        ) OVER (
            PARTITION BY delivery_id
            ORDER BY step_sequence, step_key
            ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING
        ),
        0
    ) AS ideal_start_elapsed_minutes,

    CASE
        WHEN target_minutes IS NOT NULL
         AND target_minutes >= 0
            THEN
                COALESCE(
                    SUM(
                        CASE
                            WHEN target_minutes IS NOT NULL
                             AND target_minutes >= 0
                                THEN target_minutes
                            ELSE 0
                        END
                    ) OVER (
                        PARTITION BY delivery_id
                        ORDER BY step_sequence, step_key
                        ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING
                    ),
                    0
                ) + target_minutes
    END AS ideal_end_elapsed_minutes,

    CASE
        WHEN target_minutes IS NOT NULL
         AND target_minutes >= 0
            THEN target_minutes
    END AS ideal_duration_minutes
FROM finaled;
