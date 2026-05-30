# Zipline P2 Restaurant Step-Timing Analysis

Exploratory Snowflake + Streamlit project for understanding where wall-clock time goes on P2 restaurant deliveries. The current app has three investigation views: single-delivery timeline review, restaurant-location chain overview, and runner/operator review.

This is a debugging and transparency tool. It is not final causal attribution, runner accountability, restaurant blame, or official SLA reporting.

## Quick Start

```bash
git clone https://github.com/christianhwangdev/p2-timings.git
cd p2-timings

python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt

cp snowflake_creds.example snowflake_creds.txt
chmod 600 snowflake_creds.txt

# Refresh the default rolling Snowflake export window when needed.
python run_manager_view.py

# Refresh a specific delivery-created UTC window.
python run_manager_view.py --source-start-date 2026-04-01 --source-end-date 2026-05-05

# Refresh all available warehouse history deliberately.
python run_manager_view.py --full-refresh

# Run the dashboard from existing outputs.
streamlit run dashboard.py --server.address 127.0.0.1 --server.port 8052 --server.headless true
```

If `outputs/` is current, only the Streamlit command is needed. Generated exports
and local credentials are intentionally ignored by Git.

## Core Question

```text
For this selected delivered restaurant order, which exact timestamps explain elapsed time,
and how does that path compare with the workflow fixed-target timing model?
```

The project keeps these timing lenses separate:

| Lens | Source | Additive? | Dashboard role |
| --- | --- | --- | --- |
| Diagnostic intervals | Timestamp spans from `p2_step_timing_loss_delivery_case_file.csv` | No | Hatched overlays that may overlap. |
| Actual critical path | Consecutive observed events sorted by timestamp | Yes | Solid red wall-clock partition from order created to delivered. |
| Workflow fixed-target path | `target_minutes` from `p2_workflow_step_timing_ledger.csv` | Yes, by modeled step sequence | Dashed blue expected operating-target path. |
| Mart ETA-timeline loss | Existing mart estimate/checkpoint fields | No | Schedule-impact context only; never used for the blue target path. |

## Repo Map

| Path | Purpose |
| --- | --- |
| `dashboard.py` | Streamlit app. Loads CSV exports, normalizes names, renders filters, selected-delivery details, chart, timestamp table, and target issue explanations. |
| `run_manager_view.py` | Snowflake export runner. Executes SQL files in one session because views are temporary. |
| `snowflake.py` | Local Snowflake connection helper. |
| `snowflake_creds.example` | Template for the ignored local `snowflake_creds.txt` file. |
| `requirements.txt` | Python dependencies for exports and the Streamlit dashboard. |
| `sql/01_base_deliveries.sql` | Delivery/order/site spine and classification fields. |
| `sql/02_delivery_segments.sql` | Delivery-level actual duration and estimate-difference fields. |
| `sql/03_segment_quality_flags.sql` | Delivered/failed/cancelled, duplicate, endpoint-validity, and path-applicability flags. |
| `sql/04_loss_metrics.sql` | Mart ETA-timeline loss fields and diagnostic actual-vs-estimate fields. |
| `sql/05_summary_queries.sql` | Aggregate manager views. |
| `sql/06_manager_drilldowns.sql` | Task summary, one-row-per-delivered-delivery case file, top examples, operator and coverage exports. |
| `sql/07_workflow_step_definitions.sql` | Workflow step definitions, event mappings, target minutes, target type, confidence, and caveats. |
| `sql/08_workflow_step_timing_ledger.sql` | One row per delivery and modeled workflow step. Primary source for the blue path. |
| `sql/09_workflow_step_rollups.sql` | Workflow step/group rollups and coverage audits. |
| `sql/10_workflow_validation_audits.sql` | Overlap and invalid-event-order validation exports. |

## Data Flow

Common warehouse filter:

```sql
ps.partner_vertical = 'RESTAURANT'
AND d.order_type = 'Live'
```

The delivery-created UTC export window is controlled by `run_manager_view.py`.
The default is a rolling recent-history window; use `--source-start-date`,
`--source-end-date`, or `--full-refresh` when the local cache needs a wider range.

Primary grains:

| Grain | Use |
| --- | --- |
| `delivery_id` / `mission_id` | Execution and timing. |
| `order_id` / `delivery_intent_id` | Customer-impact rollups and duplicate checks. |
| `delivery_id` + `step_key` | Workflow step timing ledger. |

