---
title: Secret Management
---

# Secret Management

Plaintext or base64-encoded Kubernetes `Secret` manifests must never be committed to Git. Two production-grade patterns solve this in Argo CD: **External Secrets Operator (ESO)** for centralized secret managers (AWS Secrets Manager, HashiCorp Vault, GCP Secret Manager, Azure Key Vault), and **SOPS with `age`/KMS** or **Sealed Secrets** for self-contained Git encryption.

## Pattern 1: External Secrets Operator (Recommended)

In 2025–2026 production clusters, **External Secrets Operator** is the standard approach because secret values never enter Git, `argocd-repo-server`, or Argo CD's Redis cache. Git stores only an `ExternalSecret` manifest referencing a remote key, and ESO reconciles it into a native Kubernetes `Secret`.

### 1. Configure a `ClusterSecretStore`

Authenticate ESO to your secret backend using Workload Identity (AWS IRSA / EKS Pod Identity, GCP Workload Identity, or Vault Kubernetes Auth) so no static bootstrap credential is required:

```yaml
apiVersion: external-secrets.io/v1beta1
kind: ClusterSecretStore
metadata:
  name: aws-secretsmanager
spec:
  provider:
    aws:
      service: SecretsManager
      region: us-east-1
      auth:
        jwt:
          serviceAccountRef:
            name: external-secrets
            namespace: external-secrets
```

### 2. Commit an `ExternalSecret` to Git

Argo CD syncs this `ExternalSecret` into the application namespace. ESO then fetches `prod/payments/db` and creates the Kubernetes `Secret` named `payments-db-creds`:

```yaml
apiVersion: external-secrets.io/v1beta1
kind: ExternalSecret
metadata:
  name: payments-db-creds
  namespace: payments
spec:
  refreshInterval: 1h
  secretStoreRef:
    name: aws-secretsmanager
    kind: ClusterSecretStore
  target:
    name: payments-db-creds
    creationPolicy: Owner
    deletionPolicy: Retain
  data:
    - secretKey: DATABASE_URL
      remoteRef:
        key: prod/payments/db
        property: url
```

Because `payments-db-creds` (`kind: Secret`) is owned by the `ExternalSecret`—not by Argo CD directly—Argo CD does not attempt to prune it, and `argocd diff` never displays secret values.

> [!TIP]
> Set `deletionPolicy: Retain` on critical database or TLS `ExternalSecret`s if you want the underlying Kubernetes `Secret` to survive an accidental `ExternalSecret` deletion while pods are still running.

## Pattern 2: SOPS + `age` (Self-Contained Git Encryption)

When an external secret manager is unavailable (for example, bare-metal or air-gapped clusters), encrypt `Secret` YAML files before committing them using **SOPS** and **`age`**, and decrypt them inside `argocd-repo-server` via a Config Management Plugin (CMP) such as **KSOPS**.

Create an `age` keypair and store the private key in the `argocd` namespace:

```bash
age-keygen -o age.agekey
kubectl create secret generic sops-age \
  --namespace=argocd \
  --from-file=keys.txt=age.agekey
```

Encrypt only the `data` / `stringData` fields so Kubernetes `apiVersion`, `kind`, and `metadata` remain readable in Git diffs:

```bash
sops --encrypt --age age1ql3z7hjy54pw3hyww5ayyfg7zqgvc7w3j2elw8zmrj2kg5sfn9aqmcac8p \
  --encrypted-regex '^(data|stringData)$' \
  --in-place secret.enc.yaml
```

> [!CAUTION]
> Always restrict `--encrypted-regex '^(data|stringData)$'` with SOPS. Encrypting `metadata` breaks Git readability, and forgetting to encrypt before `git push` leaks plaintext credentials into Git history. Add a `pre-commit` hook or CI check that rejects unencrypted `kind: Secret` files.

## Pattern 3: Bitnami Sealed Secrets

Sealed Secrets encrypts a `Secret` client-side with `kubeseal` against the cluster's public key, producing a `SealedSecret` CR safe to commit to Git. The in-cluster `sealed-secrets-controller` decrypts it into a native `Secret`.

```bash
kubeseal --format=yaml --controller-namespace=kube-system \
  < raw-secret.yaml > sealed-secret.yaml
```

Sealed Secrets is simple to operate on a single cluster, but `SealedSecret` manifests are bound to a specific cluster's sealing key—making multi-cluster `ApplicationSet` fan-out harder unless clusters share a backup sealing key.

## Comparing the Approaches

| Criterion | External Secrets Operator | SOPS + `age` / KMS (KSOPS) | Sealed Secrets |
| :--- | :--- | :--- | :--- |
| Secrets in Git | None (reference only) | Encrypted ciphertext | Encrypted ciphertext |
| Multi-cluster portability | High (same `ExternalSecret` across clusters) | High (shared KMS or `age` key) | Low unless sealing keys are shared |
| Rotation workflow | Automatic via `refreshInterval` | Manual re-encrypt + Git commit | Manual re-seal + Git commit |
| Argo CD `repo-server` exposure | Zero exposure | Decrypts in `repo-server` memory/cache | Zero exposure |
| External dependency | Vault / Cloud Secret Manager | KMS or `age` private key | In-cluster `sealed-secrets` controller |

## Secret Rotation and Pod Restarts

Updating a Kubernetes `Secret` does not automatically restart Deployments that consume it via `env` or `envFrom`. To roll pods automatically when ESO rotates a secret or a `SealedSecret` updates:
- Deploy a secret-watching controller such as **Reloader** (`stakater/Reloader`) and annotate the Deployment with `reloader.stakater.com/auto: "true"`.
- Alternatively, mount secrets as files from CSI/volumes where supported by the application's hot-reload logic.

## Failure Modes

1. **Argo CD RBAC vs. `Secret` visibility**: Even when secrets are managed by ESO, any user with Kubernetes RBAC `get secrets` in the target namespace can read them. Enforce namespace RBAC and limit Argo CD UI resource inspection via `p, role:dev, applications, get, *, allow` combined with `resource.exclusions` or cluster RBAC.
2. **Stale ESO secrets on IAM/IRSA failure**: If the ESO ServiceAccount loses IAM permissions, `ExternalSecret` enters `SecretSyncedError`, but the existing Kubernetes `Secret` remains intact until `refreshInterval` alerts fire. Monitor the `externalsecret_sync_calls_error` Prometheus metric.
3. **SOPS decryption failure blocking all syncs**: If `sops-age` is missing or rotated without re-encrypting existing files in Git, `argocd-repo-server` fails manifest generation for the entire `Application`, blocking unrelated Deployment updates in the same path.
