---
title: Writing Custom OpenTofu Providers in Go
---

# Writing Custom OpenTofu Providers in Go

When an organization relies on an internal control plane, a proprietary SaaS API, or a platform service without an official registry provider, shell-based `local-exec` provisioners quickly become brittle: they lack drift detection, state tracking, diff previews, and idempotent updates. Writing a custom OpenTofu provider in Go bridges that gap by exposing your API as declarative resources and data sources with full plan/apply lifecycle semantics.

![Custom OpenTofu provider communication over go-plugin gRPC protocol v6 using terraform-plugin-framework to execute CRUD against an external REST API.](../../images/diagram-opentofu-plugin-grpc.svg)

## Plugin Architecture and Protocol v6

OpenTofu does not compile providers into its core binary. Every provider is an independent Go executable launched by OpenTofu as a local subprocess over `hashicorp/go-plugin` using **gRPC Protocol v6** (or legacy v5).

1. **Discovery**: During `tofu init`, OpenTofu resolves providers from `.terraform.lock.hcl`, OCI/HTTPS registries, or local filesystem mirrors, verifying SHA-256 checksums and GPG signatures.
2. **Handshake**: When `tofu plan` or `tofu apply` starts, OpenTofu spawns the provider binary, exchanges a magic cookie (`TF_PLUGIN_MAGIC_COOKIE`), negotiates gRPC Protocol v6, and opens a bidirectional gRPC channel over loopback TCP or Unix domain sockets.
3. **RPC Lifecycle**: OpenTofu sends typed protobuf messages (`GetProviderSchema`, `ConfigureProvider`, `PlanResourceChange`, `ApplyResourceChange`, `ReadResource`, `ImportResourceState`) to the Go process, which translates them into HTTP/gRPC calls against your backend API.

> [!NOTE]
> Use `github.com/hashicorp/terraform-plugin-framework` (Protocol v6) for all new providers. The older `terraform-plugin-sdk/v2` (Protocol v5) is in maintenance mode, lacks native support for nested object/list types without `TypeList MaxItems: 1` hacks, and has weaker null/unknown handling. OpenTofu is wire-compatible with `terraform-plugin-framework` and `terraform-plugin-go`.

## Project Layout and Dependencies

Initialize a standard Go module for a fictional internal service-catalog provider (`terraform-provider-catalog`):

```text
terraform-provider-catalog/
├── go.mod
├── main.go
├── internal/
│   ├── client/
│   │   └── client.go              # Typed HTTP client for the internal REST API
│   └── provider/
│       ├── provider.go            # Provider schema, Configure, Resources(), DataSources()
│       ├── service_resource.go    # CRUD + ImportState for catalog_service
│       └── service_resource_test.go
└── examples/
    └── main.tf
```

```bash
mkdir -p terraform-provider-catalog/internal/{client,provider}
cd terraform-provider-catalog
go mod init github.com/acme-platform/terraform-provider-catalog
go get github.com/hashicorp/terraform-plugin-framework@latest
go get github.com/hashicorp/terraform-plugin-go@latest
go get github.com/hashicorp/terraform-plugin-log@latest
go get github.com/hashicorp/terraform-plugin-testing@latest
```

## Entry Point and Provider Configuration

`main.go` delegates directly to `providerserver.Serve` using Protocol v6 (`Address` must match the registry coordinates used in `required_providers`):

```go
// main.go
package main

import (
	"context"
	"flag"
	"log"

	"github.com/acme-platform/terraform-provider-catalog/internal/provider"
	"github.com/hashicorp/terraform-plugin-framework/providerserver"
)

var version = "dev"

func main() {
	var debug bool
	flag.BoolVar(&debug, "debug", false, "set to true to run the provider with support for debuggers like delve")
	flag.Parse()

	opts := providerserver.ServeOpts{
		Address: "registry.opentofu.org/acme-platform/catalog",
		Debug:   debug,
	}

	if err := providerserver.Serve(context.Background(), provider.New(version), opts); err != nil {
		log.Fatal(err.Error())
	}
}
```

Next, implement the `provider.Provider` interface in `internal/provider/provider.go`. A production provider reads configuration from HCL attributes **and** falls back to environment variables (`CATALOG_ENDPOINT`, `CATALOG_TOKEN`), returning structured `diag.Diagnostics` rather than panicking or calling `os.Exit`.

