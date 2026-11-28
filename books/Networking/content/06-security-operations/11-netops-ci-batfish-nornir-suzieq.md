---
title: '11. NetOps CI Pipeline: Containerlab, Batfish, Nornir, and Suzieq'
---

# NetOps CI Pipeline: Containerlab, Batfish, Nornir, and Suzieq

Treat network changes like software releases: **generate** intended configurations from a Source of Truth, **verify** control-plane and ACL invariants statically with **Batfish**, **boot and test** live routing convergence in an ephemeral **Containerlab** topology, **deploy** atomically with **Nornir**, and **validate** post-change fleet state with **Suzieq**.

## Learning goals

By the end of this chapter you can:

- Design a 5-stage PR-gated NetOps CI/CD pipeline separating pre-change simulation, lab verification, deployment, and post-change state assertions
- Write `pybatfish` invariant tests that catch undefined references, broken BGP sessions, and unintended reachability regressions before any device is touched
- Orchestrate concurrent config rendering, diffing, and deployment using Nornir
- Compare before/after network state snapshots with Suzieq assertions and trigger safe rollbacks

## PR-Gated NetOps Pipeline Architecture

Static analysis and virtual lab testing serve different roles—neither replaces the other:

```text
Git PR (YAML Source of Truth / Jinja2 templates)
   ├── 1. Lint & Render       ──► yamllint, JSON Schema check, Jinja2 -> intended/*.cfg
   ├── 2. Batfish (Static)    ──► Parse vendor configs offline; assert BGP/OSPF/ACL invariants
   ├── 3. Containerlab (Live) ──► Boot FRR/cEOS twin; run pytest/Nornir convergence + failover
   ├── 4. Merge -> Nornir     ──► Diff & push via NAPALM/Netmiko/gNMI (with rollback on error)
   └── 5. Suzieq (Post-Check) ──► Poller snapshot + assert 0 down peers or missing routes
```

| Tool | Stage | What It Catches Best | Limitation |
|---|---|---|---|
| **Batfish** | Pre-merge static analysis | Typos in `route-map`/`prefix-list` names, asymmetric ACLs, routing loops, differential reachability changes across the *entire* topology in seconds | Does not test OS-specific bugs, ASIC TCAM limits, or real protocol timers |
| **Containerlab** | Pre-merge live twin | Real daemon behavior (FRR/cEOS/SRLinux), BFD timers, BGP graceful shutdown, ECMP hashing, packet forwarding | Slower to boot (tens of seconds to minutes); resource-bound for 100+ node fabrics |
| **Nornir** | Deployment & orchestration | Fast Python-native multi-threaded inventory tasks, diffing, atomic commit-confirm / rollback | Orchestrator only—needs Batfish/Suzieq for semantic verification |
| **Suzieq** | Post-change observability | Live operational state vs intent across multi-vendor fleets (BGP, EVPN, ARP, routes, MTU mismatches) | Observes *after* deployment; pair with pre-checks to catch issues before traffic impact |

## Stage 2: Static Pre-Change Invariants with Batfish (`pybatfish`)

Batfish parses vendor configuration snapshots (`configs/*.cfg`) into a vendor-neutral routing/forwarding model without booting a single router. This enables deterministic `pytest` assertions on every pull request:

```python
import pytest
from pybatfish.client.session import Session


@pytest.fixture(scope="module")
def bf():
    session = Session(host="localhost")
    session.init_snapshot("./snapshots/candidate", name="candidate", overwrite=True)
    return session


def test_no_undefined_references_and_bgp_up(bf):
    # Fail PR if any ACL or route-map references a missing prefix-list/object
    undef = bf.q.undefinedReferences().answer().frame()
    assert undef.empty, f"Undefined config references found:\n{undef}"

    # Verify every configured BGP session reaches ESTABLISHED in simulation
    bgp = bf.q.bgpSessionStatus().answer().frame()
    down = bgp[bgp["Established_Status"] != "ESTABLISHED"]
    assert down.empty, f"Unestablished BGP sessions:\n{down}"


def test_management_plane_reachable_and_dmz_isolated(bf):
    from pybatfish.datamodel import HeaderConstraints

    # Ensure monitoring subnet can still reach all router loopbacks over SSH/gNMI
    mgmt = bf.q.reachability(
        headers=HeaderConstraints(srcIps="10.10.0.0/24", dstPorts="22,57400", ipProtocols=["TCP"]),
        pathConstraints={"startLocation": "edge-gw"},
        actions="FAILURE",
    ).answer().frame()
    assert mgmt.empty, f"Management reachability broken:\n{mgmt}"
```

