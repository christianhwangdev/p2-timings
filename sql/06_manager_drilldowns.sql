-- Manager drilldown views for the P2 restaurant timing-loss readout.
--
-- These outputs remain exploratory opportunity rankings. They show where known
-- mart ETA-baseline loss is concentrated, not final causal attribution.
--
-- Coverage quality rule used below:
-- Low if any key raw mart ETA-loss null rate is above 60 percent
-- High if at least three of four key null rates are at or below 25 percent and none are above 60 percent
-- Medium otherwise

CREATE OR REPLACE TEMPORARY VIEW p2_step_timing_task_delivery_summary AS
WITH task_matches AS (
    SELECT
        m.delivery_id,
        m.time_prep_completed_local,
        m.time_ready_to_load_candidate_local,
        m.time_load_started_local,
        m.time_load_completed_local,
        t.id AS task_id,
        t.type AS task_type,
        t.claimed_by_user_id,
        t.completed_by_user_id,
        CONVERT_TIMEZONE(m.partner_site_timezone, t.created_at_utc)::TIMESTAMP_NTZ
            AS task_created_local,
        CONVERT_TIMEZONE(m.partner_site_timezone, t.claimed_at_utc)::TIMESTAMP_NTZ
            AS task_claimed_local,
        CONVERT_TIMEZONE(m.partner_site_timezone, t.partner_site_arrived_at_utc)::TIMESTAMP_NTZ
            AS task_partner_site_arrived_local,
        CONVERT_TIMEZONE(m.partner_site_timezone, t.completed_at_utc)::TIMESTAMP_NTZ
            AS task_completed_local,
        CONVERT_TIMEZONE(m.partner_site_timezone, t.canceled_at_utc)::TIMESTAMP_NTZ
            AS task_canceled_local,
        CONVERT_TIMEZONE(m.partner_site_timezone, t.due_at_utc)::TIMESTAMP_NTZ
            AS task_due_local,
        CONVERT_TIMEZONE(m.partner_site_timezone, t.zipping_point_selected_at_utc)::TIMESTAMP_NTZ
            AS task_zipping_point_selected_local,
        t.cause_event_type,
        t.cause_error,
        t.cause_error_category,
        t.mission_processing_error
    FROM p2_step_timing_loss_metrics m
    LEFT JOIN BIZ.dbt.fct_fulfillment_tasks t
        ON (
            t.delivery_id = m.delivery_id
            OR (
                t.delivery_id IS NULL
                AND t.delivery_intent_id = m.delivery_intent_id
            )
            OR (
                t.delivery_id IS NULL
                AND t.delivery_intent_id IS NULL
                AND t.order_id = m.order_id
            )
        )
       AND t.type IN (
            'PARTNER_PICKUP',
            'LOAD',
            'PLACE_ORDER',
            'UNLOAD_ZIP',
            'UNLOAD_AUTOKIOSK'
       )
)
,
aggregated AS (
    SELECT
        delivery_id,
        time_prep_completed_local,
        time_ready_to_load_candidate_local,
        time_load_started_local,
        time_load_completed_local,

        COUNT(DISTINCT CASE WHEN task_type = 'PARTNER_PICKUP' THEN task_id END)
            AS partner_pickup_task_count,
        COUNT(DISTINCT CASE WHEN task_type = 'LOAD' THEN task_id END)
            AS load_task_count,
        COUNT(DISTINCT CASE WHEN task_type = 'PLACE_ORDER' THEN task_id END)
            AS place_order_task_count,
        COUNT(DISTINCT CASE WHEN task_type IN ('UNLOAD_ZIP', 'UNLOAD_AUTOKIOSK') THEN task_id END)
            AS unload_task_count,
        COUNT(DISTINCT CASE
            WHEN cause_error IS NOT NULL
              OR cause_error_category IS NOT NULL
              OR mission_processing_error IS NOT NULL
              OR task_canceled_local IS NOT NULL
                THEN task_id
        END) AS task_exception_count,

        MIN(CASE WHEN task_type = 'PARTNER_PICKUP' THEN task_created_local END)
            AS task_partner_pickup_created_local,
        MIN(CASE WHEN task_type = 'PARTNER_PICKUP' THEN task_claimed_local END)
            AS task_partner_pickup_claimed_local,
        MIN(CASE WHEN task_type = 'PARTNER_PICKUP' THEN task_partner_site_arrived_local END)
            AS task_partner_pickup_arrived_local,
        MAX(CASE WHEN task_type = 'PARTNER_PICKUP' THEN task_completed_local END)
            AS task_partner_pickup_completed_local,
        MIN(CASE WHEN task_type = 'PARTNER_PICKUP' THEN task_due_local END)
            AS task_partner_pickup_due_local,
        MAX(CASE WHEN task_type = 'PARTNER_PICKUP' THEN claimed_by_user_id END)
            AS task_partner_pickup_claimed_by_user_id,
        MAX(CASE WHEN task_type = 'PARTNER_PICKUP' THEN completed_by_user_id END)
            AS task_partner_pickup_completed_by_user_id,

        MIN(CASE WHEN task_type = 'LOAD' THEN task_created_local END)
            AS task_load_created_local,
        MIN(CASE WHEN task_type = 'LOAD' THEN task_claimed_local END)
            AS task_load_claimed_local,
        MAX(CASE WHEN task_type = 'LOAD' THEN task_completed_local END)
            AS task_load_completed_local,
        MIN(CASE WHEN task_type = 'LOAD' THEN task_due_local END)
            AS task_load_due_local,
        MAX(CASE WHEN task_type = 'LOAD' THEN claimed_by_user_id END)
            AS task_load_claimed_by_user_id,
        MAX(CASE WHEN task_type = 'LOAD' THEN completed_by_user_id END)
            AS task_load_completed_by_user_id,

        MIN(CASE WHEN task_type = 'PLACE_ORDER' THEN task_claimed_local END)
            AS task_place_order_claimed_local,
        MAX(CASE WHEN task_type = 'PLACE_ORDER' THEN task_completed_local END)
            AS task_place_order_completed_local,
        MIN(CASE WHEN task_type IN ('UNLOAD_ZIP', 'UNLOAD_AUTOKIOSK') THEN task_claimed_local END)
            AS task_unload_claimed_local,
        MAX(CASE WHEN task_type IN ('UNLOAD_ZIP', 'UNLOAD_AUTOKIOSK') THEN task_completed_local END)
            AS task_unload_completed_local,

        MAX(cause_event_type) AS task_cause_event_type,
        MAX(cause_error) AS task_cause_error,
        MAX(cause_error_category) AS task_cause_error_category,
        MAX(mission_processing_error) AS task_mission_processing_error
    FROM task_matches
    GROUP BY 1, 2, 3, 4, 5
)
SELECT
    aggregated.*,

    CASE
        WHEN task_partner_pickup_claimed_local IS NOT NULL
         AND task_partner_pickup_arrived_local IS NOT NULL
         AND task_partner_pickup_arrived_local >= task_partner_pickup_claimed_local
            THEN DATEDIFF('second', task_partner_pickup_claimed_local, task_partner_pickup_arrived_local) / 60.0
    END AS task_pickup_claimed_to_arrived_minutes,

    CASE
        WHEN task_partner_pickup_arrived_local IS NOT NULL
         AND task_partner_pickup_completed_local IS NOT NULL
         AND task_partner_pickup_completed_local >= task_partner_pickup_arrived_local
            THEN DATEDIFF('second', task_partner_pickup_arrived_local, task_partner_pickup_completed_local) / 60.0
    END AS task_pickup_arrived_to_completed_minutes,

    CASE
        WHEN task_partner_pickup_claimed_local IS NOT NULL
         AND task_partner_pickup_completed_local IS NOT NULL
         AND task_partner_pickup_completed_local >= task_partner_pickup_claimed_local
            THEN DATEDIFF('second', task_partner_pickup_claimed_local, task_partner_pickup_completed_local) / 60.0
    END AS task_pickup_claimed_to_completed_minutes,

    CASE
        WHEN time_prep_completed_local IS NOT NULL
         AND task_partner_pickup_claimed_local IS NOT NULL
            THEN DATEDIFF('second', time_prep_completed_local, task_partner_pickup_claimed_local) / 60.0
    END AS task_pickup_claimed_after_prep_completed_minutes,

    CASE
        WHEN task_partner_pickup_arrived_local IS NOT NULL
         AND time_prep_completed_local IS NOT NULL
            THEN DATEDIFF('second', task_partner_pickup_arrived_local, time_prep_completed_local) / 60.0
    END AS task_pickup_arrived_to_prep_completed_minutes,

    CASE
        WHEN time_prep_completed_local IS NOT NULL
         AND task_partner_pickup_completed_local IS NOT NULL
            THEN DATEDIFF('second', time_prep_completed_local, task_partner_pickup_completed_local) / 60.0
    END AS task_pickup_completed_after_prep_completed_minutes,

    CASE
        WHEN time_ready_to_load_candidate_local IS NOT NULL
         AND task_partner_pickup_completed_local IS NOT NULL
            THEN DATEDIFF('second', time_ready_to_load_candidate_local, task_partner_pickup_completed_local) / 60.0
    END AS task_pickup_completed_after_ready_to_load_minutes,

    CASE
        WHEN task_load_claimed_local IS NOT NULL
         AND task_load_completed_local IS NOT NULL
         AND task_load_completed_local >= task_load_claimed_local
            THEN DATEDIFF('second', task_load_claimed_local, task_load_completed_local) / 60.0
    END AS task_load_claimed_to_completed_minutes,

    CASE
        WHEN time_load_started_local IS NOT NULL
         AND task_load_claimed_local IS NOT NULL
            THEN DATEDIFF('second', time_load_started_local, task_load_claimed_local) / 60.0
    END AS task_load_claimed_after_delivery_load_started_minutes,

    CASE
        WHEN time_load_completed_local IS NOT NULL
         AND task_load_completed_local IS NOT NULL
            THEN DATEDIFF('second', time_load_completed_local, task_load_completed_local) / 60.0
    END AS task_load_completed_after_delivery_load_completed_minutes