```go
// internal/provider/provider.go
package provider

import (
	"context"
	"os"

	"github.com/acme-platform/terraform-provider-catalog/internal/client"
	"github.com/hashicorp/terraform-plugin-framework/datasource"
	"github.com/hashicorp/terraform-plugin-framework/path"
	"github.com/hashicorp/terraform-plugin-framework/provider"
	"github.com/hashicorp/terraform-plugin-framework/provider/schema"
	"github.com/hashicorp/terraform-plugin-framework/resource"
	"github.com/hashicorp/terraform-plugin-framework/types"
)

var _ provider.Provider = (*CatalogProvider)(nil)

type CatalogProvider struct {
	version string
}

type CatalogProviderModel struct {
	Endpoint types.String `tfsdk:"endpoint"`
	Token    types.String `tfsdk:"token"`
}

func New(version string) func() provider.Provider {
	return func() provider.Provider {
		return &CatalogProvider{version: version}
	}
}

func (p *CatalogProvider) Metadata(_ context.Context, _ provider.MetadataRequest, resp *provider.MetadataResponse) {
	resp.TypeName = "catalog"
	resp.Version = p.version
}

func (p *CatalogProvider) Schema(_ context.Context, _ provider.SchemaRequest, resp *provider.SchemaResponse) {
	resp.Schema = schema.Schema{
		Description: "Manages services in the internal ACME Service Catalog.",
		Attributes: map[string]schema.Attribute{
			"endpoint": schema.StringAttribute{
				Optional:    true,
				Description: "Base URL of the Catalog API. Defaults to CATALOG_ENDPOINT.",
			},
			"token": schema.StringAttribute{
				Optional:    true,
				Sensitive:   true,
				Description: "Bearer token for API authentication. Defaults to CATALOG_TOKEN.",
			},
		},
	}
}

func (p *CatalogProvider) Configure(ctx context.Context, req provider.ConfigureRequest, resp *provider.ConfigureResponse) {
	var config CatalogProviderModel
	resp.Diagnostics.Append(req.Config.Get(ctx, &config)...)
	if resp.Diagnostics.HasError() {
		return
	}

	if config.Endpoint.IsUnknown() {
		resp.Diagnostics.AddAttributeError(
			path.Root("endpoint"),
			"Unknown Catalog API Endpoint",
			"Cannot configure provider while endpoint is unknown during plan.",
		)
	}
	if config.Token.IsUnknown() {
		resp.Diagnostics.AddAttributeError(
			path.Root("token"),
			"Unknown Catalog API Token",
			"Cannot configure provider while token is unknown during plan.",
		)
	}
	if resp.Diagnostics.HasError() {
		return
	}

	endpoint := os.Getenv("CATALOG_ENDPOINT")
	if !config.Endpoint.IsNull() {
		endpoint = config.Endpoint.ValueString()
	}

	token := os.Getenv("CATALOG_TOKEN")
	if !config.Token.IsNull() {
		token = config.Token.ValueString()
	}

	if endpoint == "" {
		resp.Diagnostics.AddAttributeError(
			path.Root("endpoint"),
			"Missing Catalog API Endpoint",
			"Set endpoint in the provider block or export CATALOG_ENDPOINT.",
		)
	}
	if token == "" {
		resp.Diagnostics.AddAttributeError(
			path.Root("token"),
			"Missing Catalog API Token",
			"Set token in the provider block or export CATALOG_TOKEN.",
		)
	}
	if resp.Diagnostics.HasError() {
		return
	}

	c := client.New(endpoint, token)
	resp.DataSourceData = c
	resp.ResourceData = c
}

func (p *CatalogProvider) Resources(_ context.Context) []func() resource.Resource {
	return []func() resource.Resource{
		NewServiceResource,
	}
}

func (p *CatalogProvider) DataSources(_ context.Context) []func() datasource.DataSource {
	return nil
}
```

## Implementing a Full CRUD Resource with Plan Modifiers and Import

A well-behaved OpenTofu resource implements `Create`, `Read`, `Update`, `Delete`, and `ImportState`. Pay special attention to two framework primitives:

- `stringplanmodifier.UseStateForUnknown()`: Prevents OpenTofu from marking computed fields like `id` as `(known after apply)` on every unrelated in-place update.
- `stringplanmodifier.RequiresReplace()`: Forces destroy-and-recreate when an immutable field (such as `slug`) changes in HCL.

