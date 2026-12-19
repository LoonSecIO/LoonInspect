"""The read tools, called in process with the seeded grant, the way the agent will call them.

`AGENT_TOOLS` is the list the 2026-12-16 ruling gives (`docs/ai-threat-model.md` §9, P8): the 22
tools the spike measured the caps on, which are every read-only tool on `main` that day except the
nine #1137 added. A call goes through the tool's own input model and `app.mcp.dispatch.Dispatcher`,
so the API's authentication, permissions and row-level security answer it for the grant's tenant.
No model is asked anything here.
"""

from __future__ import annotations

from typing import Any

from app.mcp.dispatch import Dispatcher
from app.mcp.tools import TOOLS

AGENT_TOOLS = frozenset(
    """
    get_instance_status list_connections list_devices list_vulnerable_devices get_device get_device_history
    get_device_history_point list_applications get_application list_application_devices search_catalog
    get_vulnerability_status get_vulnerability list_changes list_alerts list_runs get_run get_run_log
    get_delivery_status get_posture_registry get_posture get_evidence_report
    """.split()  # noqa: SIM905 — a list of 22 names reads better as words than as one quoted name a line
)
NOT_OFFERED = frozenset(
    """
    list_attributes get_attribute_breakdown get_attribute_history list_groups get_group list_patch_plans get_patch_plan
    list_patch_delay_apps get_patch_delay_comparison
    """.split()  # noqa: SIM905
)
_SCOPE = {
    "type": "http",
    "asgi": {"version": "3.0", "spec_version": "2.3"},
    "http_version": "1.1",
    "scheme": "https",
    "server": ("localhost", 443),
    "client": ("127.0.0.1", 50000),
    "method": "POST",
    "path": "/agent",
    "raw_path": b"/agent",
    "root_path": "",
    "query_string": b"",
    "headers": [(b"user-agent", b"looninspect-question-set")],
}


class Reader:
    def __init__(self, app, grant: str) -> None:
        self.dispatcher = Dispatcher(app)
        self.grant = grant
        self.calls: list[str] = []  # every tool a derivation used, in order

    async def call(self, name: str, **arguments: Any) -> Any:
        assert name in AGENT_TOOLS, f"{name} is not on the agent's list of tools"
        spec = TOOLS[name]
        spec.input_model.model_validate(arguments)
        self.calls.append(name)

        async def request(method, path, *, params=None, json=None):
            return await self.dispatcher.request(_SCOPE, self.grant, method, path, params=params, json=json)

        return await spec.execute(arguments, request)

    async def every(self, name: str, **arguments: Any) -> list[dict]:
        """Every item of a paged list, page by page at the default size, until its `total`."""
        items: list[dict] = []
        page = 1
        while True:
            data = await self.call(name, page=page, **arguments)
            items += data["items"]
            if not data["items"] or len(items) >= data["total"]:
                return items
            page += 1

    async def close(self) -> None:
        await self.dispatcher.close()
