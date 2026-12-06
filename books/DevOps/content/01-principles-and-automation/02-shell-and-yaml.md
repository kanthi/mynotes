# Shell and YAML as operational interfaces

Shell scripts and YAML files often become the glue between deployment systems. Both deserve the same care as application code because a quoting error or ambiguous field can alter production state.

## Make shell failures visible

Use clear arguments, quote expansions, and avoid parsing human-formatted command output when a structured interface exists. `set -euo pipefail` can catch common failures, but it does not replace explicit error handling around optional commands or pipelines. Use traps for cleanup and write temporary files safely.

Test scripts with temporary directories and stubbed commands. Cover missing arguments, paths containing spaces, failed network requests, and reruns. ShellCheck can catch many portability and quoting problems, while tests verify behavior specific to the workflow.

## Keep YAML predictable

YAML is sensitive to indentation and implicit type coercion. Quote values that could be parsed as booleans, numbers, dates, or special strings. Validate files with the tool that consumes them, and keep schemas or examples beside complex configuration.

Do not use YAML anchors or clever templating to hide repeated structures unless the team understands the rendered result. Review generated manifests or playbooks before applying them. The final configuration—not the template—is what the target system will interpret.

Treat CI definitions, Ansible playbooks, and Compose files as code: review diffs, pin external versions, and make failures actionable.
