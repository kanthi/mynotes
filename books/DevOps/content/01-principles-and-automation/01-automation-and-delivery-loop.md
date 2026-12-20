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
