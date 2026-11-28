---
title: Writing Custom OpenTofu Providers in Go
---

# Writing Custom OpenTofu Providers in Go

When an internal platform service, SaaS tool, or homegrown control plane lacks a public provider, teams often fall back to `local-exec` curl scripts wrapped around `null_resource` or `terraform_data`. Those scripts have no real diff, no drift detection, and no import path. Writing a small custom provider in Go gives your internal API first-class resources, schema validation, state tracking, and `tofu plan` diffs. This chapter walks through building, testing, and debugging a provider using `terraform-plugin-framework` for OpenTofu 1.13.2.

![Custom OpenTofu provider communication over go-plugin gRPC protocol v6 using terraform-plugin-framework to execute CRUD against an external REST API.](../../images/diagram-opentofu-plugin-grpc.svg)

## Learning goals

- Explain how OpenTofu Core communicates with provider binaries over gRPC protocol v6
- Implement `provider.Provider`, `resource.Resource`, and `datasource.DataSource` with `terraform-plugin-framework`
- Handle 404 drift cleanly in `Read`, force replacement via plan modifiers, and support `ImportState`
- Iterate locally with `.tofurc` `dev_overrides` and verify CRUD + drift with `TF_ACC=1` acceptance tests

## How OpenTofu Speaks to a Provider

An OpenTofu provider is a standalone Go binary launched by `tofu` as a local subprocess via HashiCorp's `go-plugin` library. Once started, OpenTofu Core and the provider exchange protobuf messages over a local gRPC channel (Protocol **v6** is the modern standard for `terraform-plugin-framework`; OpenTofu 1.13.2 speaks both v5 and v6 natively).

Core RPC lifecycle calls include:

- `GetProviderSchema` — discovers resource/data source attributes and types during `validate` and `plan`.
- `ConfigureProvider` — passes `provider { ... }` block settings (base URL, tokens, timeouts).
- `PlanResourceChange` — evaluates `PlanModifiers` (such as `RequiresReplace` or `UseStateForUnknown`).
- `ApplyResourceChange` — triggers `Create`, `Update`, or `Delete`.
- `ReadResource` — refreshes state during `plan` to detect out-of-band drift.
- `ImportResourceState` — maps an external ID into state attributes.

> [!NOTE]
> Use `github.com/hashicorp/terraform-plugin-framework` for all new providers. The older `terraform-plugin-sdk/v2` relies on protocol v5, untyped `schema.ResourceData` maps, and cannot represent null vs zero-value cleanly. Providers built with `terraform-plugin-framework` work identically on OpenTofu 1.13.2 without fork-specific shims.

## Project Layout and Entry Point (`main.go`)

A minimal provider repository follows Go module conventions:

```text
opentofu-provider-servicecatalog/
├── go.mod
├── main.go
└── internal/
    └── provider/
        ├── provider.go
        ├── provider_test.go
        ├── service_resource.go
        └── service_resource_test.go
```

`main.go` serves the provider over gRPC v6 using `providerserver.Serve`. Supporting `-debug` lets you attach Delve (`dlv`) and step through `Create` or `Read` live while `tofu apply` runs in another terminal:

```go
package main

import (
	"context"
	"flag"
	"log"

	"github.com/acme/opentofu-provider-servicecatalog/internal/provider"
	"github.com/hashicorp/terraform-plugin-framework/providerserver"
)

var version = "dev"

func main() {
	var debug bool
	flag.BoolVar(&debug, "debug", false, "set to true to run with debugger support")
	flag.Parse()

	opts := providerserver.ServeOpts{
		Address: "registry.opentofu.org/acme/servicecatalog",
		Debug:   debug,
	}

	if err := providerserver.Serve(context.Background(), provider.New(version), opts); err != nil {
		log.Fatal(err.Error())
	}
}
```

## Implementing the Provider (`provider.go`)

