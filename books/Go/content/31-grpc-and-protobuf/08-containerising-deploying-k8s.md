---
title: '08. Containerising & Deploying to Kubernetes'
---

# Containerising & Deploying to Kubernetes

Deploying gRPC to Kubernetes requires attention to HTTP/2 load balancing, native gRPC readiness/liveness probes, graceful connection draining, automated TLS certificates, and choosing the right ingress mechanism.

## Module Syllabus (6 Lessons)

1. What is Docker & Containerising Go Services
2. What is Kubernetes & What do I Need to do to Deploy There?
3. TLS & Automatic Certificate Renewal Using Let's Encrypt (`cert-manager`)
4. Exposing a gRPC Service Part 1 — via `LoadBalancer` Service
5. Exposing a gRPC Service Part 2 — via `Ingress` (HTTP/2 / gRPC backend)
6. Exposing a gRPC Service Part 3 — via Cloudflare Tunnel (`cloudflared`)

## Lean Multi-Stage Dockerfile

Build a static Go binary (`CGO_ENABLED=0`) and run it on `distroless/static-debian12:nonroot`:

```dockerfile
FROM golang:1.27-bookworm AS build
WORKDIR /src
COPY go.mod go.sum ./
RUN go mod download
COPY . .
RUN CGO_ENABLED=0 GOOS=linux go build -trimpath -ldflags="-s -w" -o /out/todo-grpc ./cmd/server

FROM gcr.io/distroless/static-debian12:nonroot
COPY --from=build /out/todo-grpc /todo-grpc
USER nonroot:nonroot
EXPOSE 50051
ENTRYPOINT ["/todo-grpc"]
```

## Graceful Draining in Go (`NOT_SERVING` + `GracefulStop`)

During a Kubernetes rolling update, the pod receives `SIGTERM` while kube-proxy/Ingress endpoints are still propagating out of the Endpoints slice. Flip `grpc_health_v1` to `NOT_SERVING`, wait a short propagation window (or rely on `preStop` sleep), and call `GracefulStop()` with a hard-stop deadline fallback so stuck streaming RPCs cannot hang termination past `terminationGracePeriodSeconds`:

```go
package main

import (
	"context"
	"log/slog"
	"net"
	"os/signal"
	"syscall"
	"time"

	"google.golang.org/grpc"
	"google.golang.org/grpc/health"
	healthpb "google.golang.org/grpc/health/grpc_health_v1"
)

func serveWithDrain(ctx context.Context, addr string, register func(*grpc.Server)) error {
	ctx, stop := signal.NotifyContext(ctx, syscall.SIGINT, syscall.SIGTERM)
	defer stop()

	lis, err := net.Listen("tcp", addr)
	if err != nil {
		return err
	}

	srv := grpc.NewServer()
	hs := health.NewServer()
	hs.SetServingStatus("", healthpb.HealthCheckResponse_SERVING)
	healthpb.RegisterHealthServer(srv, hs)
	register(srv)

	errCh := make(chan error, 1)
	go func() {
		errCh <- srv.Serve(lis)
	}()

	select {
	case err := <-errCh:
		return err
	case <-ctx.Done():
		slog.Info("draining gRPC server")
		hs.SetServingStatus("", healthpb.HealthCheckResponse_NOT_SERVING)

		done := make(chan struct{})
		go func() {
			srv.GracefulStop()
			close(done)
		}()

		select {
		case <-done:
		case <-time.After(15 * time.Second):
			slog.Warn("graceful drain timed out; forcing Stop()")
			srv.Stop()
		}
		return nil
	}
}
```

## Three Ways to Expose a gRPC Service

| Exposure Method | How It Works | Trade-offs |
|-----------------|--------------|------------|
| **LoadBalancer Service** | Cloud L4/L7 LB forwards TCP/HTTP2 directly to cluster pods | Simple; L4 LB does not balance individual HTTP/2 streams across pods |
| **Ingress / Gateway API** | L7 proxy (NGINX / Envoy) terminates Let's Encrypt TLS and routes HTTP/2 `backend-protocol: GRPC` | Proper per-RPC L7 load balancing, host/path routing, automated TLS via `cert-manager` |
| **Cloudflare Tunnel** | Outbound `cloudflared` daemon connects cluster to Cloudflare edge with zero open inbound ports | Ideal for homelabs and private clusters; supports gRPC over HTTP/2 |

## Kubernetes Deployment, Headless Service & NGINX Ingress

Kubernetes 1.27+ supports native `grpc` health probes directly against `grpc.health.v1.Health`:

```yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: todo-grpc
spec:
  replicas: 3
  selector:
    matchLabels:
      app: todo-grpc
  template:
    metadata:
      labels:
        app: todo-grpc
    spec:
      terminationGracePeriodSeconds: 30
      containers:
        - name: todo-grpc
          image: ghcr.io/your-org/todo-grpc:v1.0.0
          ports:
            - containerPort: 50051
              name: grpc
          readinessProbe:
            grpc:
              port: 50051
            initialDelaySeconds: 5
            periodSeconds: 10
          livenessProbe:
            grpc:
              port: 50051
            initialDelaySeconds: 10
            periodSeconds: 20
          lifecycle:
            preStop:
              exec:
                command: ["sh", "-c", "sleep 5"]
---
apiVersion: v1
kind: Service
metadata:
  name: todo-grpc-headless
spec:
  clusterIP: None # Exposes all pod IPs for client-side round_robin balancing
  selector:
    app: todo-grpc
  ports:
    - name: grpc
      port: 50051
      targetPort: 50051
---
apiVersion: networking.k8s.io/v1
kind: Ingress
metadata:
  name: todo-grpc-ingress
  annotations:
    nginx.ingress.kubernetes.io/backend-protocol: "GRPC"
    cert-manager.io/cluster-issuer: "letsencrypt-prod"
spec:
  ingressClassName: nginx
  tls:
    - hosts:
        - api.example.com
      secretName: todo-grpc-tls
  rules:
    - host: api.example.com
      http:
        paths:
          - path: /
            pathType: Prefix
            backend:
              service:
                name: todo-grpc-headless
                port:
                  number: 50051
```

> [!NOTE]
> The `preStop: sleep 5` example assumes a shell-enabled base image; for `distroless`, implement the propagation sleep inside Go's `SIGTERM` handler right after `SetServingStatus("", NOT_SERVING)` and before `GracefulStop()`.

## Checklist

- [ ] Container runs as non-root (`distroless:nonroot`) with `CGO_ENABLED=0`.
- [ ] Readiness/liveness probes hit `grpc.health.v1.Health` (`port: 50051`).
- [ ] `SIGTERM` handler marks health `NOT_SERVING` and bounds `GracefulStop()` below `terminationGracePeriodSeconds`.
- [ ] Internal callers use a headless Service (`clusterIP: None`) + `round_robin`, or external callers traverse an L7 `GRPC` Ingress.

## Related Chapters

- Previous: [07. Testing gRPC Services](07-testing-grpc-services.md)
- Next: [09. Using Buf to Manage Protobuf](09-buf-and-connectrpc.md)
- Book foundations: [Docker Multi-Stage Builds](../20-infrastructure/70-docker-multistage.md), [Kubernetes Deployment Basics](../20-infrastructure/75-kubernetes-deploy-basics.md)
