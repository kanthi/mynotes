# Automation and the delivery loop

DevOps is not a collection of tools or a job title. It is the practice of making software changes and operations work together: developers get fast feedback, systems are observable, and teams share responsibility for reliability.

## Automate repeated, understood work

![The automated DevOps delivery loop](../../images/diagram-devops-delivery-loop.svg)

Automation is valuable when a task is repeatable and its success can be checked. Before writing a script or pipeline, identify inputs, expected outputs, failure modes, and recovery. If the manual process is ambiguous, automating it usually makes the ambiguity faster and harder to notice.

Prefer idempotent operations where possible: running the same playbook twice should converge rather than duplicate resources. Make destructive actions explicit, log useful context, and return non-zero status when a required step fails.

## Shorten feedback without removing safety

A delivery pipeline can run formatting, tests, security checks, package builds, and deployment in stages. Put inexpensive checks early and expensive integration checks where they provide meaningful confidence. A green pipeline should describe what it verified, not imply that every production risk is gone.

Keep deployment ownership visible. Define who can approve production changes, which signals trigger rollback, and how an operator can stop an unsafe rollout. The delivery loop includes incident feedback and post-release observation, not just a successful deploy command.

## Reduce manual drift

Describe servers, containers, and cloud resources in reviewable configuration. Keep secrets out of source control and record the versions of tools that produce infrastructure. A small set of boring, documented automation is easier to trust than a large collection of scripts nobody owns.

## Rehearse a failed promotion

A pipeline builds artifact `r42` once. Staging passes, but the first production instance starts returning errors after a configuration change. The repository has already advanced to `r43`. What should the retry button do?

| Decision | Evidence to keep | Failure this catches |
| --- | --- | --- |
| Select the build | Immutable artifact digest and source revision | A retry silently rebuilding the current branch |
| Select configuration | Configuration revision and target environment | The same binary behaving differently across stages |
| Check the canary | Requests, failures and observation interval for both versions | A healthy process that cannot complete requests |
| Rehearse recovery | Last working artifact and compatible configuration | Rolling back the binary while retaining a bad setting |

Suppose the canary fails 8 of 200 requests and the existing version fails 2 of 2,000. That is 4% versus 0.1%. If the predeclared stop rule is 1% after at least 100 comparable requests, pause promotion. Check whether the canary received a different request mix before attributing the failure to the binary.

In a disposable environment, rerun the same release with the previous compatible configuration. Compare the artifact digest before and after. If both the digest and configuration changed, the experiment cannot isolate the cause. Continue with [artifact promotion](../04-delivery-and-operations/01-cicd-and-builds.md).
