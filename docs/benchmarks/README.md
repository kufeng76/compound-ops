# What stopped the retry?

In the **simulated** image-search incident, the deploy script starts the API
and frontend before vector search reports a missing `libascendcl.so`.
Diagnosis captures that log and the failed run. After repair and verification,
`learn --run <diagnosis-id>` preserves the source run in a candidate.
A human checks applicability and adds this fragment to the lesson before
running `compoundops experience verify EXP-0001` personally. The demo plays
that reviewer only inside its sample.

```yaml
severity: high
preflight_checks:
  - check: test -f state/cann-env
    note: CANN runtime environment must be present before deploy
```

The marker represents the runtime **only in this fixture**. Recall scores
service and environment overlap. Check that a real probe is safe on every
target where it might be recalled. Only recalled verified entries supply
executable checks. On the default apply path a high-severity failure blocks
the command (exit 2). A lesson with only prevention notes cannot do this.
Experience review never grants protected deployment approval.

For the [original simulation](../../examples/image-search/demos/run-demo-c.sh),
compare the line count of `logs/deploy.log` immediately before and after
step 6. Both counts should be two. Step 7 adds one line. Previously started
services can still be running. For one fixed prerequisite, a line at the
start of deploy.sh may suffice. The extra value across scripts and teammates
is a reviewable chain from incident evidence to the next run.

## Evidence by source

| Source | Observation | Limit |
| --- | --- | --- |
| Maintainer [scripts pilot](case-reid-eval-pilot.md) | 59 recorded runs including 12 deployments. 2 candidates awaiting review. Recall in 15 runs in the reported 30-day window. 1 preflight block overall. | No evidence ties the block to either candidate. Three later diagnoses captured container output. |
| Maintainer [appliance](case-edge-router-appliance.md) | One backup covered 13/13 tables. No password matches in the examined evidence. | One redaction check, no measured block rate. |
| Synthetic [Compose lab](case-doris-loopback-lab.md) | Diagnosis identified the affected sample service after fault injection. | A controlled exercise. |
| Independent feedback | No independently confirmed result in these reports. | [Share one sentence](https://github.com/kufeng76/compound-ops/issues/1) if you wish. Omit identifying details. |
