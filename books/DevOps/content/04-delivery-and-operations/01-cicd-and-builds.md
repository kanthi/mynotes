# CI/CD pipelines and reproducible builds

The [Docker-and-Kubernetes CI/CD walkthrough](https://medium.com/@tushar.jadhav29/from-code-to-kubernetes-building-a-production-ready-ci-cd-pipeline-docker-kubernetes-23c5b2b39204) is a worked example of the build-and-deploy stages.

## Build once, promote the same Kubernetes artifact

For a Kubernetes delivery path, CI should test source, build an image, scan it, and publish an immutable artifact. Promotion can then update a reviewed chart value or manifest digest in Git, where the deployment controller reconciles it. Keep secrets and production cluster credentials out of the build job, and make rollback a source change that points to a previously tested artifact.

A code-to-Kubernetes pipeline is a useful way to practice the boundary between image build, registry publication, and cluster deployment. Keep the artifact immutable across environments so that the version tested in staging is the one promoted to production.

Continuous integration runs fast feedback on each change. Continuous delivery keeps a tested artifact ready for release; continuous deployment automatically promotes it when defined conditions pass. The pipeline should make the path from source to running version visible.

## Separate validation from release

Run formatting, unit tests, and static checks early. Build the deployable artifact once, attach its version or digest, then test and promote the same artifact through environments. Rebuilding separately for production can create a result different from the one that passed staging.

Keep deployment credentials out of general test jobs. Use short-lived identity where available, restrict environments, and require approval for changes with a high blast radius. Pipeline YAML is executable code and should be reviewed like a program.

## Jenkins and hosted actions

Jenkins offers flexible self-hosted agents and plugin-based workflows, but the controller and plugins need patching, backups, and credential management. Hosted actions reduce that maintenance but require attention to runner trust, third-party actions, and access to repositories or cloud accounts.

Pin action and plugin versions, use isolated runners for untrusted jobs, and avoid secrets in pull-request contexts that can execute attacker-controlled code. Retain logs long enough to diagnose failures without storing sensitive output indefinitely.

## Reproducibility and promotion

Pin toolchains, dependencies, and build inputs. Record artifact provenance and scan images or packages before promotion. A rebuild should be explainable from source and declared inputs; if it depends on mutable external state, identify and control that dependency.

## Self-managed GitLab as a delivery platform

A self-managed GitLab installation adds responsibility for the host, database, backups, upgrades, TLS, mail, and recovery testing. A typical Ubuntu deployment installs the vendor package, sets the canonical `external_url`, configures TLS and outbound mail, and provisions firewall access only for the services actually used. Rotate the initial administrator credential immediately, store configuration and secrets securely, and verify a tested restore before relying on the service for source control. Treat the package repository bootstrap script as executable supply-chain input: review how it is obtained and verify the vendor's current installation instructions for the target release. Reference: [GitLab CE on Ubuntu Server](https://dev.to/henri_sekeladi/install-gitlab-ce-on-ubuntu-server-2404-5d4n).