The `Provider` struct defines configuration arguments (`endpoint`, `api_token`), reads environment variable fallbacks, constructs an API client, and passes it to resources and data sources via `resp.ResourceData` and `resp.DataSourceData`:

```go
package provider

import (
	"context"
	"net/http"
	"os"
	"time"

	"github.com/hashicorp/terraform-plugin-framework/datasource"
	"github.com/hashicorp/terraform-plugin-framework/provider"
	"github.com/hashicorp/terraform-plugin-framework/provider/schema"
	"github.com/hashicorp/terraform-plugin-framework/resource"
	"github.com/hashicorp/terraform-plugin-framework/types"
)

var _ provider.Provider = &CatalogProvider{}

type CatalogProvider struct {
	version string
}

type CatalogProviderModel struct {
	Endpoint types.String `tfsdk:"endpoint"`
	APIToken types.String `tfsdk:"api_token"`
}

type Client struct {
	BaseURL    string
	Token      string
	HTTPClient *http.Client
}

func New(version string) func() provider.Provider {
	return func() provider.Provider {
		return &CatalogProvider{version: version}
	}
}

func (p *CatalogProvider) Metadata(_ context.Context, _ provider.MetadataRequest, resp *provider.MetadataResponse) {
	resp.TypeName = "servicecatalog"
	resp.Version = p.version
}

func (p *CatalogProvider) Schema(_ context.Context, _ provider.SchemaRequest, resp *provider.SchemaResponse) {
	resp.Schema = schema.Schema{
		Attributes: map[string]schema.Attribute{
			"endpoint": schema.StringAttribute{
				Optional:    true,
				Description: "Base URL of the internal Service Catalog API (or SERVICECATALOG_ENDPOINT).",
			},
			"api_token": schema.StringAttribute{
				Optional:    true,
				Sensitive:   true,
				Description: "Bearer token for authentication (or SERVICECATALOG_TOKEN).",
			},
		},
	}
}

func (p *CatalogProvider) Configure(ctx context.Context, req provider.ConfigureRequest, resp *provider.ConfigureResponse) {
	var cfg CatalogProviderModel
	resp.Diagnostics.Append(req.Config.Get(ctx, &cfg)...)
	if resp.Diagnostics.HasError() {
		return
	}

	endpoint := os.Getenv("SERVICECATALOG_ENDPOINT")
	if !cfg.Endpoint.IsNull() {
		endpoint = cfg.Endpoint.ValueString()
	}
	token := os.Getenv("SERVICECATALOG_TOKEN")
	if !cfg.APIToken.IsNull() {
		token = cfg.APIToken.ValueString()
	}

	if endpoint == "" {
		resp.Diagnostics.AddError("Missing API Endpoint", "Set endpoint in provider block or SERVICECATALOG_ENDPOINT.")
		return
	}

	client := &Client{
		BaseURL:    endpoint,
		Token:      token,
		HTTPClient: &http.Client{Timeout: 15 * time.Second},
	}
	resp.ResourceData = client
	resp.DataSourceData = client
}

func (p *CatalogProvider) Resources(_ context.Context) []func() resource.Resource {
	return []func() resource.Resource{NewServiceResource}
}

func (p *CatalogProvider) DataSources(_ context.Context) []func() datasource.DataSource {
	return nil
}
```

Notice how `CatalogProvider` supports environment variables by default so callers never have to hardcode `api_token` in `.tf` files.

## Implementing a Resource with Schema, Plan Modifiers, CRUD, and Import

A resource embeds strongly-typed `tfsdk` fields, declares schema constraints and plan modifiers, and implements `Create`, `Read`, `Update`, `Delete`, and `ImportState`:

```go
package provider

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"net/http"

	"github.com/hashicorp/terraform-plugin-framework/path"
	"github.com/hashicorp/terraform-plugin-framework/resource"
	"github.com/hashicorp/terraform-plugin-framework/resource/schema"
	"github.com/hashicorp/terraform-plugin-framework/resource/schema/planmodifier"
	"github.com/hashicorp/terraform-plugin-framework/resource/schema/stringplanmodifier"
	"github.com/hashicorp/terraform-plugin-framework/types"
)

var (
	_ resource.Resource                = &ServiceResource{}
	_ resource.ResourceWithImportState = &ServiceResource{}
)

type ServiceResource struct {
	client *Client
}

type ServiceResourceModel struct {
	ID    types.String `tfsdk:"id"`
	Name  types.String `tfsdk:"name"`
	Owner types.String `tfsdk:"owner"`
	Tier  types.String `tfsdk:"tier"`
}

func NewServiceResource() resource.Resource {
	return &ServiceResource{}
}

func (r *ServiceResource) Metadata(_ context.Context, req resource.MetadataRequest, resp *resource.MetadataResponse) {
	resp.TypeName = req.ProviderTypeName + "_service"
}

func (r *ServiceResource) Schema(_ context.Context, _ resource.SchemaRequest, resp *resource.SchemaResponse) {
	resp.Schema = schema.Schema{
		Attributes: map[string]schema.Attribute{
			"id": schema.StringAttribute{
				Computed: true,
				PlanModifiers: []planmodifier.String{
					stringplanmodifier.UseStateForUnknown(),
				},
			},
			"name": schema.StringAttribute{
				Required: true,
				PlanModifiers: []planmodifier.String{
					stringplanmodifier.RequiresReplace(),
				},
			},
			"owner": schema.StringAttribute{
				Required: true,
			},
			"tier": schema.StringAttribute{
				Optional: true,
				Computed: true,
			},
		},
	}
}

func (r *ServiceResource) Configure(_ context.Context, req resource.ConfigureRequest, resp *resource.ConfigureResponse) {
	if req.ProviderData == nil {
		return
	}
	client, ok := req.ProviderData.(*Client)
	if !ok {
		resp.Diagnostics.AddError("Unexpected Resource Configure Type", "Expected *Client")
		return
	}
	r.client = client
}

func (r *ServiceResource) Create(ctx context.Context, req resource.CreateRequest, resp *resource.CreateResponse) {
	var plan ServiceResourceModel
	resp.Diagnostics.Append(req.Plan.Get(ctx, &plan)...)
	if resp.Diagnostics.HasError() {
		return
	}

	payload, _ := json.Marshal(map[string]string{
		"name":  plan.Name.ValueString(),
		"owner": plan.Owner.ValueString(),
		"tier":  plan.Tier.ValueString(),
	})

	httpReq, err := http.NewRequestWithContext(ctx, http.MethodPost, r.client.BaseURL+"/v1/services", bytes.NewReader(payload))
	if err != nil {
		resp.Diagnostics.AddError("Request Error", err.Error())
		return
	}
	httpReq.Header.Set("Authorization", "Bearer "+r.client.Token)
	httpReq.Header.Set("Content-Type", "application/json")

	httpResp, err := r.client.HTTPClient.Do(httpReq)
	if err != nil {
		resp.Diagnostics.AddError("API Call Failed", err.Error())
		return
	}
	defer httpResp.Body.Close()

	if httpResp.StatusCode >= 300 {
		resp.Diagnostics.AddError("API Error", fmt.Sprintf("POST /v1/services returned %d", httpResp.StatusCode))
		return
	}

	var out struct {
		ID   string `json:"id"`
		Tier string `json:"tier"`
	}
	if err := json.NewDecoder(httpResp.Body).Decode(&out); err != nil {
		resp.Diagnostics.AddError("Decode Error", err.Error())
		return
	}

	plan.ID = types.StringValue(out.ID)
	plan.Tier = types.StringValue(out.Tier)
	resp.Diagnostics.Append(resp.State.Set(ctx, &plan)...)
}

func (r *ServiceResource) Read(ctx context.Context, req resource.ReadRequest, resp *resource.ReadResponse) {
	var state ServiceResourceModel
	resp.Diagnostics.Append(req.State.Get(ctx, &state)...)
	if resp.Diagnostics.HasError() {
		return
	}

	httpReq, _ := http.NewRequestWithContext(ctx, http.MethodGet, r.client.BaseURL+"/v1/services/"+state.ID.ValueString(), nil)
	httpReq.Header.Set("Authorization", "Bearer "+r.client.Token)

	httpResp, err := r.client.HTTPClient.Do(httpReq)
	if err != nil {
		resp.Diagnostics.AddError("Read Failed", err.Error())
		return
	}
	defer httpResp.Body.Close()

	if httpResp.StatusCode == http.StatusNotFound {
		// Crucial: tell OpenTofu the object was deleted out-of-band so the next plan recreates it.
		resp.State.RemoveResource(ctx)
		return
	}

	var out struct {
		Name  string `json:"name"`
		Owner string `json:"owner"`
		Tier  string `json:"tier"`
	}
	if err := json.NewDecoder(httpResp.Body).Decode(&out); err != nil {
		resp.Diagnostics.AddError("Decode Error", err.Error())
		return
	}

	state.Name = types.StringValue(out.Name)
	state.Owner = types.StringValue(out.Owner)
	state.Tier = types.StringValue(out.Tier)
	resp.Diagnostics.Append(resp.State.Set(ctx, &state)...)
}

func (r *ServiceResource) Update(ctx context.Context, req resource.UpdateRequest, resp *resource.UpdateResponse) {
	var plan ServiceResourceModel
	resp.Diagnostics.Append(req.Plan.Get(ctx, &plan)...)
	if resp.Diagnostics.HasError() {
		return
	}
	// Issue PUT/PATCH to r.client.BaseURL + "/v1/services/" + plan.ID.ValueString()
	// Then copy server-returned values into plan and call resp.State.Set(ctx, &plan)
	resp.Diagnostics.Append(resp.State.Set(ctx, &plan)...)
}

func (r *ServiceResource) Delete(ctx context.Context, req resource.DeleteRequest, resp *resource.DeleteResponse) {
	var state ServiceResourceModel
	resp.Diagnostics.Append(req.State.Get(ctx, &state)...)
	if resp.Diagnostics.HasError() {
		return
	}

	httpReq, _ := http.NewRequestWithContext(ctx, http.MethodDelete, r.client.BaseURL+"/v1/services/"+state.ID.ValueString(), nil)
	httpReq.Header.Set("Authorization", "Bearer "+r.client.Token)

	httpResp, err := r.client.HTTPClient.Do(httpReq)
	if err != nil {
		resp.Diagnostics.AddError("Delete Failed", err.Error())
		return
	}
	defer httpResp.Body.Close()

	if httpResp.StatusCode != http.StatusNotFound && httpResp.StatusCode >= 300 {
		resp.Diagnostics.AddError("API Error", fmt.Sprintf("DELETE returned %d", httpResp.StatusCode))
	}
}

func (r *ServiceResource) ImportState(ctx context.Context, req resource.ImportStateRequest, resp *resource.ImportStateResponse) {
	resource.ImportStatePassthroughID(ctx, path.Root("id"), req, resp)
}
```

