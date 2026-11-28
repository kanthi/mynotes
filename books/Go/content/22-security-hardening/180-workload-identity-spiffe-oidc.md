---
title: 'Zero-Trust Workload Identity: SPIFFE/SPIRE and OIDC/PKCE'
---

# Zero-Trust Workload Identity: SPIFFE/SPIRE and OIDC/PKCE

## Overview

IP allowlists break in Kubernetes where pod IPs churn every minute, and static API keys stored in environment variables linger for months after a leak. Zero-trust architectures separate **workload identity** (service-to-service authentication backed by short-lived cryptographic credentials) from **human/CLI identity** (federated short-lived tokens).

In Go, the two industry-standard building blocks are:
- **SPIFFE / SPIRE (`go-spiffe/v2`)** for automatic, zero-secret service-to-service mTLS and JWT-SVIDs.
- **OIDC Authorization Code + PKCE (`S256`)** for human, browser, and CLI logins without embedded client secrets.

![Zero-trust workload identity flow with SPIFFE Workload API mTLS and OIDC PKCE token exchange](../../images/diagram-go-spiffe-oidc-identity.svg)

## Static Credentials vs. Zero-Trust Workload Identity

| Dimension | Static API Keys / Long-Lived Certs | SPIFFE X.509-SVID (`go-spiffe`) | OIDC + PKCE (`S256`) |
|-----------|------------------------------------|----------------------------------|----------------------|
| Principal | Service (shared secret) | Workload (URI SAN in X.509 cert) | Human user / CLI session |
| Credential lifetime | Weeks to years | Minutes to hours (auto-rotated) | Minutes (access) + refresh |
| Secret on disk / env | Yes (high blast radius) | **None** (fetched over host UDS) | **None** (`code_verifier` is ephemeral) |
| Revocation / rotation | Coordinated restart or dual-read | Automatic via SPIRE Workload API | Short TTL + OIDC introspection/revocation |

## Service-to-Service mTLS with `go-spiffe/v2`

A SPIFFE ID is a structured URI carried inside an X.509 certificate's Subject Alternative Name (SAN), such as:

```text
spiffe://prod.example.org/ns/payments/sa/checkout-api
```

Instead of mounting static `.pem` files and writing `GetCertificate` reload loops by hand, your Go service connects to the node-local **SPIRE Agent** over a Unix domain socket (`SPIFFE_ENDPOINT_SOCKET=unix:///run/spire/sockets/agent.sock`). `workloadapi.NewX509Source` streams rotated SVIDs and trust bundles into memory automatically:

```go
package identity

import (
	"context"
	"fmt"
	"net/http"
	"time"

	"github.com/spiffe/go-spiffe/v2/spiffeid"
	"github.com/spiffe/go-spiffe/v2/spiffetls/tlsconfig"
	"github.com/spiffe/go-spiffe/v2/workloadapi"
)

// NewSPIFFEServer configures an HTTP server that authenticates callers by SPIFFE ID.
func NewSPIFFEServer(ctx context.Context, addr string, allowedCaller string, handler http.Handler) (*http.Server, func(), error) {
	source, err := workloadapi.NewX509Source(ctx)
	if err != nil {
		return nil, nil, fmt.Errorf("connect SPIFFE workload API: %w", err)
	}

	callerID := spiffeid.RequireFromString(allowedCaller)
	tlsCfg := tlsconfig.MTLSServerConfig(source, source, tlsconfig.AuthorizeID(callerID))
	tlsCfg.MinVersion = 0x0304 // Require TLS 1.3 when peers support it (or tls.VersionTLS12).

	srv := &http.Server{
		Addr:              addr,
		Handler:           handler,
		TLSConfig:         tlsCfg,
		ReadHeaderTimeout: 5 * time.Second,
	}
	cleanup := func() { _ = source.Close() }
	return srv, cleanup, nil
}

// NewSPIFFEClient configures an HTTP client that verifies the server's exact SPIFFE ID.
func NewSPIFFEClient(ctx context.Context, expectedServerID string) (*http.Client, func(), error) {
	source, err := workloadapi.NewX509Source(ctx)
	if err != nil {
		return nil, nil, fmt.Errorf("connect SPIFFE workload API: %w", err)
	}

	serverID := spiffeid.RequireFromString(expectedServerID)
	tlsCfg := tlsconfig.MTLSClientConfig(source, source, tlsconfig.AuthorizeID(serverID))

	client := &http.Client{
		Timeout:   10 * time.Second,
		Transport: &http.Transport{TLSClientConfig: tlsCfg},
	}
	return client, func() { _ = source.Close() }, nil
}
```