Source tables:

| Source | Role |
| --- | --- |
| `BIZ.DBT.FCT_P2_DELIVERIES` | Delivery spine, loading/flight/delivery timestamps, status, loading operator context. |
| `BIZ.DBT.FCT_P2_DELIVERY_INTENTS` | Order/prep/pickup timestamps, estimates, ETA windows, delay/downtime, prep/pick actors. |
| `BIZ.DBT.DIM_PARTNER_SITES` | Restaurant filter, order path candidate, partner-loading config, prep target config. |
| `BIZ.DBT.FCT_FULFILLMENT_TASKS` | Pickup/load/place-order/unload task timestamps and actor IDs. |

`run_manager_view.py` runs all SQL files in numeric order and exports CSVs to `outputs/`.

Current dashboard load contract:

| File | Load behavior |
| --- | --- |
| `outputs/p2_step_timing_loss_delivery_case_file.csv` | Required primary case file; one row per completed delivery. |
| `outputs/p2_workflow_step_timing_ledger.csv` | Preferred workflow target file. |
| `outputs/p2_workflow_step_timing_ledger_sample.csv` | Fallback when full ledger is absent. |
| `outputs/p2_fulfillment_operator_lookup.csv` | Optional user ID to full-name lookup for runner/operator displays. |
| `outputs/p2_step_timing_loss_metadata.json` | Optional sidebar metadata. |

Other CSVs in `outputs/` are aggregate, audit, coverage, top-example, and operator-context exports.

## Path Classification

Order-placement candidate:

```sql
CASE
  WHEN ps.order_integration IS NOT NULL THEN 'Integration'
  WHEN COALESCE(ps.enable_merchant_tablet, FALSE) = TRUE THEN 'Tablet'
  ELSE 'Human API / Manual'
END AS order_placement_type_candidate
```

Dashboard workflow process:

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

These are candidate classifications from available site setup and delivery fields, not approved production dimensions.

Supported workflow paths:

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

## Dashboard Behavior

Dashboard sections:

```text
Single delivery
Chain overview
Runner / operator review
```

The single-delivery page filters the case file by:

```text
partner_site_name
loading_type_label
workflow_process_path
order_placement_type_candidate
```

The group selector is:

```text
partner_site_name | loading_type_label | workflow_process_path
```

Delivery selection prefers `delivery_id`; old exports can fall back to `order_id`. Workflow ledger rows match first by `delivery_id`, then by `order_id`.

Visible selected-delivery sections:

| Section | Purpose |
| --- | --- |
| Runner / operator identifiers | Actor name/ID clues for pickup/load/review, not accountability. |
| Guided timeline | Raw event timestamps for the selected delivery. |
| Actual path vs workflow target chart | Diagnostic overlays, red actual critical path, blue workflow target path. |
| Timestamp differences by step | Exact columns, timestamp values, and minute differences behind visible rows. |
| Why target steps are missing, invalid, or TBD | Grouped explanation of missing mappings, blank timestamps, invalid ordering, TBD targets, or missing target values. |

Chain overview page:

```text
required first filter: restaurant location
removed filter: restaurant chain
default secondary filters: Select All for workflow process, loading method, and order path
```

The page stays empty until at least one restaurant location is selected. After that it shows coverage/ambiguity checks, typical critical-path profiles, stage distribution, workflow target overrun, event timestamp coverage, runner/operator context, and top deliveries to inspect. It intentionally does not show the retired restaurant-location-by-stage heatmap, and it does not expose minimum-delivery, minimum-coverage, or profile-count controls; profiles are split by homogeneous context and displayed in full for the selected population.

Runner/operator headline priority:

| Metric | Field priority |
| --- | --- |
| Pickup task user | `task_partner_pickup_completed_by_user_id`, then `task_partner_pickup_claimed_by_user_id`, then `pick_completed_by_user_id`. |
| Load task user | `task_load_completed_by_user_id`, then `task_load_claimed_by_user_id`, then `load_operator_user_id`. |
| Load operator | `load_operator_user_id`. |

`load_operator_user_id` is loading context, not a full runner identity field.
Operator names are enriched from `outputs/p2_fulfillment_operator_lookup.csv`, which is exported by joining the visible user IDs to `BIZ.DBT.DIM_FULFILLMENT_OPERATORS`.