Pay close attention to three details in that implementation:

1. **`UseStateForUnknown()` on `id`**: Prevents `id` from showing `(known after apply)` on every in-place `owner` update.
2. **`RequiresReplace()` on `name`**: Tells OpenTofu's planner that renaming `name` forces destroy-and-create rather than calling `Update`.
3. **404 handling in `Read` and `Delete`**: Returning `resp.State.RemoveResource(ctx)` on a 404 in `Read` lets OpenTofu notice out-of-band deletions cleanly during `tofu plan`, and treating 404 as success in `Delete` guarantees idempotency.

## Local Development With `dev_overrides`

While iterating locally, compile the binary with `go build -o ~/bin/terraform-provider-servicecatalog .` (the binary prefix remains `terraform-provider-*` for compatibility with the shared plugin protocol) and point OpenTofu to it via `~/.tofurc`:

```hcl
# ~/.tofurc
provider_installation {
  dev_overrides {
    "registry.opentofu.org/acme/servicecatalog" = "/home/user/bin"
  }
  direct {}
}
```

When `dev_overrides` is active, **do not run `tofu init`**; run `tofu plan` and `tofu apply` directly. OpenTofu prints a clear warning banner confirming it is executing your local build instead of a registry download.

## Acceptance Testing (`TF_ACC=1`)

