# GitOps with Argo CD

## Design the Git-to-cluster handoff

![Argo CD GitOps delivery pipeline](../../images/diagram-k8s-argocd-gitops-flow.svg)

The delivery pipeline should build and test an artifact, publish it, and then propose a change to the environment repository. Argo CD can reconcile the approved state into the cluster and report whether it converged. Keep build credentials separate from cluster credentials; the CI job should not need cluster-admin just to ship an image. Add automated checks for policy and rendered manifests before promotion, and define who can approve production changes.

For multiple services, group repository paths and Argo Applications around ownership and blast radius. A deployment pipeline case study from [Dodo Payments](https://dodopayments.com/engineering/deployment-pipeline-gitops-argocd-kubernetes) shows one way to connect GitOps, Argo CD, and Kubernetes delivery.

## Automate image changes without losing review

An image updater can watch registries and change an image tag or digest in the Git source Argo CD reconciles. Choose an update policy deliberately: pinning a digest gives repeatable deployments, while a semver or update strategy can follow approved releases. Keep production promotion behind a reviewable commit or pull request, and avoid allowing registry discovery alone to deploy every newly published image.

Argo Events, Workflows, CD, and Rollouts can cover event handling, jobs, reconciliation, and progressive traffic changes, but each controller adds another API and failure mode. Start with the smallest combination that solves a real delivery problem. The [Argo ecosystem integration overview](https://blog.devops.dev/the-ultimate-argo-ecosystem-integration-combining-events-workflows-cd-and-rollouts-for-cc641ea70a60), [image updater walkthrough](https://medium.com/curious-devs-corner/automating-container-image-updates-with-argo-cd-image-updater-91b376e8fd30), and [blue-green deployment example](https://medium.com/curious-devs-corner/argo-cd-blue-green-deployments-in-kubernetes-full-guide-33510e467c8e) provide concrete patterns.

GitOps uses a version-controlled desired state and a controller that continuously reconciles the cluster toward it. Argo CD watches repositories, renders manifests or Helm charts, and reports differences between desired and live resources.

## Separate source, rendering, and ownership

Keep the source repository organized around applications and environments. Pin chart versions and tool versions, and make the rendering inputs visible. A diff should show what will change before synchronization.

Use application boundaries that match team ownership and blast radius. App-of-apps patterns can bootstrap many applications, but recursive ownership makes accidental changes harder to isolate. Define who can approve a change and which controller owns each resource.

## Sync safely

Automatic sync is useful for low-risk changes, while pruning and self-healing can delete or overwrite manual changes. Enable them only after the repository is authoritative and recovery is understood. Use sync waves or health checks for dependencies, but avoid turning ordering into an undocumented orchestration language.

Blue-green and canary strategies require traffic management and health signals beyond simply applying two Deployments. Verify rollback behavior with the actual ingress or rollout controller. Preserve history and alert on reconciliation failures; a controller that cannot reach Git or the API cannot converge the system.

## Generating Kubernetes resources with Nix

A Nix-based manifest generator can make rendered resources reproducible and reviewable before they reach a cluster. Argo CD can then reconcile the rendered output, but keep the responsibilities clear: Nix evaluates and packages desired manifests; Argo CD applies them and reports cluster drift. Pin generator and chart inputs, inspect rendered YAML in CI, and avoid placing runtime secrets in derivations or generated store paths. Nixidy is one project in this space; check its supported APIs and release status before adopting it: [Nixidy](https://github.com/arnarg/nixidy).