FROM aggregated;

CREATE OR REPLACE TEMPORARY VIEW p2_step_timing_loss_top_group_rankings AS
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
,
with_rates AS (
    SELECT
        grouped.*,
        total_known_mart_eta_loss_minutes / NULLIF(delivered_rows, 0)
            AS loss_minutes_per_delivered_delivery,
        total_partner_prep_eta_loss_minutes / NULLIF(total_known_mart_eta_loss_minutes, 0)
            AS pct_partner_prep_eta_loss,
        total_load_eta_loss_minutes / NULLIF(total_known_mart_eta_loss_minutes, 0)
            AS pct_load_eta_loss,
        total_preflight_eta_loss_minutes / NULLIF(total_known_mart_eta_loss_minutes, 0)
            AS pct_preflight_eta_loss,
        total_delivery_eta_loss_minutes / NULLIF(total_known_mart_eta_loss_minutes, 0)
            AS pct_delivery_eta_loss,
        partner_prep_raw_null_count / NULLIF(partner_prep_loss_eligible_count, 0)
            AS partner_prep_raw_null_rate,
        load_raw_null_count / NULLIF(load_loss_eligible_count, 0)
            AS load_raw_null_rate,
        preflight_raw_null_count / NULLIF(preflight_loss_eligible_count, 0)
            AS preflight_raw_null_rate,
        delivery_eta_raw_null_count / NULLIF(delivery_eta_loss_eligible_count, 0)
            AS delivery_eta_raw_null_rate
    FROM grouped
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
    loss_minutes_per_delivered_delivery,
    total_partner_prep_eta_loss_minutes,
    total_load_eta_loss_minutes,
    total_preflight_eta_loss_minutes,
    total_delivery_eta_loss_minutes,
    pct_partner_prep_eta_loss,
    pct_load_eta_loss,
    pct_preflight_eta_loss,
    pct_delivery_eta_loss,
    CASE
        WHEN COALESCE(total_known_mart_eta_loss_minutes, 0) <= 0 THEN 'No known loss'
        WHEN COALESCE(total_partner_prep_eta_loss_minutes, 0) >= COALESCE(total_load_eta_loss_minutes, 0)
         AND COALESCE(total_partner_prep_eta_loss_minutes, 0) >= COALESCE(total_preflight_eta_loss_minutes, 0)
         AND COALESCE(total_partner_prep_eta_loss_minutes, 0) >= COALESCE(total_delivery_eta_loss_minutes, 0)
            THEN 'Partner prep'
        WHEN COALESCE(total_load_eta_loss_minutes, 0) >= COALESCE(total_preflight_eta_loss_minutes, 0)
         AND COALESCE(total_load_eta_loss_minutes, 0) >= COALESCE(total_delivery_eta_loss_minutes, 0)
            THEN 'Load'
        WHEN COALESCE(total_preflight_eta_loss_minutes, 0) >= COALESCE(total_delivery_eta_loss_minutes, 0)
            THEN 'Late launch / missed estimated flight start'
        ELSE 'Delivery ETA'
    END AS dominant_loss_segment,
    p50_order_to_delivered_minutes,
    p90_order_to_delivered_minutes,
    partner_prep_loss_eligible_count,
    partner_prep_raw_null_count,
    partner_prep_raw_null_rate,
    load_loss_eligible_count,
    load_raw_null_count,
    load_raw_null_rate,
    preflight_loss_eligible_count,
    preflight_raw_null_count,
    preflight_raw_null_rate,
    delivery_eta_loss_eligible_count,
    delivery_eta_raw_null_count,
    delivery_eta_raw_null_rate,
    CASE
        WHEN IFF(COALESCE(partner_prep_raw_null_rate, 1) > 0.60, 1, 0)
           + IFF(COALESCE(load_raw_null_rate, 1) > 0.60, 1, 0)
           + IFF(COALESCE(preflight_raw_null_rate, 1) > 0.60, 1, 0)
           + IFF(COALESCE(delivery_eta_raw_null_rate, 1) > 0.60, 1, 0) > 0
            THEN 'Low'
        WHEN IFF(COALESCE(partner_prep_raw_null_rate, 1) <= 0.25, 1, 0)
           + IFF(COALESCE(load_raw_null_rate, 1) <= 0.25, 1, 0)
           + IFF(COALESCE(preflight_raw_null_rate, 1) <= 0.25, 1, 0)
           + IFF(COALESCE(delivery_eta_raw_null_rate, 1) <= 0.25, 1, 0) >= 3
            THEN 'High'
        ELSE 'Medium'
    END AS loss_coverage_quality_label
FROM with_rates
ORDER BY total_known_mart_eta_loss_minutes DESC;

CREATE OR REPLACE TEMPORARY VIEW p2_step_timing_loss_top_group_daily_trend AS
WITH top_groups AS (
    SELECT
        partner_site_name,
        partner_name,
        loading_type_label,
        order_placement_type_candidate
    FROM p2_step_timing_loss_top_group_rankings
    ORDER BY total_known_mart_eta_loss_minutes DESC
    LIMIT 10
)
,
delivery_daily AS (
    SELECT
        TO_DATE(m.time_order_created_local) AS local_order_date,
        m.partner_site_name,
        m.partner_name,
        m.loading_type_label,
        m.order_placement_type_candidate,

        COUNT(*) AS delivered_rows,
        COUNT(DISTINCT m.order_id) AS order_count,
        COUNT(DISTINCT m.delivery_intent_id) AS delivery_intent_count,
        COUNT(DISTINCT m.mission_id) AS mission_count,
        COUNT_IF(m.has_duplicate_order_id OR m.has_duplicate_delivery_intent_id)
            AS duplicate_order_or_intent_delivery_rows,

        SUM(m.mart_known_eta_loss_minutes_for_total) AS total_known_mart_eta_loss_minutes,
        SUM(m.mart_known_eta_loss_minutes_for_total) AS delivery_level_loss_minutes,
        SUM(m.mart_partner_prep_eta_loss_minutes_for_total) AS total_partner_prep_eta_loss_minutes,
        SUM(m.mart_load_eta_loss_minutes_for_total) AS total_load_eta_loss_minutes,
        SUM(m.mart_preflight_eta_loss_minutes_for_total) AS total_preflight_eta_loss_minutes,
        SUM(m.mart_delivery_eta_loss_minutes_for_total) AS total_delivery_eta_loss_minutes,

        PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY m.order_to_delivered_minutes)
            AS p50_order_to_delivered_minutes,
        PERCENTILE_CONT(0.9) WITHIN GROUP (ORDER BY m.order_to_delivered_minutes)
            AS p90_order_to_delivered_minutes,

        PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY m.partner_pickup_started_to_arrived_minutes)
            AS p50_pickup_started_to_arrived_minutes,
        PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY m.partner_pickup_arrived_to_completed_minutes)
            AS p50_pickup_arrived_to_completed_minutes,
        PERCENTILE_CONT(0.9) WITHIN GROUP (ORDER BY m.partner_pickup_arrived_to_completed_minutes)
            AS p90_pickup_arrived_to_completed_minutes,
        PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY m.load_started_to_completed_minutes)
            AS p50_load_started_to_completed_minutes,
        PERCENTILE_CONT(0.9) WITHIN GROUP (ORDER BY m.load_started_to_completed_minutes)
            AS p90_load_started_to_completed_minutes,

        PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY t.task_pickup_claimed_to_arrived_minutes)
            AS p50_task_pickup_claimed_to_arrived_minutes,
        PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY t.task_pickup_arrived_to_completed_minutes)
            AS p50_task_pickup_arrived_to_completed_minutes,
        PERCENTILE_CONT(0.9) WITHIN GROUP (ORDER BY t.task_pickup_arrived_to_completed_minutes)
            AS p90_task_pickup_arrived_to_completed_minutes,
        PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY t.task_pickup_claimed_to_completed_minutes)
            AS p50_task_pickup_claimed_to_completed_minutes,
        PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY t.task_pickup_claimed_after_prep_completed_minutes)
            AS p50_task_pickup_claimed_after_prep_completed_minutes,
        PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY t.task_pickup_arrived_to_prep_completed_minutes)
            AS p50_task_pickup_arrived_to_prep_completed_minutes,
        PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY t.task_pickup_completed_after_prep_completed_minutes)
            AS p50_task_pickup_completed_after_prep_completed_minutes,
        PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY t.task_pickup_completed_after_ready_to_load_minutes)
            AS p50_task_pickup_completed_after_ready_to_load_minutes,
        PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY t.task_load_claimed_to_completed_minutes)
            AS p50_task_load_claimed_to_completed_minutes,

        PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY m.prep_completed_after_estimated_partner_prep_end_minutes)
            AS p50_prep_completed_after_estimated_partner_prep_end_minutes,
        PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY m.pickup_completed_after_estimated_pick_end_minutes)
            AS p50_pickup_completed_after_estimated_pick_end_minutes,
        PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY m.load_completed_after_estimated_load_end_minutes)
            AS p50_load_completed_after_estimated_load_end_minutes,
        PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY m.launch_after_estimated_flight_start_minutes)
            AS p50_launch_after_estimated_flight_start_minutes,
        PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY m.delivered_after_delivery_eta_end_minutes)
            AS p50_delivered_after_delivery_eta_end_minutes,

        COUNT_IF(t.partner_pickup_task_count > 0) AS partner_pickup_task_delivery_count,
        COUNT_IF(t.load_task_count > 0) AS load_task_delivery_count,
        COUNT_IF(t.task_exception_count > 0) AS task_exception_delivery_count,

        COUNT_IF(m.is_mart_partner_prep_eta_loss_eligible) AS partner_prep_loss_eligible_count,
        COUNT_IF(m.is_mart_partner_prep_eta_loss_eligible AND m.mart_partner_prep_eta_loss_minutes_raw IS NULL)
            AS partner_prep_raw_null_count,
        COUNT_IF(m.is_mart_load_eta_loss_eligible) AS load_loss_eligible_count,
        COUNT_IF(m.is_mart_load_eta_loss_eligible AND m.mart_load_eta_loss_minutes_raw IS NULL)
            AS load_raw_null_count,
        COUNT_IF(m.is_mart_preflight_eta_loss_eligible) AS preflight_loss_eligible_count,
        COUNT_IF(m.is_mart_preflight_eta_loss_eligible AND m.mart_preflight_eta_loss_minutes_raw IS NULL)
            AS preflight_raw_null_count,
        COUNT_IF(m.is_mart_delivery_eta_loss_eligible) AS delivery_eta_loss_eligible_count,
        COUNT_IF(m.is_mart_delivery_eta_loss_eligible AND m.mart_delivery_eta_loss_minutes_raw IS NULL)
            AS delivery_eta_raw_null_count
    FROM p2_step_timing_loss_metrics m
    JOIN top_groups tg
        ON m.partner_site_name = tg.partner_site_name
       AND m.partner_name = tg.partner_name
       AND m.loading_type_label = tg.loading_type_label
       AND m.order_placement_type_candidate = tg.order_placement_type_candidate
    LEFT JOIN p2_step_timing_task_delivery_summary t
        ON m.delivery_id = t.delivery_id
    WHERE m.is_delivered
    GROUP BY 1, 2, 3, 4, 5
)
,
order_daily AS (
    SELECT
        TO_DATE(m.time_order_created_local) AS local_order_date,
        m.partner_site_name,
        m.partner_name,
        m.loading_type_label,
        m.order_placement_type_candidate,
        m.order_id,
        MAX(m.mart_known_eta_loss_minutes_for_total) AS order_max_delivery_loss_minutes
    FROM p2_step_timing_loss_metrics m
    JOIN top_groups tg
        ON m.partner_site_name = tg.partner_site_name
       AND m.partner_name = tg.partner_name
       AND m.loading_type_label = tg.loading_type_label
       AND m.order_placement_type_candidate = tg.order_placement_type_candidate
    WHERE m.is_delivered
    GROUP BY 1, 2, 3, 4, 5, 6
)
,
order_daily_summed AS (
    SELECT
        local_order_date,
        partner_site_name,
        partner_name,
        loading_type_label,
        order_placement_type_candidate,
        SUM(order_max_delivery_loss_minutes) AS order_level_max_delivery_loss_minutes
    FROM order_daily
    GROUP BY 1, 2, 3, 4, 5
)
,
intent_daily AS (
    SELECT
        TO_DATE(m.time_order_created_local) AS local_order_date,
        m.partner_site_name,
        m.partner_name,
        m.loading_type_label,
        m.order_placement_type_candidate,
        m.delivery_intent_id,
        MAX(m.mart_known_eta_loss_minutes_for_total) AS intent_max_delivery_loss_minutes
    FROM p2_step_timing_loss_metrics m
    JOIN top_groups tg
        ON m.partner_site_name = tg.partner_site_name
       AND m.partner_name = tg.partner_name
       AND m.loading_type_label = tg.loading_type_label
       AND m.order_placement_type_candidate = tg.order_placement_type_candidate
    WHERE m.is_delivered
    GROUP BY 1, 2, 3, 4, 5, 6
)
,
intent_daily_summed AS (
    SELECT
        local_order_date,
        partner_site_name,
        partner_name,
        loading_type_label,
        order_placement_type_candidate,
        SUM(intent_max_delivery_loss_minutes) AS delivery_intent_level_max_delivery_loss_minutes
    FROM intent_daily
    GROUP BY 1, 2, 3, 4, 5
)
,
group_totals AS (
    SELECT
        m.partner_site_name,
        m.partner_name,
        m.loading_type_label,
        m.order_placement_type_candidate,
        SUM(m.mart_known_eta_loss_minutes_for_total) AS group_total_known_mart_eta_loss_minutes
    FROM p2_step_timing_loss_metrics m
    JOIN top_groups tg
        ON m.partner_site_name = tg.partner_site_name
       AND m.partner_name = tg.partner_name
       AND m.loading_type_label = tg.loading_type_label
       AND m.order_placement_type_candidate = tg.order_placement_type_candidate
    WHERE m.is_delivered
    GROUP BY 1, 2, 3, 4
)
,
with_rates AS (
    SELECT
        d.*,
        o.order_level_max_delivery_loss_minutes,
        i.delivery_intent_level_max_delivery_loss_minutes,
        g.group_total_known_mart_eta_loss_minutes,
        d.total_known_mart_eta_loss_minutes / NULLIF(d.delivered_rows, 0)
            AS loss_minutes_per_delivered_delivery,
        d.total_known_mart_eta_loss_minutes / NULLIF(g.group_total_known_mart_eta_loss_minutes, 0)
            AS day_share_of_group_loss,
        d.partner_pickup_task_delivery_count / NULLIF(d.delivered_rows, 0)
            AS partner_pickup_task_coverage_rate,
        d.load_task_delivery_count / NULLIF(d.delivered_rows, 0)
            AS load_task_coverage_rate,
        d.partner_prep_raw_null_count / NULLIF(d.partner_prep_loss_eligible_count, 0)
            AS partner_prep_raw_null_rate,
        d.load_raw_null_count / NULLIF(d.load_loss_eligible_count, 0)
            AS load_raw_null_rate,
        d.preflight_raw_null_count / NULLIF(d.preflight_loss_eligible_count, 0)
            AS preflight_raw_null_rate,
        d.delivery_eta_raw_null_count / NULLIF(d.delivery_eta_loss_eligible_count, 0)
            AS delivery_eta_raw_null_rate
    FROM delivery_daily d
    LEFT JOIN order_daily_summed o
        ON d.local_order_date = o.local_order_date
       AND d.partner_site_name = o.partner_site_name
       AND d.partner_name = o.partner_name
       AND d.loading_type_label = o.loading_type_label
       AND d.order_placement_type_candidate = o.order_placement_type_candidate
    LEFT JOIN intent_daily_summed i
        ON d.local_order_date = i.local_order_date
       AND d.partner_site_name = i.partner_site_name
       AND d.partner_name = i.partner_name
       AND d.loading_type_label = i.loading_type_label
       AND d.order_placement_type_candidate = i.order_placement_type_candidate
    LEFT JOIN group_totals g
        ON d.partner_site_name = g.partner_site_name
       AND d.partner_name = g.partner_name
       AND d.loading_type_label = g.loading_type_label
       AND d.order_placement_type_candidate = g.order_placement_type_candidate
)
,
with_labels AS (
    SELECT
        with_rates.*,
        duplicate_order_or_intent_delivery_rows > 0 AS has_duplicate_order_or_intent,
        delivery_level_loss_minutes - COALESCE(order_level_max_delivery_loss_minutes, 0)
            AS delivery_vs_order_rollup_loss_delta_minutes,
        delivery_level_loss_minutes - COALESCE(delivery_intent_level_max_delivery_loss_minutes, 0)
            AS delivery_vs_intent_rollup_loss_delta_minutes,
        CASE
            WHEN COALESCE(total_known_mart_eta_loss_minutes, 0) <= 0 THEN 'No known loss'
            WHEN COALESCE(total_partner_prep_eta_loss_minutes, 0) >= COALESCE(total_load_eta_loss_minutes, 0)
             AND COALESCE(total_partner_prep_eta_loss_minutes, 0) >= COALESCE(total_preflight_eta_loss_minutes, 0)
             AND COALESCE(total_partner_prep_eta_loss_minutes, 0) >= COALESCE(total_delivery_eta_loss_minutes, 0)
                THEN 'Partner prep'
            WHEN COALESCE(total_load_eta_loss_minutes, 0) >= COALESCE(total_preflight_eta_loss_minutes, 0)
             AND COALESCE(total_load_eta_loss_minutes, 0) >= COALESCE(total_delivery_eta_loss_minutes, 0)
                THEN 'Load'
            WHEN COALESCE(total_preflight_eta_loss_minutes, 0) >= COALESCE(total_delivery_eta_loss_minutes, 0)
                THEN 'Late launch / missed estimated flight start'
            ELSE 'Delivery ETA'
        END AS dominant_loss_segment_by_day,
        CASE
            WHEN IFF(COALESCE(partner_prep_raw_null_rate, 1) > 0.60, 1, 0)
               + IFF(COALESCE(load_raw_null_rate, 1) > 0.60, 1, 0)
               + IFF(COALESCE(preflight_raw_null_rate, 1) > 0.60, 1, 0)
               + IFF(COALESCE(delivery_eta_raw_null_rate, 1) > 0.60, 1, 0) > 0
                THEN 'Low'
            WHEN IFF(COALESCE(partner_prep_raw_null_rate, 1) <= 0.25, 1, 0)
               + IFF(COALESCE(load_raw_null_rate, 1) <= 0.25, 1, 0)
               + IFF(COALESCE(preflight_raw_null_rate, 1) <= 0.25, 1, 0)
               + IFF(COALESCE(delivery_eta_raw_null_rate, 1) <= 0.25, 1, 0) >= 3
                THEN 'High'
            ELSE 'Medium'
        END AS loss_coverage_quality_label
    FROM with_rates
)
,
with_story AS (
SELECT
    with_labels.*,
    CASE
        WHEN total_known_mart_eta_loss_minutes <= 0
            THEN 'No known ETA-loss signal'
        WHEN COALESCE(partner_pickup_task_coverage_rate, 0) >= 0.50
         AND COALESCE(p50_task_pickup_arrived_to_prep_completed_minutes, 0) >= 5
         AND COALESCE(p50_task_pickup_arrived_to_completed_minutes, 0) >= 8
         AND has_duplicate_order_or_intent
         AND delivery_level_loss_minutes > COALESCE(order_level_max_delivery_loss_minutes, 0) * 1.20
            THEN 'Pickup/readiness/handoff-heavy + duplicate-amplified candidate'
        WHEN COALESCE(partner_pickup_task_coverage_rate, 0) >= 0.50
         AND COALESCE(p50_task_pickup_arrived_to_prep_completed_minutes, 0) >= 5
         AND COALESCE(p50_task_pickup_arrived_to_completed_minutes, 0) >= 8
            THEN 'Pickup/readiness/handoff-heavy candidate'
        WHEN COALESCE(partner_pickup_task_coverage_rate, 0) >= 0.50
         AND COALESCE(p50_task_pickup_claimed_after_prep_completed_minutes, 999) >= 0
         AND COALESCE(p50_task_pickup_claimed_to_arrived_minutes, 999) <= 3
         AND COALESCE(p50_task_pickup_arrived_to_completed_minutes, 999) <= 6
         AND GREATEST(
                COALESCE(p50_prep_completed_after_estimated_partner_prep_end_minutes, -999),
                COALESCE(p50_load_completed_after_estimated_load_end_minutes, -999),
                COALESCE(p50_launch_after_estimated_flight_start_minutes, -999),
                COALESCE(p50_delivered_after_delivery_eta_end_minutes, -999)
             ) >= 5
         AND has_duplicate_order_or_intent
         AND delivery_level_loss_minutes > COALESCE(order_level_max_delivery_loss_minutes, 0) * 1.20
            THEN 'ETA-deadline/timeline-miss + duplicate-amplified candidate'
        WHEN COALESCE(partner_pickup_task_coverage_rate, 0) >= 0.50
         AND COALESCE(p50_task_pickup_claimed_after_prep_completed_minutes, 999) >= 0
         AND COALESCE(p50_task_pickup_claimed_to_arrived_minutes, 999) <= 3
         AND COALESCE(p50_task_pickup_arrived_to_completed_minutes, 999) <= 6
         AND GREATEST(
                COALESCE(p50_prep_completed_after_estimated_partner_prep_end_minutes, -999),
                COALESCE(p50_load_completed_after_estimated_load_end_minutes, -999),
                COALESCE(p50_launch_after_estimated_flight_start_minutes, -999),
                COALESCE(p50_delivered_after_delivery_eta_end_minutes, -999)
             ) >= 5
            THEN 'ETA-deadline/timeline-miss candidate'
        WHEN COALESCE(day_share_of_group_loss, 0) >= 0.35
            THEN 'Spike concentration candidate'
        ELSE 'Mixed/needs case-file review'
    END AS story_type_candidate
FROM with_labels
)
SELECT
    with_story.*,
    CASE
        WHEN delivered_rows < 3
          OR loss_coverage_quality_label = 'Low'
            THEN 'Low'
        WHEN COALESCE(partner_pickup_task_coverage_rate, 0) < 0.50
            THEN 'Medium-low'
        WHEN loss_coverage_quality_label = 'High'
         AND delivered_rows >= 5
         AND story_type_candidate <> 'Mixed/needs case-file review'
            THEN 'Medium-high'
        WHEN story_type_candidate <> 'Mixed/needs case-file review'
            THEN 'Medium'
        ELSE 'Medium-low'
    END AS story_confidence_label