Runner / operator review page:

```text
grain: one row per user_id + actor_role + delivery
roles: Pickup, Load
purpose: inspect associated timing patterns, not score personal performance
```

The page shows role completion relative to task due time, average pickup/load task time, role timing summaries, and delivery examples. Due-time lateness is an operational signal only: pickup/load task due times can reflect dispatch, queueing, restaurant readiness, hardware state, staffing, and workflow constraints. It keeps `user_id`, name, and source fields visible because lookup names can represent people, devices, partner accounts, or system accounts depending on source semantics.

## Timestamp Model

Actual critical-path events used by `dashboard.py`:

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

Diagnostic interval definitions:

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

Diagnostic interval status:

```text
valid
missing_endpoint
invalid_event_order
```

Red critical-path gap assignment:

```text
single_active_interval
most_specific_active_interval
drone_loading_preflight_overlap
drone_loading_post_launch_overlap
drone_loading_load_completion_overlap
post_launch_delivery_overlap
unexplained_gap
missing_signal_gap
ambiguous_overlap
```

`unexplained_gap` means the current dashboard has no diagnostic interval covering that wall-clock slice. It is not automatically a warehouse defect.

## Workflow Ledger Contract

Important `p2_workflow_step_timing_ledger.csv` columns:

```text
delivery_id, delivery_intent_id, order_id, mission_id
partner_site_name, loading_type_label, order_placement_type_candidate, workflow_process_path
step_sequence, workflow_path, order_placement_path, step_key, step_label, comparability_group
start_event_name, end_event_name, start_timestamp_local, end_timestamp_local
target_type, target_minutes, include_in_target_overrun, source_confidence
timestamp_status, actual_minutes, actual_minutes_for_target, target_status, target_overrun_minutes
notes, caveat, ideal_start_elapsed_minutes, ideal_end_elapsed_minutes, ideal_duration_minutes
```

Common status and confidence values:

```text
timestamp_status: valid, valid_early_or_late, missing_event_mapping, missing_timestamp, invalid_event_order
target_status: target_computable, tbd_target, not_in_target_overrun, missing_or_invalid_actual, missing_target
target_type: fixed_minutes, vendor_dependent_partner_prep_config, tbd_target
source_confidence: high_candidate, medium_candidate, low_confidence_candidate, missing_source
```

Blue path rules:

- Sort selected delivery ledger rows by `step_sequence`, then `step_key`.
- Use configured/modelled `target_minutes`.
- Do not use `TIME_ESTIMATED_*` fields.
- Do not use mart ETA-loss fields.
- Keep low-confidence, missing-source, missing-target, invalid, and TBD rows visible.
- Final delivery-flight rows with `target_type = 'tbd_target'` may use observed duration only for visible blue-line continuity; they remain excluded from target-overrun math.

## Important Caveats

- Diagnostic intervals can overlap and must not be summed as elapsed time.
- The red actual critical path is additive because it uses consecutive sorted event timestamps.
- Workflow target overrun, critical-path elapsed time, and mart ETA-timeline loss are separate lenses; do not add them together.
- Missing source mapping is not zero delay.
- Missing timestamp is not zero delay.
- Invalid event order is not negative delay unless a step explicitly supports early/late semantics.
- Low-confidence, fallback, missing-source, and TBD target rows should remain visible unless a task explicitly requests filtering.
- `time_ready_to_load_candidate_local` comes from `FCT_P2_DELIVERIES.TIME_READY_TO_LOAD_UTC` converted to local time and is intentionally named as candidate business logic.
- Drone Loading can legitimately overlap load, preflight, launch, and delivery-side timing.
- Integration order-sent and Tablet acknowledgement timestamps are still not fully mapped.

## Development Checks

After changing `dashboard.py`:

```bash
python -m py_compile dashboard.py
```

After changing SQL exports:

```bash
python run_manager_view.py
# or choose the export window explicitly:
python run_manager_view.py --source-start-date 2026-04-01 --source-end-date 2026-05-05
```

For major changes, read these three handoff files together:

```text
README.md
database-context.md
project-boundariess.md
```

Optional supporting docs:

```text
docs/assumptions.md
docs/open_questions.md
```