```go
// internal/provider/service_resource.go
package provider

import (
	"context"
	"errors"
	"fmt"

	"github.com/acme-platform/terraform-provider-catalog/internal/client"
	"github.com/hashicorp/terraform-plugin-framework/path"
	"github.com/hashicorp/terraform-plugin-framework/resource"
	"github.com/hashicorp/terraform-plugin-framework/resource/schema"
	"github.com/hashicorp/terraform-plugin-framework/resource/schema/planmodifier"
	"github.com/hashicorp/terraform-plugin-framework/resource/schema/stringdefault"
	"github.com/hashicorp/terraform-plugin-framework/resource/schema/stringplanmodifier"
	"github.com/hashicorp/terraform-plugin-framework/types"
	"github.com/hashicorp/terraform-plugin-log/tflog"
)

var (
	_ resource.Resource                = (*ServiceResource)(nil)
	_ resource.ResourceWithConfigure   = (*ServiceResource)(nil)
	_ resource.ResourceWithImportState = (*ServiceResource)(nil)
)

type ServiceResource struct {
	client *client.Client
}

type ServiceResourceModel struct {
	ID    types.String `tfsdk:"id"`
	Slug  types.String `tfsdk:"slug"`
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
		Description: "Registers and manages a microservice entry in the ACME Catalog.",
		Attributes: map[string]schema.Attribute{
			"id": schema.StringAttribute{
				Computed: true,
				PlanModifiers: []planmodifier.String{
					stringplanmodifier.UseStateForUnknown(),
				},
			},
			"slug": schema.StringAttribute{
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
				Default:  stringdefault.StaticString("tier-2"),
			},
		},
	}
}

func (r *ServiceResource) Configure(_ context.Context, req resource.ConfigureRequest, resp *resource.ConfigureResponse) {
	if req.ProviderData == nil {
		return
	}
	c, ok := req.ProviderData.(*client.Client)
	if !ok {
		resp.Diagnostics.AddError(
			"Unexpected Resource Configure Type",
			fmt.Sprintf("Expected *client.Client, got: %T", req.ProviderData),
		)
		return
	}
	r.client = c
}

func (r *ServiceResource) Create(ctx context.Context, req resource.CreateRequest, resp *resource.CreateResponse) {
	var plan ServiceResourceModel
	resp.Diagnostics.Append(req.Plan.Get(ctx, &plan)...)
	if resp.Diagnostics.HasError() {
		return
	}

	created, err := r.client.CreateService(ctx, client.ServicePayload{
		Slug:  plan.Slug.ValueString(),
		Owner: plan.Owner.ValueString(),
		Tier:  plan.Tier.ValueString(),
	})
	if err != nil {
		resp.Diagnostics.AddError("Create Service Failed", err.Error())
		return
	}

	plan.ID = types.StringValue(created.ID)
	plan.Tier = types.StringValue(created.Tier)
	tflog.Info(ctx, "created catalog_service", map[string]any{"id": created.ID, "slug": created.Slug})

	resp.Diagnostics.Append(resp.State.Set(ctx, &plan)...)
}

func (r *ServiceResource) Read(ctx context.Context, req resource.ReadRequest, resp *resource.ReadResponse) {
	var state ServiceResourceModel
	resp.Diagnostics.Append(req.State.Get(ctx, &state)...)
	if resp.Diagnostics.HasError() {
		return
	}

	svc, err := r.client.GetService(ctx, state.ID.ValueString())
	if errors.Is(err, client.ErrNotFound) {
		// Remove from state so OpenTofu plans recreation on the next run
		resp.State.RemoveResource(ctx)
		return
	}
	if err != nil {
		resp.Diagnostics.AddError("Read Service Failed", err.Error())
		return
	}

	state.Slug = types.StringValue(svc.Slug)
	state.Owner = types.StringValue(svc.Owner)
	state.Tier = types.StringValue(svc.Tier)
	resp.Diagnostics.Append(resp.State.Set(ctx, &state)...)
}

func (r *ServiceResource) Update(ctx context.Context, req resource.UpdateRequest, resp *resource.UpdateResponse) {
	var plan ServiceResourceModel
	resp.Diagnostics.Append(req.Plan.Get(ctx, &plan)...)
	if resp.Diagnostics.HasError() {
		return
	}

	updated, err := r.client.UpdateService(ctx, plan.ID.ValueString(), client.ServicePayload{
		Slug:  plan.Slug.ValueString(),
		Owner: plan.Owner.ValueString(),
		Tier:  plan.Tier.ValueString(),
	})
	if err != nil {
		resp.Diagnostics.AddError("Update Service Failed", err.Error())
		return
	}

	plan.Owner = types.StringValue(updated.Owner)
	plan.Tier = types.StringValue(updated.Tier)
	resp.Diagnostics.Append(resp.State.Set(ctx, &plan)...)
}

func (r *ServiceResource) Delete(ctx context.Context, req resource.DeleteRequest, resp *resource.DeleteResponse) {
	var state ServiceResourceModel
	resp.Diagnostics.Append(req.State.Get(ctx, &state)...)
	if resp.Diagnostics.HasError() {
		return
	}

	err := r.client.DeleteService(ctx, state.ID.ValueString())
	if errors.Is(err, client.ErrNotFound) {
		// Idempotent delete: already absent remotely
		return
	}
	if err != nil {
		resp.Diagnostics.AddError("Delete Service Failed", err.Error())
		return
	}
}

func (r *ServiceResource) ImportState(ctx context.Context, req resource.ImportStateRequest, resp *resource.ImportStateResponse) {
	resource.ImportStatePassthroughID(ctx, path.Root("id"), req, resp)
}
```