Unit tests cover serialization logic, but acceptance tests using `github.com/hashicorp/terraform-plugin-testing/helper/resource` exercise the real OpenTofu binary against a test HTTP server (or sandbox API) end-to-end—including Create, idempotent re-plan, Update, and `tofu import`:

```go
package provider

import (
	"net/http"
	"net/http/httptest"
	"testing"

	"github.com/hashicorp/terraform-plugin-framework/providerserver"
	"github.com/hashicorp/terraform-plugin-go/tfprotov6"
	"github.com/hashicorp/terraform-plugin-testing/helper/resource"
)

func TestAccServiceResource(t *testing.T) {
	// Point TF_ACC_TERRAFORM_PATH=/usr/local/bin/tofu in CI so plugin-testing drives OpenTofu
	srv := startFakeCatalogServer(t)
	defer srv.Close()

	resource.Test(t, resource.TestCase{
		ProtoV6ProviderFactories: map[string]func() (tfprotov6.ProviderServer, error){
			"servicecatalog": providerserver.NewProtocol6WithError(New("test")()),
		},
		Steps: []resource.TestStep{
			{
				Config: `
provider "servicecatalog" {
  endpoint  = "` + srv.URL + `"
  api_token = "test-token"
}
resource "servicecatalog_service" "payments" {
  name  = "payments-api"
  owner = "team-checkout"
}
`,
				Check: resource.ComposeAggregateTestCheckFunc(
					resource.TestCheckResourceAttr("servicecatalog_service.payments", "owner", "team-checkout"),
					resource.TestCheckResourceAttrSet("servicecatalog_service.payments", "id"),
				),
			},
			{
				ResourceName:      "servicecatalog_service.payments",
				ImportState:       true,
				ImportStateVerify: true,
			},
			{
				Config: `
provider "servicecatalog" {
  endpoint  = "` + srv.URL + `"
  api_token = "test-token"
}
resource "servicecatalog_service" "payments" {
  name  = "payments-api"
  owner = "team-core"
}
`,
				Check: resource.TestCheckResourceAttr("servicecatalog_service.payments", "owner", "team-core"),
			},
		},
	})
}
```

Run the suite against OpenTofu 1.13.2 in CI:

```bash
TF_ACC=1 TF_ACC_TERRAFORM_PATH="$(command -v tofu)" go test -v ./...
```

Notice `TF_ACC_TERRAFORM_PATH`: setting it to the `tofu` binary ensures `terraform-plugin-testing` drives OpenTofu 1.13.2 rather than looking for a `terraform` executable on `PATH`. After tests pass, package multi-OS/arch binaries with GoReleaser, sign `SHA256SUMS` with GPG, and publish either to the OpenTofu Registry or your air-gapped mirror ([OCI Registries, Plugin Caching, and Air-Gapped Mirrors](../03-providers-and-state/08-oci-registries-and-airgapped-mirrors.md)).

## Summary

- Custom providers replace fragile `local-exec` wrappers with strongly typed schemas, drift detection, and `tofu plan` previews over gRPC Protocol v6.
- Build with `terraform-plugin-framework`, use `UseStateForUnknown()` on server-generated IDs, handle 404 in `Read` with `RemoveResource`, and implement `ImportState`.
- Iterate rapidly using `dev_overrides` in `~/.tofurc`, and run `TF_ACC=1` acceptance tests against the real `tofu` binary (`TF_ACC_TERRAFORM_PATH`).
