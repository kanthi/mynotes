---
title: UI, CLI, and Clusters
---
# UI, CLI, and Clusters

Once the Argo CD pods are running, you need three things to operate the control plane: network access to `argocd-server`, an authenticated `argocd` CLI session (and rotated admin credentials), and verified registration of your target cluster(s).

## Exposing `argocd-server`

In a local lab, `kubectl port-forward` provides encrypted access without configuring DNS or Ingress rules:

```bash
kubectl port-forward svc/argocd-server -n argocd 8080:443
```

Open `https://localhost:8080` in a browser (accept the self-signed certificate for local lab use).

For persistent access behind an Ingress controller (such as K3s's built-in Traefik) or Gateway API, TLS usually terminates at the proxy rather than inside `argocd-server`. If `argocd-server` still forces HTTPS redirects on plain HTTP backend traffic, the browser hits an infinite `307 Temporary Redirect` loop. Fix this by setting `server.insecure: "true"` in `argocd-cmd-params-cm` and restarting `argocd-server`:

```bash
kubectl patch configmap argocd-cmd-params-cm -n argocd --type merge -p '{"data":{"server.insecure":"true"}}'
kubectl rollout restart deployment/argocd-server -n argocd
```

Alternatively, configure TLS passthrough on the Ingress so `argocd-server` handles TLS directly.

## Retrieving and Rotating the Initial Admin Password

On first boot, `argocd-server` generates a random password and stores it in `argocd-initial-admin-secret`:

```bash
kubectl -n argocd get secret argocd-initial-admin-secret \
  -o jsonpath="{.data.password}" | base64 -d; echo
```

Treat this secret as temporary bootstrap material. After logging in, rotate the password and delete `argocd-initial-admin-secret` so the plaintext credential does not sit in `etcd` indefinitely.

## Installing the `argocd` CLI

Download the `argocd` CLI binary matching your server version and verify its checksum:

```bash
ARGOCD_VERSION="v2.14.11"
curl -sSL -o argocd-linux-amd64 \
  "https://github.com/argoproj/argo-cd/releases/download/${ARGOCD_VERSION}/argocd-linux-amd64"
curl -sSL -o cli_checksums.txt \
  "https://github.com/argoproj/argo-cd/releases/download/${ARGOCD_VERSION}/cli_checksums.txt"
grep argocd-linux-amd64 cli_checksums.txt | sha256sum --check
sudo install -m 0755 argocd-linux-amd64 /usr/local/bin/argocd
rm -f argocd-linux-amd64 cli_checksums.txt
```

Verify the binary:

```bash
argocd version --client
```

## Logging In and Rotating Credentials

With `kubectl port-forward svc/argocd-server -n argocd 8080:443` running in another terminal, authenticate the CLI:

```bash
argocd login localhost:8080 --username admin --insecure
```

> [!WARNING]
> `--insecure` skips TLS certificate verification. It is acceptable for `localhost:8080` port-forwarding with a self-signed lab certificate, but in production always trust the issuing CA (`--grpc-web` with a valid cert or `--server-crt`).

Immediately update the `admin` password and delete the bootstrap secret:

```bash
argocd account update-password
kubectl -n argocd delete secret argocd-initial-admin-secret
```

> [!TIP]
> If you lose the rotated `admin` password, you can reset it by deleting the `admin.password` and `admin.passwordMtime` keys from `argocd-secret` and restarting `argocd-server`, or by generating a bcrypt hash with `argocd account bcrypt --password <new>` and patching `argocd-secret`.

## Inspecting Registered Clusters

Argo CD automatically registers the cluster it runs on as `https://kubernetes.default.svc` (`in-cluster`):

```bash
argocd cluster list
```

```text
SERVER                          NAME        VERSION  STATUS      MESSAGE                                                  PROJECT
https://kubernetes.default.svc  in-cluster  1.32+    Successful                                                           
```

If `STATUS` shows `Unknown` until an `Application` targets that cluster, that is normal in Argo CD—the controller opens watches lazily for clusters that have active `Application`s.

To add a second external cluster later from another `kubeconfig` context:

```bash
argocd cluster add <context-name> --name staging-cluster
```

`argocd cluster add` creates an `argocd-manager` `ServiceAccount` and `ClusterRoleBinding` in the target cluster and stores its bearer token and CA in a `Secret` labeled `argocd.argoproj.io/secret-type: cluster` inside the `argocd` namespace.

## Failure Modes

- **HTTP/2 / gRPC errors through reverse proxies**: Some corporate proxies or L7 load balancers downgrade HTTP/2 or strip gRPC trailers, causing `argocd login` to hang or fail with `rpc error: code = Unavailable`. Pass `--grpc-web` to `argocd` CLI commands to tunnel RPCs over HTTP/1.1.
- **Certificate mismatch on port-forward**: Accessing `argocd-server` via an IP or custom hostname not in its self-signed SANs triggers `x509: certificate is valid for ...`. Use `localhost:8080` or configure a proper TLS secret (`argocd-server-tls`) for your domain.
- **307 Redirect Loop**: Leaving `server.insecure: "false"` while terminating TLS at Traefik/NGINX causes `argocd-server` to redirect every request back to HTTPS endlessly. Enable `server.insecure: "true"` and restart `argocd-server`.
