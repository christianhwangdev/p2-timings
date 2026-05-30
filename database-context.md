# Zipline P2 Step Timing Database Context

Last updated: 2026-05-04.

Database and modeling-state handoff for the P2 restaurant step-timing repo. It documents warehouse sources, SQL view responsibilities, export contracts, dashboard data dependencies, and modeling decisions that future agents should preserve.

Read with:

```text
README.md
project-boundariess.md
```

Optional supporting docs:

```text
docs/assumptions.md
docs/open_questions.md
```

## Objective And Grain

Current analytic question:

```text
Where did actual wall-clock time go, and which modeled workflow steps exceeded fixed operating targets?
```

Keep that separate from mart ETA-timeline loss:

```text
Which estimated schedule checkpoints were missed?
```

Common source filter:

```sql
ps.partner_vertical = 'RESTAURANT'
AND d.order_type = 'Live'
```

The delivery-created UTC export window is injected by `run_manager_view.py`, not
hard-coded in the SQL files. The runner defaults to a rolling recent-history
window and supports `--source-start-date`, `--source-end-date`, and
`--full-refresh` for wider cache refreshes.

Primary grains:

| Grain | Meaning |
| --- | --- |
| `delivery_id` / `mission_id` | Execution and timing grain. |
| `order_id` / `delivery_intent_id` | Customer-impact rollups and duplicate checks. |
| `delivery_id` + `step_key` | Workflow step timing ledger grain. |

The selected-delivery dashboard uses delivered rows from the case file:

```sql
WHERE m.is_delivered
```

## Source Tables

| Source | Alias | Role |
| --- | --- | --- |
| `BIZ.DBT.FCT_P2_DELIVERIES` | `d` | Delivery spine, loading/flight/delivery timestamps, status, loading operator context, exception fields. |
| `BIZ.DBT.FCT_P2_DELIVERY_INTENTS` | `di` | Order creation, prep, pickup, estimates, ETA windows, delay/downtime context, prep/pick actors. |
| `BIZ.DBT.DIM_PARTNER_SITES` | `ps` | Restaurant filter, order-path candidate, partner-loading config, prep target config. |
| `BIZ.DBT.FCT_FULFILLMENT_TASKS` | `t` | Pickup/load/place-order/unload task lifecycle timestamps, actor IDs, and task errors. |
| `BIZ.DBT.P2_RUNNERS_APP_EVENTS` | n/a | Future runner-event detail if task timing is insufficient; not loaded by current exports. |
| `BIZ.DBT.FCT_P2_MISSION_FLIGHT` | n/a | Future flight/off-nominal interpretation; not loaded by current exports. |
| `DBT_ANALYTICS.OFF_NOMINAL_TAGS`, `DBT_NOD.ORDER_OFF_NOMINALS` | n/a | Optional future enrichment; not loaded by current exports. |

Do not run broad table discovery unless a specific field or join fails.

## Important Source Fields

`BIZ.DBT.DIM_PARTNER_SITES`:

```text
PARTNER_SITE_ID, PARTNER_VERTICAL, ZIPLINE_SITE_NAME, ORDER_INTEGRATION,
ENABLE_MERCHANT_TABLET, PREP_FLOW_VARIANT, IS_PARTNER_LOADED,
CAN_LOAD_FROM_DOCK, PARTNER_PREP_TIME_MINUTES
```

`PARTNER_PREP_TIME_MINUTES` feeds `vendor_dependent_partner_prep_config` target rows. Classification from this table is candidate context, not an approved production dimension.

`BIZ.DBT.FCT_P2_DELIVERIES`:

```text
DELIVERY_ID, DELIVERY_INTENT_ID, ORDER_ID, MISSION_ID, VEHICLE_ID,
PARTNER_SITE_ID, PARTNER_NAME, PARTNER_SITE_NAME, ZIPLINE_SITE_NAME,
PARTNER_SITE_TIMEZONE, LOADING_TYPE_LABEL, ORDER_TYPE,
DELIVERY_STATUS, DELIVERY_OUTCOME,
TIME_DELIVERY_CREATED_UTC, TIME_DELIVERY_CREATED_LOCAL,
TIME_READY_TO_LOAD_UTC, TIME_LOAD_STARTED_LOCAL, TIME_LOAD_COMPLETED_LOCAL,
TIME_BEGAN_PREFLIGHT_LOCAL, TIME_LAUNCHED_LOCAL,
TIME_DELIVERY_ATTEMPTED_UTC, TIME_DELIVERED_LOCAL,
TIME_ZIPPING_POINT_SELECTED_UTC, TIME_ZIPPING_POINT_PICKUP_START_UTC,
TIME_ZIPPING_POINT_PICKUP_END_UTC, LOADED_BY_USER_ID, PORTAL_USER_ID,
DELIVERY_CANCELLATION_REASON, DELIVERY_FAILURE_REASON,
ZIPPING_POINT_LOADING_STATUS, DID_ZIPPING_POINT_DROID_LEFT_BEHIND,
TIME_PORTAL_APP_FAILURE_UTC, PORTAL_APP_FAILURE_REASON, PORTAL_APP_ERRORS,
TIME_FAILED_UTC
```

