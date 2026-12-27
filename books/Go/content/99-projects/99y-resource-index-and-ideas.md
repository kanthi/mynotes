---
title: '025 Project 25: Resource Index + 150 More Ideas'
---

# 025 Resource Index and Project Idea Backlog

This chapter is a curated idea generator based on well-known Go learning resources and book/tutorial indexes.

## Resource Anchors & Canonical Go Roadmap Directory

### Official Go Documentation & Blog Classics

1. **Core Docs:** [Install Go](https://go.dev/doc/install) · [A Tour of Go](https://go.dev/tour/) · [Go Docs](https://go.dev/doc/) · [Standard Library](https://pkg.go.dev/std) · [Go Playground](https://go.dev/play) · [Go Language Spec](https://go.dev/ref/spec) · [Go Blog](https://go.dev/blog/)
2. **Basics & Types:** [Tutorial: Getting Started](https://go.dev/doc/tutorial/getting-started) · [Effective Go](https://go.dev/doc/effective_go) (classic idioms; cross-check modern Go 1.24–1.27 features) · [Slices: Usage and Internals](https://go.dev/blog/slices-intro) · [Error Handling and Go](https://go.dev/blog/error-handling-and-go) · [Working with Errors (Go 1.13+)](https://go.dev/blog/go1.13-errors) · [Tutorial: Generics](https://go.dev/doc/tutorial/generics)
3. **Modules, Testing & Code Review:** [Create a Module](https://go.dev/doc/tutorial/create-module) · [How to Write Go Code](https://go.dev/doc/code) · [Organizing a Go Module](https://go.dev/doc/modules/layout) · [Tutorial: Fuzzing](https://go.dev/doc/tutorial/fuzz) · [Go Code Review Comments](https://go.dev/wiki/CodeReviewComments)
4. **Concurrency:** [Tour: Concurrency](https://go.dev/tour/concurrency/1) · [Go Wiki: Learn Concurrency](https://go.dev/wiki/LearnConcurrency) (ordered reading list) · [Pipelines and Cancellation](https://go.dev/blog/pipelines) · [The Context Package](https://go.dev/blog/context)
5. **Web, Databases & Production:** [Writing Web Applications](https://go.dev/doc/articles/wiki/) · [Routing Enhancements (`net/http`)](https://go.dev/blog/routing-enhancements) · [Accessing a Database](https://go.dev/doc/tutorial/database-access) · [REST API with Gin](https://go.dev/doc/tutorial/web-service-gin) · [Structured Logging with `slog`](https://go.dev/blog/slog) · [Tutorial: `govulncheck`](https://go.dev/doc/tutorial/govulncheck)
6. **Performance & Runtime:** [Go Diagnostics](https://go.dev/doc/diagnostics) · [A Guide to the Go Garbage Collector](https://go.dev/doc/gc-guide) · [The Go Memory Model](https://go.dev/ref/mem)

### Interactive Practice, Books & Ecosystem Tooling

- **Hands-on Practice:** [Go by Example](https://gobyexample.com/) · [Learn Go with Tests](https://quii.gitbook.io/learn-go-with-tests/) · [Exercism Go Track](https://exercism.org/tracks/go) ([docs/testing](https://exercism.org/docs/tracks/go)) · [Gophercises](https://gophercises.com/) · [Vidya Bodha Builds](https://vidya-bodha.com/build) (load balancer, AI agent loop, cache server, job queue, KV store, MCP server, RAG pipeline, rate limiter) · [Build Your Own X](https://github.com/codecrafters-io/build-your-own-x) · [CodeCrafters](https://codecrafters.io/)
- **Books & Deep Courses:** [100 Go Mistakes and How to Avoid Them](https://100go.co/) · [Let's Go](https://lets-go.alexedwards.net/) (web development) · [Writing an Interpreter in Go](https://interpreterbook.com/) · [Fly.io Distributed Systems Challenges (Gossip Glomers)](https://fly.io/dist-sys/) · [MIT 6.5840 Distributed Systems (Raft in Go)](https://pdos.csail.mit.edu/6.824/)
- **Community Directories & Roadmaps:** [Awesome Go](https://github.com/avelino/awesome-go) · [roadmap.sh/golang](https://roadmap.sh/golang) · [Anshit Gupta's Learn Go by Building Roadmap](https://github.com/Anshit-Gupta/Golang-Complete-Learning-Roadmap) · [Go by Example (book index)](https://www.simonandschuster.com/books/Go-by-Example/Inanc-Gumus/9781617299896)
- **Production Libraries & CLI Tools:** [`chi`](https://github.com/go-chi/chi) (lightweight `net/http`-compatible router) · [`sqlc`](https://sqlc.dev/) (type-safe Go from SQL) · [`golangci-lint`](https://golangci-lint.run/) (linter aggregator) · [`hey`](https://github.com/rakyll/hey) (HTTP load generator)

### Open-Source Reference Implementations (Compare After Building)

Read the project brief in this book, write your own implementation first, and then inspect one or two open-source references to compare trade-offs:

| Roadmap Milestone | Book Chapter | Reference Repositories |
|---|---|---|
| 1. To-do CLI | [100t To-do CLI](100t-todo-cli.md) | [go-cli-todo](https://github.com/hossamelkady/go-cli-todo) · [go-todo-cli](https://github.com/Ahmd-Sal/go-todo-cli) |
| 2. Expense Tracker | [100u Expense Tracker CLI](100u-expense-tracker-cli.md) | [expense-tracker (JSON/CSV)](https://github.com/GeorgiosLymperis/expense-tracker) · [expense-tracker (CSV)](https://github.com/SukhsimarSingh/expense-tracker) |
| 3. Concurrent Site Checker | [100v Concurrent Site Checker](100v-concurrent-site-checker.md) | [SiteCheck](https://github.com/Anshit-Gupta/SiteCheck) |
| 4. TCP Chat Server | [100w TCP Chat Server](100w-tcp-chat-server.md) | [golang-chat](https://github.com/kljensen/golang-chat) · [Goftagu](https://github.com/Anshit-Gupta/Goftagu) |
| 5. URL Shortener | [99b URL Shortener API](99b-url-shortener-api.md) | [URLite.go](https://github.com/Anshit-Gupta/URLite.go) · [url-shortener-service](https://github.com/ThisCode09/url-shortener-service) |
| 6. Persistent KV Store | [99t KV HTTP Store](99t-kv-http-store.md) | [Kairo](https://github.com/Anshit-Gupta/Kairo) · [skv](https://github.com/rapidloop/skv) |
| 7. Reverse Proxy / LB | [Reverse Proxy & Load Balancing](../13-network-systems/133-reverse-proxy-load-balancing.md) | [GoProxy](https://github.com/Anshit-Gupta/GoProxy) · [load-balancer-go](https://github.com/singh-sidharth/load-balancer-go) |
| 8. Persistent Task Queue | [99f Mini Job Runner & Task Queue](99f-mini-job-runner.md) | [Tasko](https://github.com/Anshit-Gupta/Tasko) · [go-task-queue](https://github.com/Bevilh2o/go-task-queue) |

## 150 Additional Project Ideas

### Linux CLI (1-30)

1. `chmod` helper wrapper with safety checks.
2. `chown` dry-run simulator.
3. `tree` command with depth filtering.
4. file deduplicator by checksum.
5. symlink verifier.
6. broken symlink cleaner.
7. directory watcher + action runner.
8. command history analyzer.
9. shell session recorder parser.
10. cron expression validator.
11. mini `top` clone.
12. mini `iotop` style estimator.
13. mini `netstat` parser.
14. mini `ss` parser.
15. process killer by regex.
16. zombie process detector.
17. service health checker.
18. journalctl filter wrapper.
19. colorized log viewer.
20. rotating file logger CLI.
21. backup snapshot tool.
22. rsync-like copy planner.
23. permission drift checker.
24. stale temp-file cleaner.
25. bulk rename utility.
26. grep over compressed files.
27. large-file splitter/merger.
28. file entropy scanner.
29. duplicate line remover.
30. path sanitizer utility.

### Networking/Web (31-60)

31. DNS lookup CLI with JSON output.
32. TLS certificate inspector.
33. HTTP header security scanner.
34. simple API gateway with auth key.
35. reverse proxy with rate limit.
36. websocket event broadcaster.
37. webhook receiver with signature check.
38. link checker crawler.
39. HTTP cache proxy.
40. REST pagination helper.
41. OpenAPI schema diff checker.
42. JSON API contract tester.
43. API replay tool from HAR.
44. request signer (HMAC).
45. JWT issue/verify CLI.
46. OAuth device-flow sample app.
47. multipart upload service.
48. resumable upload protocol demo.
49. static site server with live reload.
50. image resize API.
51. URL metadata extractor.
52. API latency SLO dashboard backend.
53. HTTP retry middleware benchmark.
54. gRPC health check service.
55. gRPC proxy to REST bridge.
56. protobuf evolution checker.
57. distributed trace demo app.
58. log correlation ID middleware.
59. CORS policy validator.
60. synthetic uptime checker.

### Data/Storage (61-90)

61. sqlite migration runner.
62. seed data loader CLI.
63. query timing profiler.
64. slow-query report generator.
65. CSV-to-SQL importer.
66. SQL-to-CSV exporter.
67. data masking utility.
68. pii scanner for CSV/JSON.
69. key rotation simulation tool.
70. append-only ledger store.
71. LSM-tree toy storage engine.
72. B-tree toy index.
73. bloom filter demo service.
74. write-ahead log simulator.
75. compaction strategy benchmark.
76. cache stampede protector demo.
77. id generator service (ksuid/ulid).
78. event sourcing sample.
79. CQRS read model projector.
80. dead letter queue consumer.
81. stream deduplication worker.
82. retention policy enforcer.
83. object storage sync tool.
84. folder-to-s3 mirror (mock).
85. schema migration drift detector.
86. JSON schema validator CLI.
87. XML-to-JSON converter.
88. parquet writer demo.
89. backup restore verifier.
90. data lineage tracer toy.

### Concurrency/Systems (91-120)

91. pipeline backpressure simulator.
92. bounded queue benchmark.
93. lock contention visualizer.
94. goroutine leak detector wrapper.
95. worker auto-scaler simulation.
96. scheduler fairness simulator.
97. token bucket distributed simulation.
98. local message broker toy.
99. pub/sub with retries.
100. exactly-once semantics demo.
101. raft consensus toy model.
102. leader election simulator.
103. heartbeat failure detector.
104. distributed lock prototype.
105. partial failure injection tool.
106. chaos monkey for local services.
107. process supervisor.
108. service dependency graph parser.
109. config hot-reload framework.
110. plugin loader architecture demo.
111. dynamic rule engine toy.
112. policy-as-code evaluator.
113. command bus/event bus demo.
114. saga workflow simulator.
115. batch scheduler prototype.
116. resource quota enforcer.
117. cgroup stats reader (Linux).
118. seccomp profile inspector.
119. ptrace-based syscall tracer (toy).
120. mini container runtime PoC.

### TUI/Infra/Platform (121-150)

121. TUI docker image browser.
122. TUI git commit explorer.
123. TUI log tail with filters.
124. TUI database query runner.
125. TUI feature-flag manager.
126. TUI release dashboard.
127. TUI CI pipeline monitor.
128. TUI Kubernetes pod viewer.
129. TUI helm values diff tool.
130. TUI terraform plan viewer.
131. Proxmox node capacity dashboard.
132. Proxmox VM template manager.
133. Proxmox snapshot orchestrator.
134. VM startup order manager.
135. host inventory manager.
136. SSH key rotation orchestrator.
137. parallel command runner with canary.
138. rollout status dashboard.
139. blue/green deployment simulator.
140. incident timeline builder.
141. SRE runbook executor CLI.
142. service dependency outage simulator.
143. alert noise reduction analyzer.
144. SLO burn-rate calculator.
145. policy compliance reporter.
146. artifact promotion workflow.
147. SBOM generator wrapper.
148. CVE triage dashboard.
149. secure secrets sync tool.
150. platform control plane toy app.

## Suggested Build Order

1. Pick 10 CLI tasks.
2. Pick 5 network/API tasks.
3. Pick 5 concurrency/system tasks.
4. Pick 3 TUI/infra tasks.
5. Finish with one capstone controller + dashboard.

## Step-by-Step Explanation

1. Pick a small set of exercises by track.
2. Timebox each attempt to ten minutes.
3. Record one takeaway and one weakness after each exercise.
4. Revisit chapter references when blocked.
5. Re-solve selected problems from memory weekly.

## Learning Goals

- Build consistency, not one-time intensity.
- Improve retrieval and transfer of Go patterns.
- Progress from syntax fluency to engineering fluency.
