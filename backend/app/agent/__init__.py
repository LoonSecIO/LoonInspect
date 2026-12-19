"""The agent: answers a person's question from the product's read-only tools (docs/ai-threat-model.md §9).

It sits outside `app/ai`, as `app/summaries` does: `tests/test_ai_structure.py` keeps the database
and the wire out of that package, and the agent's run table and tool calls need both. `answer.py`,
the answer check, needs neither.
"""
