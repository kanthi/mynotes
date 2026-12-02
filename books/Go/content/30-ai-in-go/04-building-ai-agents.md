---
title: '04. Building AI Agents'
---

# Building AI Agents

Whereas a single LLM call or fixed workflow follows a hard-coded path, an **AI Agent** uses an LLM inside a reasoning-and-action loop to decide *which* tools to invoke, inspect their outputs, and iterate until it can answer the user's goal.

## Module Syllabus (9 Lessons)

1. Project Overview
2. AI Agents Overview
3. Let's build an AI agent
4. Integrating an AI agent into our app
5. Implementing the frontend
6. Refining our agent prompt + intro to tools
7. Building tools
8. Polish
9. Deploying to production

## The Agent Execution Loop

![Bounded AI Agent Tool-Calling Loop](../../images/diagram-go-ai-agent-tool-loop.svg)

A production Go agent loop enforces four core guardrails:

1. **Step budget (`maxSteps`):** Caps total model round-trips so a confused model cannot loop indefinitely.
2. **Per-tool context timeout:** Wraps every tool call with `context.WithTimeout` so a slow upstream API cannot stall the agent.
3. **Structured error feedback:** Returns tool errors back to the model as JSON (`{"error": "..."}`) rather than crashing the loop, letting the model recover or pick another tool.
4. **End-to-end observability:** Emits structured `slog` events with step count, tool name, latency, and finish reason.

![Bounded AI Agent Loop with RAG and MCP Tools](../../images/diagram-go-rag-agent-mcp.svg)

## Complete Runnable Example: Bounded Tool-Calling Agent

Run this self-contained program locally with zero API keys to trace a two-step tool-calling loop with per-tool timeouts, structured `slog` observability, and a hard `maxSteps` guard:

```go
package main

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"log/slog"
	"os"
	"strings"
	"time"
)

type Message struct {
	Role       string     `json:"role"`
	Content    string     `json:"content,omitempty"`
	ToolCallID string     `json:"tool_call_id,omitempty"`
	ToolCalls  []ToolCall `json:"tool_calls,omitempty"`
}

type ToolCall struct {
	ID        string          `json:"id"`
	Name      string          `json:"name"`
	Arguments json.RawMessage `json:"arguments"`
}

type LLM interface {
	Complete(ctx context.Context, msgs []Message, tools []string) (Message, error)
}

type ToolFunc func(ctx context.Context, args json.RawMessage) (string, error)

type ToolRegistry struct {
	handlers map[string]ToolFunc
	timeout  time.Duration
}

func NewToolRegistry(timeout time.Duration) *ToolRegistry {
	return &ToolRegistry{handlers: make(map[string]ToolFunc), timeout: timeout}
}

func (r *ToolRegistry) Register(name string, fn ToolFunc) { r.handlers[name] = fn }

func (r *ToolRegistry) Names() []string {
	out := make([]string, 0, len(r.handlers))
	for name := range r.handlers {
		out = append(out, name)
	}
	return out
}

func (r *ToolRegistry) Execute(ctx context.Context, name string, args json.RawMessage) (string, error) {
	fn, ok := r.handlers[name]
	if !ok {
		return "", fmt.Errorf("unknown tool %q", name)
	}
	toolCtx, cancel := context.WithTimeout(ctx, r.timeout)
	defer cancel()
	return fn(toolCtx, args)
}

type Agent struct {
	llm          LLM
	tools        *ToolRegistry
	systemPrompt string
	maxSteps     int
	logger       *slog.Logger
}

func (a *Agent) Run(ctx context.Context, userInput string) (string, error) {
	msgs := []Message{
		{Role: "system", Content: a.systemPrompt},
		{Role: "user", Content: userInput},
	}

	for step := 1; step <= a.maxSteps; step++ {
		if err := ctx.Err(); err != nil {
			return "", fmt.Errorf("cancelled before step %d: %w", step, err)
		}
		reply, err := a.llm.Complete(ctx, msgs, a.tools.Names())
		if err != nil {
			return "", fmt.Errorf("agent step %d llm error: %w", step, err)
		}
		msgs = append(msgs, reply)

		if len(reply.ToolCalls) == 0 {
			a.logger.Info("agent finished", "steps", step)
			return reply.Content, nil
		}

		for _, tc := range reply.ToolCalls {
			start := time.Now()
			out, err := a.tools.Execute(ctx, tc.Name, tc.Arguments)
			if err != nil {
				// Return the error to the model so it can recover or pick another tool.
				a.logger.Warn("tool error", "step", step, "tool", tc.Name, "err", err)
				out = fmt.Sprintf(`{"error": %q}`, err.Error())
			} else {
				a.logger.Info("tool ok", "step", step, "tool", tc.Name, "dur", time.Since(start))
			}
			msgs = append(msgs, Message{Role: "tool", ToolCallID: tc.ID, Content: out})
		}
	}

	return "", errors.New("agent exceeded maximum step budget")
}

type mockLLM struct{ turn int }

func (m *mockLLM) Complete(_ context.Context, msgs []Message, _ []string) (Message, error) {
	m.turn++
	if m.turn == 1 {
		return Message{
			Role: "assistant",
			ToolCalls: []ToolCall{
				{ID: "call-1", Name: "search_notes", Arguments: json.RawMessage(`{"topic":"context"}`)},
			},
		}, nil
	}
	return Message{Role: "assistant", Content: "From notes: " + msgs[len(msgs)-1].Content}, nil
}

func main() {
	logger := slog.New(slog.NewTextHandler(os.Stderr, nil))
	reg := NewToolRegistry(2 * time.Second)
	reg.Register("search_notes", func(_ context.Context, raw json.RawMessage) (string, error) {
		var in struct{ Topic string `json:"topic"` }
		if err := json.Unmarshal(raw, &in); err != nil || strings.TrimSpace(in.Topic) == "" {
			return "", errors.New("valid non-empty topic required")
		}
		return fmt.Sprintf(`{"matches":["Pass context.Context first for %s cancellation."]}`, in.Topic), nil
	})

	ag := &Agent{
		llm:          &mockLLM{},
		tools:        reg,
		systemPrompt: "You are a concise Go study assistant.",
		maxSteps:     5,
		logger:       logger,
	}

	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()
	answer, err := ag.Run(ctx, "What do my notes say about context?")
	if err != nil {
		logger.Error("run failed", "err", err)
		os.Exit(1)
	}
	fmt.Println(answer)
}
```

## Refining Agent Prompts & Building Good Tools

- **Write tool descriptions for the model, not just humans:** State *when* to call the tool, what inputs it expects, and what it returns. Ambiguous descriptions cause wrong tool selection.
- **Make tools small and composable:** Prefer focused tools (`search_notes`, `get_flashcard_deck`, `create_quiz`) over one giant multi-purpose tool with 15 optional parameters.
- **Guard side-effecting tools:** Read-only tools can run automatically; destructive or external-action tools (deleting data, sending emails) should require explicit user confirmation in the frontend.
- **Instrument every step:** Log step count, tool latency, token usage, and error rates so you can diagnose loops and cost spikes in production.

## Related Chapters

- Previous: [03. Using Vector Databases](03-vector-databases.md)
- Next: [05. Model Context Protocol](05-model-context-protocol.md)
- Also see: [ADK Go Agents](../28-specialized/95-adk-go-agents.md)
