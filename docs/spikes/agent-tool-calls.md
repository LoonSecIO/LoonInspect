---
question: Can the models a customer runs answer a person's fleet question by calling LoonInspect's read-only MCP tools over several steps, reliably enough to build an agent on, and should that loop be Pydantic AI's or one written here?
owner: claude
opened: 2026-12-14
review-date: 2026-12-18
---

# Agent tool calls over the MCP read tools

A spike for [#1138](https://github.com/LoonSecIO/LoonInspect/issues/1138), on the 1.7.0
milestone. The branch is `spike/agent-tool-calls`; its code is a harness and is never
merged ([BRANCHING.md](../BRANCHING.md) §3.1). Only this finding merges, through a `docs/`
branch.

It works inside the rulings of 2026-12-14 for an agent (#1136, recorded in
[ai-threat-model.md](../ai-threat-model.md) §9): only the tools marked read-only in
`backend/app/mcp/tools.py`, through the same in-process dispatch; tool results enter the next
prompt as a sanitised data block; synthetic data only, so no fleet data reaches any model.

Stub. The finding replaces this paragraph.