FROM with_story
ORDER BY local_order_date, total_known_mart_eta_loss_minutes DESC;

CREATE OR REPLACE TEMPORARY VIEW p2_step_timing_loss_delivery_case_file AS
SELECT
    TO_DATE(m.time_order_created_local) AS local_order_date,
    m.delivery_id,
    m.delivery_intent_id,
    m.order_id,
    m.mission_id,
    m.vehicle_id,
    m.partner_site_id,
    m.partner_name,
    m.partner_site_name,
    m.zipline_site_name,
    m.partner_site_timezone,
    m.loading_type_label,
    m.order_placement_type_candidate,
    CASE
        WHEN m.order_placement_type_candidate = 'Integration'
            THEN 'Integrated w/ Runner'
        WHEN m.order_placement_type_candidate = 'Tablet'
         AND COALESCE(m.is_partner_loaded, FALSE) = TRUE
         AND m.loading_type_label IN ('ZIPPING_POINT', 'DRONE_LOADING')
            THEN 'Tablet + Partner Loading'
        WHEN m.order_placement_type_candidate = 'Tablet'
            THEN 'Tablet + Runner'
        WHEN COALESCE(m.is_partner_loaded, FALSE) = TRUE
         AND m.loading_type_label IN ('ZIPPING_POINT', 'DRONE_LOADING')
            THEN 'Human API + Partner Loading'
        ELSE 'Human API w/ Runner'
    END AS workflow_process_path,
    m.is_partner_loaded,
    m.can_load_from_dock,
    m.prep_flow_variant,
    m.load_operator_user_id,
    m.portal_user_id,
    m.pick_completed_by_user_id,
    m.prep_completed_by_user_id,

    m.order_id_row_count_in_base,
    m.delivery_intent_id_row_count_in_base,
    m.delivery_id_row_count_in_base,
    m.mission_id_row_count_in_base,
    m.has_duplicate_order_id,
    m.has_duplicate_delivery_intent_id,
    (m.has_duplicate_order_id OR m.has_duplicate_delivery_intent_id)
        AS has_duplicate_order_or_intent,

    m.time_order_created_local,
    m.time_order_placing_started_local,
    m.time_order_placing_completed_local,
    m.time_prep_completed_local,
    m.time_partner_pickup_started_local,
    m.time_partner_pickup_arrived_local,
    m.time_partner_pickup_completed_local,
    m.time_ready_to_load_candidate_local,
    m.time_load_started_local,
    m.time_began_preflight_local,
    m.time_launched_local,
    m.time_load_completed_local,
    m.time_delivery_attempted_local,
    m.time_delivered_local,
    m.time_zipping_point_selected_local,
    m.time_zipping_point_pickup_start_local,
    m.time_zipping_point_pickup_end_local,

    m.time_estimated_partner_prep_start_local,
    m.time_estimated_partner_prep_end_local,
    m.time_estimated_pick_start_local,
    m.time_estimated_pick_end_local,
    m.time_estimated_prep_start_local,
    m.time_estimated_prep_end_local,
    m.time_estimated_load_start_local,
    m.time_estimated_load_end_local,
    m.time_estimated_flight_start_local,
    m.time_estimated_flight_end_local,
    m.time_delivery_eta_start_local,
    m.time_delivery_eta_end_local,
    m.time_delivery_eta_midpoint_local,
    m.time_prep_deadline_local,

    m.order_created_to_order_placing_started_minutes,
    m.manual_order_placement_minutes,
    m.order_to_prep_completed_minutes,
    m.partner_pickup_started_to_arrived_minutes,
    m.partner_pickup_arrived_to_completed_minutes,
    m.ready_to_load_to_load_started_minutes,
    m.ready_to_load_to_load_completed_minutes,
    m.load_started_to_completed_minutes,
    m.load_completed_to_preflight_minutes,
    m.preflight_to_launch_minutes,
    m.launch_to_attempted_minutes,
    m.order_to_delivered_minutes,

    m.prep_completed_after_estimated_partner_prep_end_minutes,
    m.prep_completed_after_prep_deadline_minutes,
    m.pickup_completed_after_estimated_pick_end_minutes,
    m.load_started_after_estimated_load_start_minutes,
    m.load_completed_after_estimated_load_end_minutes,
    m.launch_after_estimated_flight_start_minutes,
    m.delivery_attempted_after_estimated_flight_end_minutes,
    m.delivered_after_delivery_eta_end_minutes,

    m.estimate_partner_prep_minutes,
    m.estimate_load_minutes,
    m.estimate_flight_minutes,
    m.duration_over_partner_prep_estimate_minutes,
    m.duration_over_load_estimate_minutes,
    m.duration_over_flight_estimate_minutes,

    m.mart_partner_prep_eta_loss_minutes_raw,
    m.mart_partner_prep_eta_loss_minutes_for_total,
    m.exceeded_pick_estimate_by_minutes AS mart_pick_eta_loss_minutes_raw,
    m.exceeded_prep_estimate_by_minutes AS mart_prep_eta_loss_minutes_raw,
    m.mart_load_eta_loss_minutes_raw,
    m.mart_load_eta_loss_minutes_for_total,
    m.mart_preflight_eta_loss_minutes_raw,
    m.mart_preflight_eta_loss_minutes_for_total,
    m.mart_delivery_eta_loss_minutes_raw,
    m.mart_delivery_eta_loss_minutes_for_total,
    m.mart_known_eta_loss_minutes_for_total AS total_known_mart_eta_loss_minutes,

    t.partner_pickup_task_count,
    t.load_task_count,
    t.place_order_task_count,
    t.unload_task_count,
    t.task_exception_count,
    t.task_partner_pickup_created_local,
    t.task_partner_pickup_claimed_local,
    t.task_partner_pickup_arrived_local,
    t.task_partner_pickup_completed_local,
    t.task_partner_pickup_due_local,
    t.task_partner_pickup_claimed_by_user_id,
    t.task_partner_pickup_completed_by_user_id,
    t.task_load_created_local,
    t.task_load_claimed_local,
    t.task_load_completed_local,
    t.task_load_due_local,
    t.task_load_claimed_by_user_id,
    t.task_load_completed_by_user_id,
    t.task_place_order_claimed_local,
    t.task_place_order_completed_local,
    t.task_unload_claimed_local,
    t.task_unload_completed_local,
    t.task_pickup_claimed_to_arrived_minutes,
    t.task_pickup_arrived_to_completed_minutes,
    t.task_pickup_claimed_to_completed_minutes,
    t.task_pickup_claimed_after_prep_completed_minutes,
    t.task_pickup_arrived_to_prep_completed_minutes,
    t.task_pickup_completed_after_prep_completed_minutes,
    t.task_pickup_completed_after_ready_to_load_minutes,
    t.task_load_claimed_to_completed_minutes,
    t.task_load_claimed_after_delivery_load_started_minutes,
    t.task_load_completed_after_delivery_load_completed_minutes,
    t.task_cause_event_type,
    t.task_cause_error,
    t.task_cause_error_category,
    t.task_mission_processing_error,

    m.delivery_status,
    m.delivery_outcome,
    m.delivery_intent_status,
    m.delivery_intent_outcome,
    m.delay_reason,
    m.downtime_during_order,
    m.downtime_event_ids,
    m.downtime_reasons,
    m.did_have_zipping_point_loading_failure,
    m.zipping_point_loading_status,
    m.did_zipping_point_droid_left_behind,
    m.time_portal_app_failure_local,
    m.portal_app_failure_reason,
    m.portal_app_errors,
    m.time_failed_local,
    m.delivery_cancellation_reason,
    m.delivery_failure_reason,
    m.cancellation_reason_category,
    m.cancellation_reason,
    m.unsuccessful_reason
