# Roles, collections, and reusable configuration

Roles group tasks, handlers, defaults, templates, and files around a reusable responsibility. Collections package roles and plugins under a namespace. These boundaries help when they reflect ownership; splitting every task into a role adds indirection without necessarily improving reuse.

## Give roles a clear contract

Document required variables, supported platforms, side effects, and tags. Put safe defaults in `defaults/`, and use `vars/` only for values that callers should not casually override. Keep templates focused and avoid embedding large scripts in YAML strings.

Order matters for some changes. For example, configure a service, validate its syntax, then notify a restart handler. A handler runs once after its notifying tasks, which avoids repeated restarts during a play.

## Pin and review dependencies

Use `requirements.yml` to declare collection and role versions. Fetch dependencies in CI from trusted sources and consider mirroring them for restricted environments. Do not allow a role update to silently change production behavior without a reviewed lock or version pin.

For large fleets, use a controller such as AWX or another centralized runner only when it solves a real need for credentials, job history, schedules, or access delegation. A controller adds a service to patch and back up; a CLI workflow may be enough for a small team.
