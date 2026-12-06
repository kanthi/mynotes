---
title: Bitbucket Architecture
---

# Bitbucket Architecture

While Bitbucket Cloud operates as an opaque multi-tenant SaaS managed by Atlassian, **Bitbucket Data Center** is an explicitly architected, self-hosted distributed Java cluster. Understanding its internal topology—specifically how it separates JVM application state, relational metadata, search indexing, and Git object storage—is essential for sizing, high availability, and diagnosing production outages.

## Bitbucket Data Center Topology

A production Bitbucket Data Center cluster consists of four distinct tiers:

```text
                    +-----------------------------+
                    |   Load Balancer / Proxy     |
                    |  (HTTPS + SSH TCP :7999)    |
                    +--------------+--------------+
                                   |
          +------------------------+------------------------+
          |                                                 |
+---------v-----------+                           +---------v-----------+
|  Bitbucket Node 1   |  <-- Hazelcast Cluster    |  Bitbucket Node 2   |
|  (JVM / Tomcat /    |      State & Locking -->  |  (JVM / Tomcat /    |
|   Spring / Git CLI) |                           |   Spring / Git CLI) |
+---+------+------+---+                           +---+------+------+---+
    |      |      |                                   |      |      |
    |      |      +---------------+   +---------------+      |      |
    |      |                      |   |                      |      |
    |      |             +--------v---v--------+             |      |
    |      |             |  Shared Storage or  |             |      |
    |      |             |   Bitbucket Mesh    |             |      |
    |      |             |  (Git Repositories) |             |      |
    |      |             +---------------------+             |      |
    |      |                                                 |      |
+---v------v-------------------------------------------------v------v---+
|   External RDBMS (PostgreSQL)        External Search (OpenSearch)     |
+-----------------------------------------------------------------------+
```

1. **Application Nodes (JVM / Tomcat / Spring)**: Stateless HTTP/SSH workers that terminate web requests, run OSGi plugins, execute `git` processes (or delegate to Mesh), and coordinate via an embedded **Hazelcast** cluster for distributed caching, session replication, and cluster-wide locks.
2. **External RDBMS**: PostgreSQL (recommended), Oracle, or SQL Server storing pull requests, comments, permissions, audit events, and repository metadata.
3. **Search Engine**: Externalized **OpenSearch** or **Elasticsearch** cluster indexing code and commit metadata so search queries do not scan packfiles on application nodes.
4. **Git Storage Layer**: Either a shared POSIX filesystem (`BITBUCKET_HOME/shared` on NFSv4/EFS) or **Bitbucket Mesh** (dedicated storage nodes).

## Shared NFS Storage vs. Bitbucket Mesh

Historically, clustered Bitbucket Data Center required mounting `BITBUCKET_HOME/shared/data/repositories` over NFS so every application node saw the same bare Git repositories. At scale, NFS becomes the primary bottleneck:

- **Metadata and IOPS saturation**: Large monorepos with thousands of refs and concurrent CI clones saturate NFS `getattr`/`lookup` operations and suffer from network round-trip latency on every packfile read.
- **Locking and `git gc` contention**: Concurrent pushes and background repacking (`git gc`) across nodes contend on NFS file locks, causing stale file handles or stalled pushes.

**Bitbucket Mesh** replaces NFS for Git repository storage. Mesh runs as a dedicated tier of storage nodes with fast local NVMe/SSD disks, replicating repository writes across Mesh nodes using Raft-based consensus. Application nodes communicate with Mesh over gRPC rather than mounting a shared filesystem for Git objects (though a smaller shared filesystem is still used for non-Git shared home artifacts like plugins and attachments).

> [!NOTE]
> Bitbucket Cloud uses a similar separation internally: stateless web/API services, distributed Git storage backed by cloud block/object tiers, and containerized **Bitbucket Pipelines** workers (either Atlassian-hosted or self-hosted runners polling over outbound HTTPS).

## Critical Failure Modes

1. **Hazelcast Split-Brain**: If network latency or long JVM garbage-collection (GC) pauses interrupt heartbeats between application nodes, Hazelcast partitions the cluster. Nodes may serve stale permission caches or reject Git pushes until the partition heals or the split-brain nodes are restarted.
2. **JVM Heap / GC Pause Drops**: Because Bitbucket Data Center terminates SSH Git sessions inside the JVM (via Apache MINA SSHD) rather than delegating to system `sshd`, a multi-second Stop-the-World GC pause can drop active `git push` or `git clone` streams mid-transfer.
3. **NFS Latency Cascading into Thread Exhaustion**: On NFS-backed clusters, slow disk reads hold Tomcat HTTP and Git hosting threads open. Once the `throttle.resource.scm-hosting` semaphore fills, new `git` requests queue and time out with `503 Service Unavailable`.
4. **Mesh Quorum Loss**: In a 3-node Bitbucket Mesh cluster, losing two nodes removes write quorum for replicated repositories, blocking pushes until quorum is restored even if all JVM application nodes are healthy.

## Operational Diagnostics and Tuning

Use the Data Center REST endpoints and `bitbucket.properties` to monitor cluster health, Mesh replication, and Git hosting concurrency:

```bash
# Check Bitbucket Data Center node status and Hazelcast cluster membership
curl -sS -H "Authorization: Bearer ${BB_DC_ADMIN_TOKEN}" \
  "https://bitbucket.internal/rest/api/1.0/admin/cluster" \
  | jq '{localNode: .localNode.name, nodes: [.nodes[] | {name, address: .address.hostAddress}]}'

# Check Bitbucket Mesh node connectivity and health
curl -sS -H "Authorization: Bearer ${BB_DC_ADMIN_TOKEN}" \
  "https://bitbucket.internal/rest/mesh/1.0/nodes" \
  | jq '.[] | {id, name, rpcUrl, state}'
```

Key `bitbucket.properties` settings to bound Git hosting concurrency and prevent thread-pool exhaustion during CI storms:

```properties
# Limit concurrent git upload-pack / receive-pack operations per node
throttle.resource.scm-hosting=40
throttle.resource.scm-hosting.timeout=120

# Cap per-command Git execution time (seconds)
plugin.bitbucket-git.command.timeout.execution=1800
```

> [!TIP]
> Enable JMX or Prometheus metrics (`jmx_exporter`) on every Bitbucket Data Center JVM node and alert on `scm-hosting` throttle queue wait times before developers experience `503` clone failures.