FROM p2_step_timing_loss_metrics m
LEFT JOIN p2_step_timing_task_delivery_summary t
    ON m.delivery_id = t.delivery_id
WHERE m.is_delivered
ORDER BY
    local_order_date,
    total_known_mart_eta_loss_minutes DESC,
    delivery_id;

CREATE OR REPLACE TEMPORARY VIEW p2_fulfillment_operator_lookup AS
WITH operator_ids AS (
    SELECT DISTINCT NULLIF(TRIM(user_id), '') AS user_id
    FROM (
        SELECT load_operator_user_id AS user_id
        FROM p2_step_timing_loss_delivery_case_file
        UNION ALL
        SELECT portal_user_id AS user_id
        FROM p2_step_timing_loss_delivery_case_file
        UNION ALL
        SELECT pick_completed_by_user_id AS user_id
        FROM p2_step_timing_loss_delivery_case_file
        UNION ALL
        SELECT prep_completed_by_user_id AS user_id
        FROM p2_step_timing_loss_delivery_case_file
        UNION ALL
        SELECT task_partner_pickup_claimed_by_user_id AS user_id
        FROM p2_step_timing_loss_delivery_case_file
        UNION ALL
        SELECT task_partner_pickup_completed_by_user_id AS user_id
        FROM p2_step_timing_loss_delivery_case_file
        UNION ALL
        SELECT task_load_claimed_by_user_id AS user_id
        FROM p2_step_timing_loss_delivery_case_file
        UNION ALL
        SELECT task_load_completed_by_user_id AS user_id
        FROM p2_step_timing_loss_delivery_case_file
    )
    WHERE NULLIF(TRIM(user_id), '') IS NOT NULL
)
SELECT
    operator_ids.user_id,
    operators.full_name
