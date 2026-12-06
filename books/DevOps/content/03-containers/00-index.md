---
title: Containers
---

# Containers

Containers package a process and its filesystem, but they still depend on the host kernel, runtime, network, and storage. This part follows images from build through runtime security and service composition.

| Chapter | Scope |
| :--- | :--- |
| [Image layers and build design](01-image-layers-and-builds.md) | OCI manifests, caching, and smaller runtime images |
| [Networking, Compose, and daemon security](02-networking-compose-and-security.md) | Service communication, secrets, and runtime boundaries |
