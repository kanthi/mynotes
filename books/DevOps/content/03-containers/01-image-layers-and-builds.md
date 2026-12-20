# Image layers and build design

## Read image behavior from the build recipe

An image is a filesystem and metadata bundle that the runtime uses to create a container. Keep build stages small, order stable dependencies before frequently changed application code, and remove build-only tools from the final stage where practical. Run as a non-root user, choose an explicit entrypoint, and scan the exact immutable digest that will be promoted. A successful local run is only the first check; verify configuration and resource assumptions in the deployment environment too.

The [visual Docker primer](https://yadavdivy296.medium.com/docker-explained-visually-2026-beginners-practical-guide-e303e78a5ea2) is a beginner-friendly reference for image and container behavior.

An OCI image is a manifest that references configuration and an ordered set of filesystem layers. A container runtime combines those layers into a root filesystem and starts the configured process. Understanding this model explains image caching, storage use, and why secrets copied into a layer can remain recoverable.

## Build for a small runtime

![Multi-stage container image build and layer caching](../../images/diagram-devops-multistage-image.svg)

Use multi-stage builds so compilers and development packages do not ship with the service. Copy only required artifacts into the final stage, run as a non-root user, and include a minimal set of certificates and runtime libraries. A smaller base is useful only if it remains maintained and diagnosable.

Order build steps so stable dependencies can be cached. Use `.dockerignore` to keep large or sensitive files out of the build context. Do not place credentials in `ARG` or `ENV`; build arguments and deleted files may still be represented in image history or layers.

## Promote immutable artifacts

Tag images with a version or content digest. Build once, scan and test that artifact, then promote the same digest through environments. Pin base images and rebuild regularly to receive security updates.

Tools such as Buildah and Skopeo can build, inspect, and copy OCI images without relying on a long-running Docker daemon. Registry caches can speed up repeated pulls, but require their own storage, access control, and invalidation plan.