FROM operator_ids
LEFT JOIN BIZ.DBT.DIM_FULFILLMENT_OPERATORS AS operators
    ON operator_ids.user_id = operators.user_id;

CREATE OR REPLACE TEMPORARY VIEW p2_step_timing_loss_top_delivery_examples AS
WITH top_groups AS (
    SELECT
        partner_site_name,
        partner_name,
        loading_type_label,
        order_placement_type_candidate
    FROM p2_step_timing_loss_top_group_rankings
    ORDER BY total_known_mart_eta_loss_minutes DESC
    LIMIT 10
)
,
ranked_deliveries AS (
    SELECT
        ROW_NUMBER() OVER (
            PARTITION BY
                m.partner_site_name,
                m.partner_name,
                m.loading_type_label,
                m.order_placement_type_candidate
            ORDER BY
                m.mart_known_eta_loss_minutes_for_total DESC,
                m.time_order_created_local DESC,
                m.delivery_id
        ) AS delivery_loss_rank,
        m.delivery_id,
        m.delivery_intent_id,
        m.order_id,
        m.mission_id,
        m.partner_name,
        m.partner_site_name,
        m.loading_type_label,
        m.order_placement_type_candidate,
        m.load_operator_user_id,
        m.time_order_created_local,
        m.time_delivered_local,
        m.order_to_delivered_minutes,
        m.mart_partner_prep_eta_loss_minutes_raw,
        m.mart_partner_prep_eta_loss_minutes_for_total,
        m.mart_load_eta_loss_minutes_raw,
        m.mart_load_eta_loss_minutes_for_total,
        m.mart_preflight_eta_loss_minutes_raw,
        m.mart_preflight_eta_loss_minutes_for_total,
        m.mart_delivery_eta_loss_minutes_raw,
        m.mart_delivery_eta_loss_minutes_for_total,
        m.mart_known_eta_loss_minutes_for_total AS total_known_mart_eta_loss_minutes,
        m.delivery_status,
        m.delivery_outcome,
        m.delivery_intent_status,
        m.delivery_intent_outcome,
        m.delay_reason,
        m.downtime_during_order,
        m.downtime_reasons,
        m.delivery_cancellation_reason,
        m.delivery_failure_reason,
        m.cancellation_reason_category,
        m.cancellation_reason,
        m.unsuccessful_reason
    FROM p2_step_timing_loss_metrics m
    JOIN top_groups tg
        ON m.partner_site_name = tg.partner_site_name
       AND m.partner_name = tg.partner_name
       AND m.loading_type_label = tg.loading_type_label
       AND m.order_placement_type_candidate = tg.order_placement_type_candidate
    WHERE m.is_delivered
)
SELECT
    *
