# Zipline P2 Step Timing Project Boundaries

Last updated: 2026-05-04.

Conceptual handoff for future agents. This file defines what the project is allowed to say, which metrics must stay separate, and which dashboard design choices are intentional.

Read with:

```text
README.md
database-context.md
```

## Project Goal

Explain where elapsed time goes in P2 restaurant deliveries with enough workflow context to avoid comparing unlike steps.

The selected-delivery dashboard should let a reviewer:

- choose a restaurant/loading/workflow group
- choose one completed delivery
- see runner/operator identifiers as clues, not accountability
- inspect the exact raw event timeline
- compare actual observed time against the modeled workflow fixed-target path
- see the exact timestamp columns and values behind each visible step
- understand missing, invalid, low-confidence, and TBD target rows without hiding them

The chain overview should let a reviewer select one or more restaurant locations first, then review homogeneous critical-path profiles and distributions without a restaurant-chain filter, synthetic averaged red/blue timeline, location-stage heatmap, or manual profile-threshold controls.

This is exploratory. It is not final causal attribution, runner accountability, restaurant blame, broad root-cause labeling, or official SLA reporting.

## Scope

In scope:

- Restaurant live-order P2 deliveries.
- Delivered rows in the selected-delivery dashboard.
- Order-placement candidates: `Integration`, `Tablet`, `Human API / Manual`.
- Workflow process candidates: `Integrated w/ Runner`, `Tablet + Runner`, `Human API w/ Runner`, `Tablet + Partner Loading`, `Human API + Partner Loading`.
- Loading types: `DRONE_LOADING`, `ZIPPING_POINT`, `KIOSK_PORTAL`.
- Order creation, manual ordering, restaurant prep/readiness, runner arrival, pickup handoff, loading readiness, loading execution, flight release, and delivery.
- Workflow fixed-target step overrun from `p2_workflow_step_timing_ledger`.
- Mart ETA-timeline loss as separate schedule-impact context.
- Data quality visibility: missing mappings, missing timestamps, invalid event order, low-confidence mappings, fallback mappings, TBD targets, and overlap.

Out of scope unless explicitly requested:

- Final causal ownership.
- Runner accountability.
- Restaurant blame.
- Official SLA reporting.
- Hardware reliability analysis.
- Revenue, demand, catalog, or menu analysis.
- Broad narrative root-cause labels before timestamp semantics are validated.

## Current Dashboard Shape

`dashboard.py` loads:

```text
outputs/p2_step_timing_loss_delivery_case_file.csv
outputs/p2_workflow_step_timing_ledger.csv
outputs/p2_workflow_step_timing_ledger_sample.csv, fallback only
outputs/p2_fulfillment_operator_lookup.csv, optional operator names
outputs/p2_step_timing_loss_metadata.json, sidebar metadata only
```

Intentional UI decisions:

- No chart switches for diagnostic bars, ideal path, high-confidence-only targets, or low/fallback steps.
- Diagnostic intervals, actual critical path, and workflow target path stay visible together.
- Missing-source, low-confidence, invalid, and TBD target rows stay visible.
- The retired generic "Warnings and caveats for this chart" expander should not be restored by default; caveats belong in docs and specific target issue explanations.

## Path Rules

Order-placement candidate logic:

```sql
CASE
  WHEN ps.order_integration IS NOT NULL THEN 'Integration'
  WHEN COALESCE(ps.enable_merchant_tablet, FALSE) = TRUE THEN 'Tablet'
  ELSE 'Human API / Manual'
END AS order_placement_type_candidate
```

Cautions:

- Integration can coexist with tablet flags; Integration wins in v1.
- Tablet order-sent and acknowledgement timestamps are missing or incomplete.
- Human API / Manual uses order-placing timestamps when present.
- This label is candidate context, not an approved production fulfillment-interface dimension.

Workflow process classification:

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

`Tablet + Runner` should follow this conceptual sequence:

```text
Order acknowledgement / prep -> partner prep complete
Partner prep complete -> runner on site
Runner on site -> runner pickup complete
Runner pickup complete -> loading option available
Loading option available -> loaded/summoned
Loaded/summoned/picked-up -> delivered, depending on loading type
```

The current model includes a real diagnostic row for:

```text
Partner prep complete -> runner on site
time_prep_completed_local -> time_partner_pickup_arrived_local
```

This prevents normal Tablet + Runner wait time from being mislabeled as a giant `unexplained_gap`.

## Loading-Type Rules

Drone Loading:

- Legitimate sequence can overlap: `load started -> began preflight -> launched -> load completed -> delivered`.
- Do not force Kiosk/Zipping Point sequential assumptions onto Drone Loading.
- `load_completed -> preflight` is not a valid Drone Loading segment.
- Current summon/picked-up mappings are low-confidence placeholders:

```text
loading option available -> summoned: time_ready_to_load_candidate_local -> time_load_started_local
summoned -> picked up: time_load_started_local -> time_load_completed_local
picked up -> delivered: time_load_completed_local -> time_delivered_local, target TBD
```

Zipping Point:

- Typical chain: `loading option available -> loaded -> Zipping Point pickup -> delivered`.
- Zipping Point pickup fields should not be used for other loading types.
- Relevant fields: `time_zipping_point_pickup_start_local`, `time_zipping_point_pickup_end_local`.
- The final leg `time_zipping_point_pickup_end_local -> time_delivered_local` can be drawn with observed duration for visible blue-line continuity, but it remains excluded from target-overrun math while the target is TBD.

Kiosk / Portal:

- Typical chain: `loading option available -> loaded -> takeoff -> delivered`.
- Loaded-to-takeoff is meaningful when timestamp order is valid: `time_load_completed_local -> time_launched_local`.
- The final leg `time_launched_local -> time_delivered_local` can be drawn with observed duration for visible blue-line continuity, but it remains excluded from target-overrun math while the target is TBD.

## Three Timing Lenses

Diagnostic intervals:

- Actual timestamp spans used as chart overlays.
- May overlap and must not be summed as elapsed time.
- Status values: `valid`, `missing_endpoint`, `invalid_event_order`.
- Examples include order-to-prep, manual order placement, pickup started-to-arrived, prep complete-to-runner-on-site, pickup arrived-to-completed, ready-to-load-to-load-started, load started-to-completed, preflight-to-launch, launch-to-delivered, and Zipping Point pickup start-to-end.

Actual critical path:

- Sort observed delivery events by timestamp.
- Create consecutive event-to-event gaps.
- Gaps are non-overlapping and reconcile to `time_delivered_local - time_order_created_local` when both endpoints exist.
- Drawn as the solid red line.

Gap assignment rules:

- If one diagnostic interval covers the gap, assign the gap there.
- If multiple intervals cover it, prefer the most specific non-parent interval.
- Preserve all active intervals in hover/table context.
- If no interval covers it, use `unexplained_gap` or `missing_signal_gap`.
- If overlap would move the chart backwards through the workflow, label ambiguity explicitly.

Workflow fixed-target path:

- Use `target_minutes` from `p2_workflow_step_timing_ledger`, sorted by `step_sequence` then `step_key`.
- Do not use `TIME_ESTIMATED_*` windows.
- Do not use mart ETA-loss fields.
- Keep missing-source, low-confidence, fallback, missing-target, and TBD rows visible.
- Final delivery-flight rows with `target_type = 'tbd_target'` may use observed duration only for visible final blue segment continuity. They remain excluded from target-overrun math.

## Metrics Not To Mix

| Metric | Meaning | Add to elapsed time? |
| --- | --- | --- |
| Diagnostic interval duration | Actual timestamp span | No; intervals overlap. |
| Critical-path gap minutes | Non-overlapping elapsed wall-clock slice | Yes, once per gap. |
| Workflow fixed-target overrun | Actual step duration beyond configured target | No; operating-target lens. |
| Mart ETA-timeline loss | Missed estimated schedule checkpoint | No; schedule-impact lens. |

## Runner / Operator Context

The dashboard shows selected-delivery actor identifiers because they help review giant segment delays. They are clues, not proof of responsibility.

Headline priority:

| Metric | Field priority |
| --- | --- |
| Pickup task user | `task_partner_pickup_completed_by_user_id`, then `task_partner_pickup_claimed_by_user_id`, then `pick_completed_by_user_id`. |
| Load task user | `task_load_completed_by_user_id`, then `task_load_claimed_by_user_id`, then `load_operator_user_id`. |
| Load operator | `load_operator_user_id`. |

Detailed fields:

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

`load_operator_user_id` is loading context, not full runner identity.

## Timestamp And Target Transparency

The `Timestamp differences by step` table should remain simple:

```text
chart_layer
step_label
start_column
start_timestamp
end_column
end_timestamp
time_difference_minutes
```

The `Why target steps are missing, invalid, or TBD` section groups target rows by recurring cause:

```text
Warehouse event mapping is missing
Timestamp is blank for this delivery
Timestamps are out of order
Final delivery-flight target is TBD
Target value is missing
Explanation unavailable
```

Each group should explain what happened, what value was used in the visible chart if any, and why the issue happened. Missing mapping or missing target rows are not silently coalesced to zero.

## Interpretation Guardrails

- Missing mapping is not zero delay.
- Missing timestamp is not zero delay.
- Invalid event order is not negative delay unless a step explicitly supports early/late semantics.
- Runner-arrival steps may allow early/late semantics and clamp negative actual duration to zero for overrun math.
- Low-confidence and fallback mappings should remain visible.
- Segment concentration is an investigation cue, not attribution proof.
- Diagnostic intervals are not additive.
- Mart ETA-timeline loss and workflow target overrun are not additive with each other.
- If a gap is ambiguous, use an explicit ambiguity bucket instead of double-counting it.

## Useful Next Work

Good additions:

- Map Integration order-sent exactly.
- Map Tablet order-sent and acknowledgement exactly.
- Validate Drone Loading summoned and picked-up timestamp semantics.
- Add group-level rollups of critical-path gap assignments.
- Add focused task/runner evidence for specific over-target steps.
- Add operator lookup enrichment if there is an approved user/team table.

Avoid:

- Re-adding broad retired dashboard pages without a current question.
- Hiding missing-source, low-confidence, or TBD rows by default.
- Presenting root-cause story labels before signal semantics are validated.