> [!IMPORTANT]
> Always handle `404 Not Found` explicitly in both `Read` and `Delete`. In `Read`, call `resp.State.RemoveResource(ctx)` and return without an error so OpenTofu detects out-of-band deletion and plans recreation. In `Delete`, treat `404` as success so destroying a partially deleted resource never wedges `tofu destroy`.

## Local Development with `dev_overrides`

Building and testing locally without publishing to a registry uses OpenTofu's CLI configuration (`~/.tofurc`):

```hcl
# ~/.tofurc
provider_installation {
  dev_overrides {
    "registry.opentofu.org/acme-platform/catalog" = "/home/engineer/bin"
  }
  direct {}
}
```

Compile the binary and run `tofu plan` directly (skip `tofu init`, because `dev_overrides` bypasses lockfile and registry resolution):

```bash
go build -o ~/bin/terraform-provider-catalog .
cd examples
tofu plan
```

## Acceptance Testing with `terraform-plugin-testing`

Unit tests verify your HTTP client, while acceptance tests spin up a real OpenTofu binary against a mock or staging API and run `plan`, `apply`, drift checks, `import`, and `destroy`:

```go
// internal/provider/service_resource_test.go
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
	// Point acceptance tests at an in-memory mock server or live sandbox
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		// Minimal in-memory CRUD handler omitted for brevity
		w.WriteHeader(http.StatusOK)
	}))
	defer srv.Close()

	t.Setenv("CATALOG_ENDPOINT", srv.URL)
	t.Setenv("CATALOG_TOKEN", "test-token")

	resource.Test(t, resource.TestCase{
		ProtoV6ProviderFactories: map[string]func() (tfprotov6.ProviderServer, error){
			"catalog": providerserver.NewProtocol6WithError(New("test")()),
		},
		Steps: []resource.TestStep{
			{
				Config: `
resource "catalog_service" "payments" {
  slug  = "payments-api"
  owner = "team-checkout"
}
`,
				Check: resource.ComposeAggregateTestCheckFunc(
					resource.TestCheckResourceAttr("catalog_service.payments", "slug", "payments-api"),
					resource.TestCheckResourceAttr("catalog_service.payments", "tier", "tier-2"),
				),
			},
			{
				ResourceName:      "catalog_service.payments",
				ImportState:       true,
				ImportStateVerify: true,
			},
		},
	})
}
```

Run acceptance tests with `TF_ACC=1 go test -v ./...`.

## Releasing and Signing for OpenTofu Registry

To distribute a custom provider to CI runners and teams:

1. Cross-compile binaries for `linux_amd64`, `linux_arm64`, `darwin_amd64`, and `darwin_arm64` using GoReleaser (`CGO_ENABLED=0`).
2. Generate `terraform-provider-catalog_<version>_SHA256SUMS` and sign it with a GPG key (`terraform-provider-catalog_<version>_SHA256SUMS.sig`).
3. Publish to the OpenTofu Registry (via GitHub Releases) or host internally as an OCI/filesystem mirror so `tofu init` verifies both checksums and signatures automatically.

## Common Provider Pitfalls

- **Non-idempotent `Create` or `Update`**: If the upstream API returns `409 Conflict` on retry after a network timeout, `Create` fails and leaves the resource untracked in state. Support idempotency keys or look up existing resources by natural key (`slug`) when appropriate.
- **Unbounded HTTP clients**: Never use `http.DefaultClient` (which has no timeout). Configure `Timeout: 30 * time.Second` and respect `ctx.Done()` so `Ctrl+C` in `tofu apply` cancels in-flight API calls cleanly.
- **Mutating computed fields on every `Read`**: Normalizing case or formatting timestamps differently between `Create` and `Read` causes infinite `~ update in-place` loops on every `tofu plan`. Always normalize consistently or use `UseStateForUnknown` and semantic equality plan modifiers.