FROM ranked_deliveries
WHERE delivery_loss_rank <= 5
ORDER BY
    partner_site_name,
    loading_type_label,
    order_placement_type_candidate,
    delivery_loss_rank;

CREATE OR REPLACE TEMPORARY VIEW p2_step_timing_loss_operator_drilldown AS
WITH grouped AS (
    SELECT
        load_operator_user_id,
        partner_site_name,
        partner_name,
        loading_type_label,
        order_placement_type_candidate,

        COUNT(*) AS delivered_rows,
        SUM(mart_known_eta_loss_minutes_for_total) AS total_known_mart_eta_loss_minutes,
        SUM(mart_partner_prep_eta_loss_minutes_for_total) AS total_partner_prep_eta_loss_minutes,
        SUM(mart_load_eta_loss_minutes_for_total) AS total_load_eta_loss_minutes,
        SUM(mart_preflight_eta_loss_minutes_for_total) AS total_preflight_eta_loss_minutes,
        SUM(mart_delivery_eta_loss_minutes_for_total) AS total_delivery_eta_loss_minutes,

        PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY load_started_to_completed_minutes)
            AS p50_load_started_to_completed_minutes,
        PERCENTILE_CONT(0.9) WITHIN GROUP (ORDER BY load_started_to_completed_minutes)
            AS p90_load_started_to_completed_minutes,
        PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY ready_to_load_to_load_completed_minutes)
            AS p50_ready_to_load_to_load_completed_minutes,
        PERCENTILE_CONT(0.9) WITHIN GROUP (ORDER BY ready_to_load_to_load_completed_minutes)
            AS p90_ready_to_load_to_load_completed_minutes,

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
      AND load_operator_user_id IS NOT NULL
    GROUP BY 1, 2, 3, 4, 5
    HAVING COUNT(*) >= 10
)
,
with_rates AS (
    SELECT
        grouped.*,
        total_known_mart_eta_loss_minutes / NULLIF(delivered_rows, 0)
            AS loss_minutes_per_delivered_delivery,
        partner_prep_raw_null_count / NULLIF(partner_prep_loss_eligible_count, 0)
            AS partner_prep_raw_null_rate,
        load_raw_null_count / NULLIF(load_loss_eligible_count, 0)
            AS load_raw_null_rate,
        preflight_raw_null_count / NULLIF(preflight_loss_eligible_count, 0)
            AS preflight_raw_null_rate,
        delivery_eta_raw_null_count / NULLIF(delivery_eta_loss_eligible_count, 0)
            AS delivery_eta_raw_null_rate
    FROM grouped
)
SELECT
    load_operator_user_id,
    partner_site_name,
    partner_name,
    loading_type_label,
    order_placement_type_candidate,
    delivered_rows,
    total_known_mart_eta_loss_minutes,
    loss_minutes_per_delivered_delivery,
    p50_load_started_to_completed_minutes,
    p90_load_started_to_completed_minutes,
    p50_ready_to_load_to_load_completed_minutes,
    p90_ready_to_load_to_load_completed_minutes,
    total_partner_prep_eta_loss_minutes,
    total_load_eta_loss_minutes,
    total_preflight_eta_loss_minutes,
    total_delivery_eta_loss_minutes,
    partner_prep_loss_eligible_count,
    partner_prep_raw_null_count,
    partner_prep_raw_null_rate,
    load_loss_eligible_count,
    load_raw_null_count,
    load_raw_null_rate,
    preflight_loss_eligible_count,
    preflight_raw_null_count,
    preflight_raw_null_rate,
    delivery_eta_loss_eligible_count,
    delivery_eta_raw_null_count,
    delivery_eta_raw_null_rate,
    CASE
        WHEN IFF(COALESCE(partner_prep_raw_null_rate, 1) > 0.60, 1, 0)
           + IFF(COALESCE(load_raw_null_rate, 1) > 0.60, 1, 0)
           + IFF(COALESCE(preflight_raw_null_rate, 1) > 0.60, 1, 0)
           + IFF(COALESCE(delivery_eta_raw_null_rate, 1) > 0.60, 1, 0) > 0
            THEN 'Low'
        WHEN IFF(COALESCE(partner_prep_raw_null_rate, 1) <= 0.25, 1, 0)
           + IFF(COALESCE(load_raw_null_rate, 1) <= 0.25, 1, 0)
           + IFF(COALESCE(preflight_raw_null_rate, 1) <= 0.25, 1, 0)
           + IFF(COALESCE(delivery_eta_raw_null_rate, 1) <= 0.25, 1, 0) >= 3
            THEN 'High'
        ELSE 'Medium'
    END AS loss_coverage_quality_label
FROM with_rates
ORDER BY total_known_mart_eta_loss_minutes DESC, delivered_rows DESC;