`TIME_READY_TO_LOAD_UTC` is the current candidate for loading option availability. Keep the cautious exported name:

```text
time_ready_to_load_candidate_local
```

Current conversion pattern:

```sql
CONVERT_TIMEZONE(
  COALESCE(d.partner_site_timezone, 'UTC'),
  d.time_ready_to_load_utc
)::TIMESTAMP_NTZ AS time_ready_to_load_candidate_local
```

`TIME_DELIVERY_ATTEMPTED_LOCAL` is not assumed to exist; current SQL converts UTC:

```sql
CONVERT_TIMEZONE(
  d.partner_site_timezone,
  d.time_delivery_attempted_utc
)::TIMESTAMP_NTZ AS time_delivery_attempted_local
```

`LOADED_BY_USER_ID` exports as `load_operator_user_id`. It is loading context, not full runner identity.

`BIZ.DBT.FCT_P2_DELIVERY_INTENTS`:

```text
DELIVERY_INTENT_ID, ORDER_ID, DELIVERY_INTENT_STATUS, DELIVERY_INTENT_OUTCOME,
TIME_ORDER_CREATED_LOCAL, TIME_ORDER_PLACING_STARTED_LOCAL,
TIME_ORDER_PLACING_COMPLETED_LOCAL, TIME_PREP_COMPLETED_LOCAL,
TIME_PARTNER_PICKUP_STARTED_LOCAL, TIME_PARTNER_PICKUP_ARRIVED_LOCAL,
TIME_PARTNER_PICKUP_COMPLETED_LOCAL,
ESTIMATE_PARTNER_PREP_SECONDS, ESTIMATE_PICK_SECONDS, ESTIMATE_PREP_SECONDS,
ESTIMATE_LOAD_SECONDS, ESTIMATE_FLIGHT_SECONDS,
TIME_ESTIMATED_PARTNER_PREP_START_LOCAL,
TIME_ESTIMATED_PARTNER_PREP_END_LOCAL,
TIME_ESTIMATED_PICK_START_LOCAL, TIME_ESTIMATED_PICK_END_LOCAL,
TIME_ESTIMATED_PREP_START_LOCAL, TIME_ESTIMATED_PREP_END_LOCAL,
TIME_ESTIMATED_LOAD_START_LOCAL, TIME_ESTIMATED_LOAD_END_LOCAL,
TIME_ESTIMATED_FLIGHT_START_LOCAL, TIME_ESTIMATED_FLIGHT_END_LOCAL,
TIME_DELIVERY_ETA_START_LOCAL, TIME_DELIVERY_ETA_END_LOCAL,
TIME_DELIVERY_ETA_MIDPOINT_LOCAL, TIME_PREP_DEADLINE_UTC,
PICK_COMPLETED_BY_USER_ID, PREP_COMPLETED_BY_USER_ID,
DELAY_REASON, DOWNTIME_DURING_ORDER, DOWNTIME_EVENT_IDS, DOWNTIME_REASONS,
DID_HAVE_ZIPPING_POINT_LOADING_FAILURE,
CANCELLATION_REASON_CATEGORY, CANCELLATION_REASON, UNSUCCESSFUL_REASON,
EXCEEDED_PARTNER_PREP_ESTIMATE_BY_MINUTES,
EXCEEDED_PICK_ESTIMATE_BY_MINUTES, EXCEEDED_PREP_ESTIMATE_BY_MINUTES,
EXCEEDED_LOAD_ESTIMATE_BY_MINUTES, EXCEEDED_PREFLIGHT_ESTIMATE_BY_MINUTES,
MISSED_DELIVERY_ETA_BY_MINUTES
```

Mart ETA fields are schedule-impact context. They are not workflow fixed targets and never draw the blue ideal path.

`BIZ.DBT.FCT_FULFILLMENT_TASKS`:

```text
ID, TYPE, DELIVERY_ID, DELIVERY_INTENT_ID, ORDER_ID,
CLAIMED_BY_USER_ID, COMPLETED_BY_USER_ID,
CREATED_AT_UTC, CLAIMED_AT_UTC, PARTNER_SITE_ARRIVED_AT_UTC,
COMPLETED_AT_UTC, CANCELED_AT_UTC, DUE_AT_UTC,
ZIPPING_POINT_SELECTED_AT_UTC,
CAUSE_EVENT_TYPE, CAUSE_ERROR, CAUSE_ERROR_CATEGORY,
MISSION_PROCESSING_ERROR
```

Task types used:

```text
PARTNER_PICKUP, LOAD, PLACE_ORDER, UNLOAD_ZIP, UNLOAD_AUTOKIOSK
```

Task fields exported to the case file include counts, timestamps, actor IDs, timing diagnostics, and cause/error context:

```text
partner_pickup_task_count, load_task_count, place_order_task_count,
unload_task_count, task_exception_count,
task_partner_pickup_created_local, task_partner_pickup_claimed_local,
task_partner_pickup_arrived_local, task_partner_pickup_completed_local,
task_partner_pickup_due_local,
task_partner_pickup_claimed_by_user_id,
task_partner_pickup_completed_by_user_id,
task_load_created_local, task_load_claimed_local, task_load_completed_local,
task_load_due_local, task_load_claimed_by_user_id, task_load_completed_by_user_id,
task_place_order_claimed_local, task_place_order_completed_local,
task_unload_claimed_local, task_unload_completed_local,
task_pickup_claimed_to_arrived_minutes,
task_pickup_arrived_to_completed_minutes,
task_pickup_claimed_to_completed_minutes,
task_pickup_claimed_after_prep_completed_minutes,
task_pickup_arrived_to_prep_completed_minutes,
task_pickup_completed_after_prep_completed_minutes,
task_pickup_completed_after_ready_to_load_minutes,
task_load_claimed_to_completed_minutes,
task_load_claimed_after_delivery_load_started_minutes,
task_load_completed_after_delivery_load_completed_minutes,
task_cause_event_type, task_cause_error, task_cause_error_category,
task_mission_processing_error
```

## Classification Fields

Order placement candidate:

```sql
CASE
  WHEN ps.order_integration IS NOT NULL THEN 'Integration'
  WHEN COALESCE(ps.enable_merchant_tablet, FALSE) = TRUE THEN 'Tablet'
  ELSE 'Human API / Manual'
END AS order_placement_type_candidate
```

Workflow process path:

```sql
CASE
  WHEN order_placement_type_candidate = 'Integration'
    THEN 'Integrated w/ Runner'
  WHEN order_placement_type_candidate = 'Tablet'
   AND COALESCE(is_partner_loaded, FALSE) = TRUE
   AND loading_type_label IN ('ZIPPING_POINT', 'DRONE_LOADING')
    THEN 'Tablet + Partner Loading'
  WHEN order_placement_type_candidate = 'Tablet'
    THEN 'Tablet + Runner'
  WHEN COALESCE(is_partner_loaded, FALSE) = TRUE
   AND loading_type_label IN ('ZIPPING_POINT', 'DRONE_LOADING')
    THEN 'Human API + Partner Loading'
  ELSE 'Human API w/ Runner'
END AS workflow_process_path
```

Current classification cautions:

- Integration wins over Tablet flags.
- Tablet order-sent and acknowledgement timestamps are still missing or incomplete.
- Human API / Manual uses order-placing timestamps when present.
- Partner loading only applies to partner-loaded `ZIPPING_POINT` and `DRONE_LOADING` rows under current logic.

## SQL Pipeline

`run_manager_view.py` creates temporary views in one Snowflake session, in this exact order:

It first injects the configured `d.time_delivery_created_utc` export window into
the source-spine SQL files. The Streamlit dashboard reads the resulting local
CSV cache and does not issue warehouse queries during page interaction.

