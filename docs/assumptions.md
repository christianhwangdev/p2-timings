# Assumptions

Last updated: 2026-05-01.

This project is exploratory. These assumptions keep the analysis useful without overstating certainty. If a future change violates one of these assumptions, update this file and the README together.

## Current Modeling Scope

- Restaurant scope uses `ps.partner_vertical = 'RESTAURANT'`.
- Live-order scope uses `d.order_type = 'Live'`.
- The export runner uses a configurable delivery-created UTC window, not a fixed date cutoff.
- The dashboard reads local exports and does not query Snowflake during page interaction.
- The selected-delivery dashboard uses delivered rows from the delivery case file.
- Delivery/mission grain is the safest execution grain.
- Order/intent grain is useful for customer-impact rollups when duplicate deliveries exist.
- Workflow step grain is `delivery_id` plus modeled `step_key`.

## Candidate Order Path

Current candidate logic:

```sql
CASE
  WHEN ps.order_integration IS NOT NULL THEN 'Integration'
  WHEN COALESCE(ps.enable_merchant_tablet, FALSE) = TRUE THEN 'Tablet'
  ELSE 'Human API / Manual'
END
```

Assumptions:

- Integration takes precedence when a partner site has both integration and tablet-related flags.
- Tablet and Human API / Manual classification is based on partner-site configuration, not a final operational source of truth.
- Order-sent and acknowledgement semantics are still incomplete for Integration and Tablet paths.

## Candidate Workflow Process

Current workflow process paths are:

```text
Integrated w/ Runner
Tablet + Runner
Human API w/ Runner
Tablet + Partner Loading
Human API + Partner Loading
```

Assumptions:

- Partner Loading applies when `is_partner_loaded` is true and loading type is `ZIPPING_POINT` or `DRONE_LOADING`.
- Tablet + Runner should use runner steps that match the timing target diagram, including `Partner prep complete -> runner on site`.
- The selected workflow process is a modeling convenience for comparison, not a final production process dimension.

## Timing Lenses

The project keeps three timing lenses separate:

| Lens | Assumption |
| --- | --- |
| Diagnostic intervals | Actual timestamp spans may overlap and are not additive. |
| Actual critical-path gaps | Sorted event-to-event slices count wall-clock time once and should reconcile to delivered minus order created. |
| Workflow fixed-target overrun | Uses modeled operating targets from the workflow ledger, not ETA windows. |
| Mart ETA-timeline loss | Uses estimated schedule checkpoints and is separate schedule-impact context. |

Do not add mart ETA loss and workflow target overrun together.

## Critical Path Assumptions

- The actual critical path is built in `dashboard.py`, not Snowflake.
- Events are sorted by timestamp after parsing the selected delivery row.
- Non-null consecutive event pairs become red-line gaps.
- Red-line gaps are additive because each minute belongs to only one consecutive event pair.
- A gap assignment is a first-pass operational label, not causal ownership.
- `unexplained_gap` usually means no current diagnostic interval covered the event-to-event slice. It is not automatically a warehouse defect.
- Synthetic rows such as `unexplained_gap` or `ambiguous_overlap` should not force later valid workflow rows into bad classifications.

## Diagnostic Interval Assumptions

- Diagnostic intervals show actual spans and may overlap with each other.
- They are drawn as background bars for context.
- They should stay visible when valid, even if they overlap the actual critical path.
- Missing endpoints remain visible in downstream issue summaries when applicable.
- Invalid event order is not converted to negative delay except where a workflow step explicitly models early/late behavior.

Important diagnostic interval added for Tablet + Runner classification:

```text
time_prep_completed_local -> time_partner_pickup_arrived_local
```

This represents:

```text
Partner prep complete -> runner on site
```

## Workflow Target Assumptions

- The blue ideal path uses `target_minutes` from `p2_workflow_step_timing_ledger`.
- Steps are sorted by `step_sequence` and `step_key`.
- Fixed targets use `target_type = 'fixed_minutes'`.
- Partner prep config targets use `target_type = 'vendor_dependent_partner_prep_config'`.
- TBD rows remain visible with `target_type = 'tbd_target'`.
- Missing-source, low-confidence, fallback, missing-target, and TBD rows are visible by default.
- Final delivery-flight target rows are TBD. The dashboard may use the observed final-leg duration for visible blue-line continuity, but those rows remain excluded from target-overrun math.
- No mart ETA-loss fields or `TIME_ESTIMATED_*` windows are used to draw the blue workflow target path.

## Runner / Operator Assumptions

- The dashboard displays runner/load actor context because it helps review giant segment delays.
- These fields are clues, not final accountability:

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

- `load_operator_user_id` is loading context, not full runner identity.
- `portal_user_id` is order placement context, not runner identity.
- `prep_completed_by_user_id` is prep completion context, not runner identity.
- A future approved user/team lookup is needed before making stronger operator/team statements.

## Loading-Type Assumptions

### Drone Loading

- Drone Loading can legitimately overlap load, preflight, launch, and delivery-side timing.
- `load_completed -> preflight` is not a valid Drone Loading segment.
- Current summoned/picked-up mappings are low-confidence candidates:

```text
time_ready_to_load_candidate_local -> time_load_started_local
time_load_started_local -> time_load_completed_local
```

### Zipping Point

- Zipping Point uses zipping-point pickup fields only for Zipping Point workflows.
- Loaded-to-picked-up currently maps:

```text
time_load_completed_local -> time_zipping_point_pickup_end_local
```

### Kiosk / Portal

- Loaded-to-takeoff currently maps:

```text
time_load_completed_local -> time_launched_local
```

## Interpretation Guardrails

- Missing mapping is not zero delay.
- Missing timestamp is not zero delay.
- Invalid event order is not zero delay.
- Invalid event order is not negative delay unless explicitly modeled.
- Low-confidence/fallback mappings must remain visible unless a user explicitly asks to filter them.
- Segment concentration is an investigation cue, not causal proof.
- Preflight ETA loss should be worded as "Late launch / missed estimated flight start."
- Do not say "runner caused delay" from this dashboard alone.
- Do not say "restaurant caused delay" from this dashboard alone.
- Do not present the outputs as official SLA reporting.