> [!IMPORTANT]
> Never pass `tlsconfig.AuthorizeAny()` in production. Always pin the peer's exact `spiffeid.ID` (`AuthorizeID`), an explicit allowlist (`AuthorizeOneOf`), or a trust domain (`AuthorizeMemberOf`) so a compromised workload in another namespace cannot impersonate a privileged caller.

### Extracting the Caller's SPIFFE ID in Middleware

When an endpoint accepts multiple authorized callers (via `AuthorizeOneOf`), extract the verified `spiffeid.ID` from `r.TLS.PeerCertificates[0]` to drive fine-grained authorization and audit logging:

```go
package identity

import (
	"net/http"

	"github.com/spiffe/go-spiffe/v2/spiffeid"
	"github.com/spiffe/go-spiffe/v2/svid/x509svid"
)

func CallerSPIFFEID(r *http.Request) (spiffeid.ID, bool) {
	if r.TLS == nil || len(r.TLS.PeerCertificates) == 0 {
		return spiffeid.ID{}, false
	}
	id, err := x509svid.IDFromCert(r.TLS.PeerCertificates[0])
	if err != nil {
		return spiffeid.ID{}, false
	}
	return id, true
}
```

## Human & CLI Authentication with OIDC + PKCE (`S256`)

When a Go CLI or desktop/web client authenticates a human user against an OIDC provider (Okta, Entra ID, Keycloak, Dex), it cannot keep a confidential `client_secret` safely. **PKCE (RFC 7636)** binds the authorization code to a one-time cryptographic secret (`code_verifier`) held only in the client's memory:

```text
CLI / App                               OIDC Provider
   │ 1. verifier = random(32B)               │
   │    challenge = base64url(sha256(ver))   │
   │ 2. /authorize?code_challenge=...        │
   ├────────────────────────────────────────►│
   │ 3. user logs in -> returns ?code=...    │
   │◄────────────────────────────────────────┤
   │ 4. POST /token (code + code_verifier)   │
   ├────────────────────────────────────────►│
   │ 5. verifies sha256(verifier)==challenge │
   │◄────────────────────────────────────────┤
   │    returns id_token + access_token      │
```

Generate the PKCE pair and state/nonce using `crypto/rand`, verify the OIDC ID token with `coreos/go-oidc/v3`, and bind the token check to `iss`, `aud`, `exp`, and `nonce`:

```go
package oidcpkce

import (
	"context"
	"crypto/rand"
	"crypto/sha256"
	"crypto/subtle"
	"encoding/base64"
	"errors"
	"fmt"
	"net/http"
	"time"

	"github.com/coreos/go-oidc/v3/oidc"
	"golang.org/x/oauth2"
)

type PKCEChallenge struct {
	Verifier  string
	Challenge string
	Method    string
	State     string
	Nonce     string
}

func NewPKCEChallenge() (PKCEChallenge, error) {
	verifier, err := randomURLToken(32)
	if err != nil {
		return PKCEChallenge{}, err
	}
	state, err := randomURLToken(16)
	if err != nil {
		return PKCEChallenge{}, err
	}
	nonce, err := randomURLToken(16)
	if err != nil {
		return PKCEChallenge{}, err
	}

	sum := sha256.Sum256([]byte(verifier))
	challenge := base64.RawURLEncoding.EncodeToString(sum[:])

	return PKCEChallenge{
		Verifier:  verifier,
		Challenge: challenge,
		Method:    "S256",
		State:     state,
		Nonce:     nonce,
	}, nil
}

func randomURLToken(numBytes int) (string, error) {
	b := make([]byte, numBytes)
	if _, err := rand.Read(b); err != nil {
		return "", fmt.Errorf("crypto rand: %w", err)
	}
	return base64.RawURLEncoding.EncodeToString(b), nil
}

func VerifyPKCE(verifier, expectedChallenge string) bool {
	sum := sha256.Sum256([]byte(verifier))
	got := base64.RawURLEncoding.EncodeToString(sum[:])
	return subtle.ConstantTimeCompare([]byte(got), []byte(expectedChallenge)) == 1
}

type Authenticator struct {
	oauthCfg oauth2.Config
	verifier *oidc.IDTokenVerifier
}

func NewAuthenticator(ctx context.Context, issuerURL, clientID, redirectURL string) (*Authenticator, error) {
	httpClient := &http.Client{Timeout: 10 * time.Second}
	ctx = oidc.ClientContext(ctx, httpClient)

	provider, err := oidc.NewProvider(ctx, issuerURL)
	if err != nil {
		return nil, fmt.Errorf("discover oidc provider: %w", err)
	}
	return &Authenticator{
		oauthCfg: oauth2.Config{
			ClientID:    clientID,
			Endpoint:    provider.Endpoint(),
			RedirectURL: redirectURL,
			Scopes:      []string{oidc.ScopeOpenID, "profile", "email"},
		},
		verifier: provider.Verifier(&oidc.Config{ClientID: clientID}),
	}, nil
}

func (a *Authenticator) ExchangeAndVerify(ctx context.Context, pkce PKCEChallenge, gotState, code string) (*oidc.IDToken, error) {
	if subtle.ConstantTimeCompare([]byte(gotState), []byte(pkce.State)) != 1 {
		return nil, errors.New("state mismatch")
	}
	tok, err := a.oauthCfg.Exchange(ctx, code, oauth2.VerifierOption(pkce.Verifier))
	if err != nil {
		return nil, fmt.Errorf("token exchange: %w", err)
	}
	rawID, ok := tok.Extra("id_token").(string)
	if !ok || rawID == "" {
		return nil, errors.New("missing id_token in response")
	}
	idToken, err := a.verifier.Verify(ctx, rawID)
	if err != nil {
		return nil, fmt.Errorf("verify id_token: %w", err)
	}
	if subtle.ConstantTimeCompare([]byte(idToken.Nonce), []byte(pkce.Nonce)) != 1 {
		return nil, errors.New("nonce mismatch")
	}
	return idToken, nil
}
```