| Step | SQL file | Main output responsibility |
| --- | --- | --- |
| 1 | `sql/01_base_deliveries.sql` | `p2_step_timing_base_deliveries`: one row per delivery/mission; joins delivery, intent, site; applies source filter; derives classifications; localizes UTC fields; preserves status, delay, downtime, exception, operator, and duplicate-count context. |
| 2 | `sql/02_delivery_segments.sql` | `p2_step_timing_delivery_segments`: valid endpoint-to-endpoint actual durations and actual-vs-estimate diagnostic fields. |
| 3 | `sql/03_segment_quality_flags.sql` | `p2_step_timing_segment_quality_flags`: delivered/failed/cancelled, duplicate IDs, endpoint validity, and loading-path applicability. |
| 4 | `sql/04_loss_metrics.sql` | `p2_step_timing_loss_metrics`: raw mart ETA-loss fields, eligible additive mart loss fields, total known mart ETA-timeline loss, and separate diagnostic estimate deltas. |
| 5 | `sql/05_summary_queries.sql` | Manager aggregate summary views. |
| 6 | `sql/06_manager_drilldowns.sql` | `p2_step_timing_task_delivery_summary`, `p2_step_timing_loss_delivery_case_file`, top examples, operator drilldowns, coverage exports. |
| 7 | `sql/07_workflow_step_definitions.sql` | `p2_workflow_step_definitions`: one row per modeled workflow/loading/step with event mappings, targets, confidence, and notes. |
| 8 | `sql/08_workflow_step_timing_ledger.sql` | `p2_workflow_step_timing_ledger`: one row per delivery and modeled workflow step with resolved actuals, target status, overrun, and ideal path fields. |
| 9 | `sql/09_workflow_step_rollups.sql` | Step/group rollups and workflow model coverage audits. |
| 10 | `sql/10_workflow_validation_audits.sql` | Overlap audits and invalid-event-order examples. |

Important duration fields from `sql/02_delivery_segments.sql`:

```text
order_created_to_order_placing_started_minutes
manual_order_placement_minutes
order_to_prep_completed_minutes
partner_pickup_started_to_arrived_minutes
partner_pickup_arrived_to_completed_minutes
ready_to_load_to_load_started_minutes
ready_to_load_to_load_completed_minutes
load_started_to_completed_minutes
load_completed_to_preflight_minutes
preflight_to_launch_minutes
launch_to_attempted_minutes
order_to_delivered_minutes
```

## Case File Contract

`outputs/p2_step_timing_loss_delivery_case_file.csv` is the dashboard primary file.

Grain:

```text
one row per completed delivery
```

Column groups:

| Group | Examples |
| --- | --- |
| Identifiers | `local_order_date`, `delivery_id`, `delivery_intent_id`, `order_id`, `mission_id`, `vehicle_id`, `partner_site_id`. |
| Restaurant/workflow attributes | `partner_name`, `partner_site_name`, `zipline_site_name`, `partner_site_timezone`, `loading_type_label`, `order_placement_type_candidate`, `workflow_process_path`, `is_partner_loaded`, `can_load_from_dock`, `prep_flow_variant`. |
| User IDs | `load_operator_user_id`, `portal_user_id`, `pick_completed_by_user_id`, `prep_completed_by_user_id`, pickup/load task actor IDs. |
| Duplicate checks | Row counts and duplicate booleans for `order_id`, `delivery_intent_id`, `delivery_id`, `mission_id`. |
| Actual timestamps | Order, placing, prep, pickup, ready-to-load candidate, load, preflight, launch, attempted, delivered, zipping point, portal failure, failed timestamps. |
| Estimate and ETA timestamps | Estimated partner prep, pick, prep, load, flight windows, delivery ETA window, prep deadline. |
| Actual segment minutes | Delivery segments listed above. |
| Actual-vs-estimate diagnostics | Prep, pick, load, flight, delivery ETA deltas and estimate duration fields. |
| Mart ETA loss fields | Raw and eligible-for-total mart loss fields plus `total_known_mart_eta_loss_minutes`. |
| Fulfillment task context | Task counts, timestamps, actor IDs, timing diagnostics, cause/error fields. |
| Status/exception context | Delivery/intent status/outcome, delay/downtime, zipping point, portal failure, cancellation, failure, unsuccessful reason fields. |

## Workflow Definitions Contract

`p2_workflow_step_definitions` columns:

```text
workflow_path, order_placement_path, loading_type_label,
is_partner_loading_process, step_sequence, step_key, step_label,
comparability_group, start_event_name, end_event_name,
target_minutes_default, target_type, include_in_target_overrun,
source_confidence, notes
```

Supported paths:

```text
Integrated w/ Runner
Human API w/ Runner
Tablet + Runner
Human API + Partner Loading
Tablet + Partner Loading
```

Supported loading types:

```text
KIOSK_PORTAL
ZIPPING_POINT
DRONE_LOADING
```

Current mapping decisions:

- Tablet + Runner uses `time_prep_completed_local -> time_partner_pickup_arrived_local` for `Partner prep complete to runner on site`.
- Runner-arrival steps allow early/late semantics and clamp negative actual minutes to zero for target-overrun math.
- `max_prep_completed_pickup_arrived` is used where the workflow starts only after both prep completion and runner arrival.
- Kiosk loaded-to-takeoff uses `time_load_completed_local -> time_launched_local`.
- Zipping Point loaded-to-picked-up uses `time_load_completed_local -> time_zipping_point_pickup_end_local`.
- Drone Loading summon/pickup steps are low-confidence candidates using load started/completed fields.
- Final delivery-flight targets are TBD and excluded from target overrun.

## Workflow Ledger Contract

`outputs/p2_workflow_step_timing_ledger.csv` is the dashboard workflow target file.

Grain:

```text
one row per delivery_id / modeled workflow step
```

Important columns:

```text
delivery_id, delivery_intent_id, order_id, mission_id,
partner_site_name, loading_type_label,
order_placement_type_candidate, workflow_process_path,
step_sequence, workflow_path, order_placement_path, step_key, step_label,
comparability_group, start_event_name, end_event_name,
target_minutes_default, target_type, include_in_target_overrun,
source_confidence, notes,
start_event_is_mapped, end_event_is_mapped,
start_timestamp_local, end_timestamp_local,
timestamp_status, actual_minutes, target_minutes, actual_minutes_for_target,
target_status, step_target_overrun_minutes,
high_confidence_step_target_overrun_minutes,
target_overrun_minutes, caveat,
actual_start_ts, actual_end_ts,
actual_start_elapsed_minutes, actual_end_elapsed_minutes,
actual_duration_minutes, target_duration_minutes,
ideal_start_elapsed_minutes, ideal_end_elapsed_minutes, ideal_duration_minutes
```

Status values:

```text
timestamp_status: missing_event_mapping, missing_timestamp, valid_early_or_late, invalid_event_order, valid
target_status: tbd_target, not_in_target_overrun, missing_or_invalid_actual, missing_target, target_computable
```

Target path rules:

- Sort selected delivery ledger rows by `step_sequence`, then `step_key`.
- Use `target_minutes` for configured target steps.
- Keep missing/TBD rows visible.
- Do not use `TIME_ESTIMATED_*` fields.
- Do not use mart ETA-loss fields.
- Final `delivery_flight` rows with TBD target may use observed final-leg duration for visible blue-line continuity only.

## Exported Files

Current exports:

```text
outputs/p2_step_timing_loss_manager_top10.csv
outputs/p2_step_timing_loss_top_group_rankings.csv
outputs/p2_step_timing_loss_top_group_daily_trend.csv
outputs/p2_step_timing_loss_top_delivery_examples.csv
outputs/p2_step_timing_loss_delivery_case_file.csv
outputs/p2_fulfillment_operator_lookup.csv
outputs/p2_step_timing_loss_operator_drilldown.csv
outputs/p2_step_timing_loss_coverage_by_partner_site.csv
outputs/p2_step_timing_loss_top_site_segment_breakdown.csv
outputs/p2_workflow_step_timing_group_rollup.csv
outputs/p2_workflow_step_timing_step_rollup.csv
outputs/p2_workflow_step_timing_audit.csv
outputs/p2_workflow_step_timing_overlap_audit.csv
outputs/p2_workflow_step_timing_overlap_group_rollup.csv
outputs/p2_workflow_invalid_event_order_examples.csv
outputs/p2_workflow_step_timing_ledger.csv
outputs/p2_workflow_step_timing_ledger_sample.csv
outputs/p2_step_timing_loss_metadata.json
```

Current dashboard load behavior:

```text
required: p2_step_timing_loss_delivery_case_file.csv
preferred: p2_workflow_step_timing_ledger.csv
fallback: p2_workflow_step_timing_ledger_sample.csv
optional: p2_fulfillment_operator_lookup.csv
optional sidebar metadata: p2_step_timing_loss_metadata.json
```

Rollup/audit exports are useful for validation and future aggregate views, but the Streamlit dashboard primarily uses the case file, workflow ledger, operator lookup, and metadata.

## Dashboard-Derived Timing Fields

`dashboard.py` builds actual red critical-path gaps from the selected case row by sorting these observed events:

```text
time_order_created_local
time_order_placing_started_local
time_order_placing_completed_local
time_partner_pickup_started_local
time_partner_pickup_arrived_local
time_partner_pickup_completed_local
time_ready_to_load_candidate_local
time_prep_completed_local
time_load_started_local
time_began_preflight_local
time_launched_local
time_load_completed_local
time_delivered_local
```

Diagnostic interval overlays:

```text
time_order_created_local -> time_prep_completed_local
time_order_placing_started_local -> time_order_placing_completed_local
time_partner_pickup_started_local -> time_partner_pickup_arrived_local
time_prep_completed_local -> time_partner_pickup_arrived_local
time_partner_pickup_arrived_local -> time_partner_pickup_completed_local
time_prep_completed_local -> time_ready_to_load_candidate_local
time_ready_to_load_candidate_local -> time_load_started_local
time_load_started_local -> time_load_completed_local
time_load_completed_local -> time_launched_local
time_load_completed_local -> time_zipping_point_pickup_end_local
time_began_preflight_local -> time_launched_local
time_launched_local -> time_delivered_local
time_zipping_point_pickup_start_local -> time_zipping_point_pickup_end_local
```

Red path is additive. Diagnostic intervals are overlays and may overlap.

Visible runner/operator fields:

```text
task_partner_pickup_claimed_by_user_id
task_partner_pickup_completed_by_user_id
pick_completed_by_user_id
task_load_claimed_by_user_id
task_load_completed_by_user_id
load_operator_user_id
portal_user_id
prep_completed_by_user_id
```

`p2_fulfillment_operator_lookup` exports the visible user IDs with `full_name` from `BIZ.DBT.DIM_FULFILLMENT_OPERATORS`. The dashboard shows names beside IDs on both the single-delivery and chain-overview pages.

Chain overview page:

```text
required first filter: partner_site_name
removed filter: partner_name / restaurant chain
default secondary filters: Select All for workflow_process_path, loading_type_label, order_placement_type_candidate
```

The page intentionally returns no rows until a restaurant location is selected. It renders coverage checks, typical critical-path profiles, stage distribution, target overrun, event timestamp coverage, runner/operator context, and top delivery examples. It intentionally no longer renders the restaurant-location-by-stage heatmap, and it no longer exposes minimum-delivery, minimum-coverage, or profile-count controls for profile filtering.

Runner / operator review page grain:

```text
user_id + actor_role + delivery_key
```

The page only includes pickup and load actor roles from the case file. It deduplicates a user who appears in multiple source fields for the same role and delivery. The default view is role completion relative to task due time, average pickup/load task time, role timing, and delivery examples. Due-time lateness uses task completion minus task due timestamp. Average pickup time uses `task_pickup_claimed_to_completed_minutes`; average load time uses `task_load_claimed_to_completed_minutes`. These are labeled as operational signals, not runner-caused delay or personal performance scoring, because due/completion timing can reflect dispatch, queueing, restaurant readiness, hardware state, staffing, and workflow constraints. Lookup names can represent people, devices, partner accounts, or system accounts, so `user_id` and source fields remain visible.

Headline ID priority:

```text
Pickup task user: completed-by, then claimed-by, then delivery-intent pick-completed-by
Load task user: completed-by, then claimed-by, then load-operator
Load operator: load_operator_user_id
```

These are actor clues for review, not final accountability.

## Known Modeling Gaps

- Integration order-sent timestamp is not fully mapped.
- Tablet order-sent and acknowledgement timestamps are missing-source in the current ledger.
- Drone Loading summon/pickup mappings are low-confidence placeholders.
- `time_ready_to_load_candidate_local` is strong but still candidate business logic.
- Partner prep target currently uses `PARTNER_PREP_TIME_MINUTES`.
- Actor fields identify task/load context and names, but do not provide approved runner/team attribution.
- Final delivery-flight workflow targets are TBD; the dashboard uses observed final-leg duration for visible continuity only.

## Safe Next Work

Good future improvements:

- Map Integration order-sent exactly.
- Map Tablet order-sent and acknowledgement exactly.
- Validate Drone Loading summon and picked-up events.
- Add group-level rollups of critical-path gap assignment minutes.
- Add focused task evidence for the largest over-target step.
- Add approved operator/team attribution beyond the current fulfillment-operator name lookup.
- Use audit CSVs in the dashboard only when a specific aggregate validation view is needed.

Avoid:

- Restoring retired dashboard snapshots.
- Broad root-cause story labels before signal semantics are validated.
- Treating missing mappings as zero.
- Presenting overlap intervals as additive time.
- Hiding low-confidence, missing-source, or TBD target rows by default.
