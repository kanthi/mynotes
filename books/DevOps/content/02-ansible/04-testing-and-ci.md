# Testing and CI for Ansible

Configuration automation needs checks because a syntactically valid play can still make the wrong change. A useful pipeline validates structure, applies policy, and exercises important roles against a disposable host.

## Layer the checks

Run YAML parsing, `ansible-lint`, and syntax checks on every change. Check that variable names and role dependencies are valid. Use `--check --diff` against a test inventory when supported, then run an integration play in a container or disposable VM for modules that need a real target.

Test roles with both clean and already-configured hosts. A second run should normally report no changes. If the role downloads packages or edits services, include failure and rerun cases.

## Protect the runner

CI jobs execute repository-controlled code and can access deployment credentials. Separate pull-request checks from trusted deployment jobs, use short-lived credentials, and do not expose production secrets to untrusted forks. Pin the Ansible version and collections so a dependency change is reviewed independently.

Publish the resulting logs with secrets redacted. A green check should identify which inventory and role path it exercised. Keep production rollout as a separate approval step when changes can interrupt service or alter access controls.