> [!TIP]
> For CLI tools, bind the local callback server strictly to `127.0.0.1:0` (ephemeral loopback port), shut it down immediately after receiving the single callback, and validate `state` in constant time before calling `oauthCfg.Exchange`.

## Testing PKCE S256 & SPIFFE ID Extraction

```go
package oidcpkce

import (
	"crypto/ecdsa"
	"crypto/elliptic"
	"crypto/rand"
	"crypto/tls"
	"crypto/x509"
	"math/big"
	"net/http"
	"net/url"
	"testing"
	"time"
)

func TestPKCEChallengeAndVerify(t *testing.T) {
	p, err := NewPKCEChallenge()
	if err != nil {
		t.Fatalf("NewPKCEChallenge: %v", err)
	}
	if p.Method != "S256" || len(p.Verifier) < 43 {
		t.Fatalf("unexpected PKCE parameters: %+v", p)
	}
	if !VerifyPKCE(p.Verifier, p.Challenge) {
		t.Fatal("expected valid PKCE verifier to pass")
	}
	if VerifyPKCE(p.Verifier+"tamper", p.Challenge) {
		t.Fatal("expected tampered PKCE verifier to fail")
	}
}

func TestExtractSPIFFEURIFromPeerCert(t *testing.T) {
	key, err := ecdsa.GenerateKey(elliptic.P256(), rand.Reader)
	if err != nil {
		t.Fatal(err)
	}
	uri, err := url.Parse("spiffe://prod.example.org/ns/payments/sa/checkout")
	if err != nil {
		t.Fatal(err)
	}
	tmpl := &x509.Certificate{
		SerialNumber: big.NewInt(1),
		NotBefore:    time.Now().Add(-time.Minute),
		NotAfter:     time.Now().Add(time.Hour),
		URIs:         []*url.URL{uri},
	}
	der, err := x509.CreateCertificate(rand.Reader, tmpl, tmpl, &key.PublicKey, key)
	if err != nil {
		t.Fatal(err)
	}
	cert, err := x509.ParseCertificate(der)
	if err != nil {
		t.Fatal(err)
	}

	req := &http.Request{TLS: &tls.ConnectionState{PeerCertificates: []*x509.Certificate{cert}}}
	if len(req.TLS.PeerCertificates[0].URIs) != 1 || req.TLS.PeerCertificates[0].URIs[0].String() != uri.String() {
		t.Fatalf("unexpected SPIFFE URI SAN: %v", req.TLS.PeerCertificates[0].URIs)
	}
}
```

## Production Checklist

- [ ] No static inter-service API keys or mounted long-lived `.pem` keys; workloads consume SVIDs from `SPIFFE_ENDPOINT_SOCKET`.
- [ ] Every SPIFFE mTLS config uses `AuthorizeID`, `AuthorizeOneOf`, or `AuthorizeMemberOf` (never `AuthorizeAny` in production).
- [ ] OIDC flows use `S256` PKCE, validate `state` and `nonce` in constant time, and enforce `iss`, `aud`, and `exp`.
- [ ] Outbound OIDC discovery/JWKS `http.Client` sets an explicit `Timeout` and disables unexpected redirects.

## Related Chapters

- [171. TLS and mTLS Deep Dive](171-tls-mtls-deep-dive.md)
- [172. Authn and Authz Patterns](172-authn-authz-patterns.md)
- [174. JWT and Token Validation](174-jwt-and-token-validation.md)
- [179. Runtime Secret Zeroization](179-runtime-secret-zeroization.md)