> [!TIP]
> Use `bf.q.differentialReachability(snapshot="candidate", reference_snapshot="prod-baseline")` in PR comments to list every traffic flow that transitions from `ACCEPTED` to `DENIED` (or vice versa) between `main` and your branch.

## Stage 3 & 4: GitHub Actions Workflow + Nornir Deployment

Combine static checks and Containerlab smoke tests in CI, then deploy cleanly via Nornir (`nornir-napalm`) with `--diff` and automatic rollback if post-checks fail:

```yaml
# .github/workflows/netops-ci.yml (excerpt)
jobs:
  verify-network-change:
    runs-on: ubuntu-latest
    services:
      batfish:
        image: batfish/allinone:latest
        ports: ["9996:9996", "9997:9997"]
    steps:
      - uses: actions/checkout@v4
      - name: Render intended configs from Source of Truth
        run: python3 scripts/render_configs.py
      - name: Run Batfish invariant suite
        run: pytest tests/test_batfish_invariants.py -v
      - name: Boot Containerlab digital twin and verify BGP convergence
        run: |
          sudo containerlab deploy -t tests/fabric.clab.yml --reconfigure
          pytest tests/test_clab_forwarding.py -v
          sudo containerlab destroy -t tests/fabric.clab.yml --cleanup
```

A Nornir deployment script uses `napalm_configure` with `dry_run=True` for PR previews and `replace=False` (or full candidate replace with commit-confirm on EOS/Junos) on merge:

```python
from nornir import InitNornir
from nornir_napalm.plugins.tasks import napalm_configure
from nornir_utils.plugins.functions import print_result


def deploy_intended_configs(dry_run: bool = True) -> None:
    nr = InitNornir(config_file="nornir/config.yaml")

    def push_host_cfg(task):
        cfg_path = f"intended/configs/{task.host.name}.cfg"
        return task.run(
            task=napalm_configure,
            filename=cfg_path,
            replace=True,
            dry_run=dry_run,
        )

    result = nr.run(task=push_host_cfg)
    print_result(result)
    if result.failed:
        raise RuntimeError(f"Deployment failed on hosts: {list(result.failed_hosts.keys())}")
```

> [!CAUTION]
> Always enforce a **canary batch** (e.g., `nr.filter(role="leaf", site="lab-or-canary")`) and a `commit confirmed` timer on platforms that support it so a bad ACL or management route change automatically reverts if SSH/gNMI connectivity drops.

## Stage 5: Post-Change Verification with Suzieq

After Nornir finishes pushing changes, trigger a Suzieq poll cycle and run structural assertions rather than manually grepping `show` output:

```bash
# 1. Trigger an immediate Suzieq poller pass and wait for completion
sq-poller -I inventory/suzieq-hosts.yml --run-once=gather

# 2. Assert zero failed BGP peers, interface MTU mismatches, or duplicate IPs
suzieq-cli bgp assert --status=fail
suzieq-cli interfaces assert --what=mtu-value --status=fail
suzieq-cli ospf assert --status=fail

# 3. Inspect EVPN / route counts before vs after the change window
suzieq-cli route summarize --namespace=prod-fabric
suzieq-cli bgp show --state=NotEstd --columns="hostname peer vrf state reason"
```

## Acceptance Drills

1. **Catch an undefined reference before deploy:** Open a branch that references `prefix-list PL_PARTNER_IN` in a `route-map` without defining `PL_PARTNER_IN`. Confirm `bf.q.undefinedReferences()` fails the PR in seconds before Containerlab even boots.
2. **Differential reachability guard:** Add a `deny` term in an edge ACL and verify `differentialReachability` flags the exact impacted destination prefixes in the CI log.
3. **Post-change assertion:** Shut down one leaf-spine link in the Containerlab twin, run `suzieq-cli bgp assert --status=fail`, and verify Suzieq flags the missing adjacency and prints the peer IP and state transition reason.

## Related reading

- [Containerlab in CI: Smoke-Testing a Topology on Every Change](07-containerlab-in-ci.md)
- [Source of Truth, Config Templating, and Drift Detection](08-source-of-truth-templating-and-drift.md)
- [Pre-Change Verification and Streaming Telemetry](10-prechange-verification-and-streaming-telemetry.md)
- [Testing Your Automation](../11-network-automation-with-ansible/30-testing-your-automation.md)
