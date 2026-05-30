# Open Questions

Last updated: 2026-05-01.

Keep this list focused on questions that block interpretation, stronger attribution, or future dashboard work. Do not move an item to "Already Established" unless the source semantics are validated or the dashboard design choice is intentional and documented.

## High Priority

### Exact order-sent and acknowledgement signals

Open:

- What is the exact Integration order-sent timestamp?
- What is the exact Tablet order-sent timestamp?
- What is the exact Tablet partner acknowledgement timestamp?

Why it matters:

- Current workflow definition still has missing-source placeholders for these steps.
- Missing mapping must stay visible and cannot be treated as zero delay.
- The blue workflow path should continue using workflow targets, but true event mappings would make actual-vs-target comparisons more complete.

### Loading option availability semantics

Open:

- Does `FCT_P2_DELIVERIES.TIME_READY_TO_LOAD_UTC` mean the same business event across Drone Loading, Zipping Point, and Kiosk / Portal?
- Is `time_ready_to_load_candidate_local` the right source for "loading option available" in every modeled workflow path?

Why it matters:

- Several workflow target steps start or end at loading option availability.
- The field is strong enough to use as a candidate, but the name should remain cautious until semantics are confirmed.

### Drone Loading summon and picked-up events

Open:

- What is the validated Drone Loading "summoned" timestamp?
- What is the validated Drone Loading "picked up" timestamp?
- Should current fallback mappings from load start/completion remain, be replaced, or be split into separate events?

Current candidate mapping:

```text
Loading option available -> summoned: time_ready_to_load_candidate_local -> time_load_started_local
Summoned -> picked up: time_load_started_local -> time_load_completed_local
Picked up -> delivered: time_load_completed_local -> time_delivered_local
```

Why it matters:

- These are low-confidence candidate mappings.
- Drone Loading can overlap load, preflight, launch, and delivery-side timing, so naive sequential assumptions are unsafe.

### Runner and operator identity semantics

Open:

- Which approved user/team lookup should be joined for runner/operator names, teams, or roles?
- Is `task_partner_pickup_completed_by_user_id` the best "pickup task user" display field?
- Is `task_load_completed_by_user_id` the best "load task user" display field?
- How should the dashboard distinguish runner, loader, portal user, prep actor, and automated/system actors?

Why it matters:

- The dashboard now shows user IDs visibly, but these are still actor-context clues.
- The app should not claim final runner accountability without approved identity semantics.

## Medium Priority

### Pickup and prep semantics across order paths

Open:

- Are pickup completion and prep completion semantics consistent across Integration, Tablet, and Human API / Manual?
- When a runner arrives before prep completion, should every relevant workflow path use the same early/late handling?
- Should `max_prep_completed_pickup_arrived` be used in more handoff steps?

Current design:

- Runner-arrival steps can be `valid_early_or_late`.
- Negative runner-arrival actual minutes are clamped to zero for target-overrun math.
- Tablet + Runner now maps `Partner prep complete -> runner on site` with `time_prep_completed_local -> time_partner_pickup_arrived_local`.

### Final delivery-flight targets

Open:

- What fixed target, if any, should apply to final delivery-flight steps?
- Should targets differ by loading type, site, distance, route class, or some other operational dimension?

Current design:

- Final delivery-flight rows are `tbd_target`.
- The dashboard uses observed final-leg duration to keep the final blue path segment visible.
- These rows remain excluded from target-overrun math.

### Off-nominal and exception context

Open:

- Which off-nominal sources should be joined for delivery-level explanation?
- Should `DBT_ANALYTICS.OFF_NOMINAL_TAGS` or `DBT_NOD.ORDER_OFF_NOMINALS` be added to the case file?
- Which portal failure, zipping point failure, downtime, or task error fields should become first-class dashboard fields?

Why it matters:

- These fields may explain specific selected deliveries.
- They should be added only when they improve interpretation without creating unsupported root-cause labels.

### Group-level critical-path rollups

Open:

- Should the dashboard add aggregate rollups of red-line gap assignments by restaurant/loading/workflow group?
- Should those rollups be built in Python from the case file or exported as a Snowflake view?

Why it matters:

- Current dashboard is selected-delivery first.
- Group-level rollups would help managers find recurring patterns, but could invite over-attribution if not carefully labeled.

## Lower Priority

### Visual design / interaction

Open:

- Should the timestamp-difference table add filtering by chart layer?
- Should selecting a row in the timestamp table highlight the chart segment?
- Should raw selected-delivery data be shown in a compact separate section again, or is the current timestamp table enough?

Current design:

- The chart switches were removed because they cluttered the dashboard.
- Diagnostic bars, red actual path, and blue workflow target path are always visible.
- Missing/invalid/TBD explanations appear below the timestamp table.

### Export inventory

Open:

- Which exported aggregate CSVs should be kept long term if the dashboard remains selected-delivery focused?
- Should `p2_workflow_step_timing_audit.csv`, overlap audit, and invalid-order examples be loaded into the dashboard later?

Current design:

- The current app loads only the delivery case file and workflow ledger/sample.
- Other exports remain available for future focused analysis and validation.

## Already Established

- Workflow fixed-target path uses `target_minutes` from `p2_workflow_step_timing_ledger`, not ETA estimate windows.
- No mart ETA-loss fields are used to draw the blue ideal workflow-target path.
- Mart ETA-loss fields are schedule-impact context, not actual elapsed critical-path duration.
- Diagnostic intervals can overlap and must not be summed as elapsed time.
- Actual critical-path gaps are consecutive event-to-event slices and are additive.
- Missing mapping is not zero delay.
- Missing timestamp is not zero delay.
- Invalid event order is not negative delay unless explicitly modeled.
- Low-confidence, fallback, missing-source, missing-target, and TBD target rows should remain visible by default.
- `load_operator_user_id` is loading context, not full runner identity.
- The dashboard should not present results as final causal attribution, runner accountability, restaurant blame, or official SLA reporting.
