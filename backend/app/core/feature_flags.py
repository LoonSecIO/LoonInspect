from __future__ import annotations

# The master AI switch (INSPECT-0112). A registry key rather than anything richer:
# the flag turns the AI feature area on; whether any byte may leave the pod for
# inference is a separate consent on the data-sharing settings, checked by the gate
# in app.core.ai — which is also where the standing doctrine lives.
AI_FEATURES_FLAG = "ai_features"

# Promoted applications (#793). The flag turns the area on: off, nothing can be promoted and the
# exchange body is what it was before the area existed. Whether anything leaves at all is still
# the data-sharing tier's decision, read where the exchange is built (app.core.sharing).
APP_PROMOTION_FLAG = "app_promotion"

# Fleet's maintained-apps catalogue (#794). The one registry key that also decides an outbound
# call: while no organization on this instance has it on, nothing asks GitHub for the catalogue
# (`app.core.fleet_catalog`), and the tab under Devices > Applications is not listed.
FLEET_MAINTAINED_APPS_FLAG = "fleet_maintained_apps"

# The agent (#1169): a person asks a question, and a listed local model answers it through the
# read-only tools as that person. The flag is the area's switch for an organization, read by each
# of the agent's routes (`app.api.agent`): off, they answer 409 and no run starts. A run in progress
# reads it before each model call, and ends there when it is off.
AGENT_FLAG = "agent"

# Standing orders (#1169): a person keeps a question the agent has just answered, to be asked again
# for them every 24 hours with nobody signed in. The flag is the organization's switch for that.
# Off, a keep and a renewal answer 409 (`app.api.agent_orders`) and no order's run is granted:
# `app.core.run_grant` reads this same row, by the key's text (ORDER_SETTING). Off deletes nothing.
# A person still reads and deletes what they kept, and an administrator still lists and stops.
# This build does not offer it: WITHHELD_FLAGS, below.
AGENT_STANDING_ORDERS_FLAG = "agent_standing_orders"

FEATURE_FLAG_REGISTRY: dict[str, dict[str, str]] = {
    "jamf_patch": {
        "label": "Jamf Patch feed",
        "description": (
            "Show the Jamf Patch tab under Devices › Applications, even without a "
            "connection that has the Jamf Pro capability enabled."
        ),
    },
    # The override on the data gate (#529), in `jamf_patch`'s voice: the entry follows the
    # corpus, and this is what lists it anyway — a lab, a demo or a design partner ahead of
    # its first epoch. It does not open the route, which is open either way, and it does not
    # make anything answer: the page still reads the banner and its *why* block.
    "vulnerabilities": {
        "label": "Posture › Vulnerabilities",
        "description": ("Show Posture › Vulnerabilities even before a vulnerability corpus is answering for this organization."),
    },
    # `patch_policy` (#614) was here until 2026-11-24, when it was promoted and removed: Posture >
    # Patch policy is listed for every app:read holder (docs/feature-flags.md). A row an
    # organization stored for it is ignored, as every key outside this registry is.
    APP_PROMOTION_FLAG: {
        "label": "Promote applications",
        "description": (
            "Let an administrator promote an installed application under Settings › Data Sharing. "
            "While sharing is on, each exchange then sends that application's name, bundle ID and "
            "versions in plain text beside its hashes, without waiting for five organizations to "
            "report it. Off, nothing is promoted and the exchange is unchanged."
        ),
    },
    FLEET_MAINTAINED_APPS_FLAG: {
        "label": "Fleet catalog (maintained apps)",
        "description": (
            "Show Devices › Applications › Fleet catalog: the Mac apps Fleet maintains, with Fleet's latest "
            "version beside what this organization has installed. While this is on, the instance asks GitHub "
            "once a day for the catalog in Fleet's repository (fleetdm/fleet), reads the version history of "
            "the titles installed here from the same repository, slowly, and sends nothing about this "
            "organization. The catalog's files are under the licence in that repository's ee/ folder, which "
            "says production use needs a Fleet subscription."
        ),
    },
    AGENT_FLAG: {
        "label": "Ask",
        "description": (
            "Let a signed-in person ask a question that a local model answers through the read-only "
            "tools, as that person. It also needs AI features on, the AI-inference consent and a local "
            "OpenAI-compatible model. A run in progress when this is turned off ends at its next model call."
        ),
    },
    AI_FEATURES_FLAG: {
        "label": "AI features",
        "description": (
            "Master switch for every AI-assisted feature; nothing AI runs while it "
            "is off. Off-pod inference additionally requires the AI-inference "
            "consent under Settings › Data Sharing, and every permitted call is "
            "written to the share log."
        ),
    },
}

# Switches of work that is in the code and not offered yet. A key here is not a registry key, so the
# settings page does not list it and the route that sets a switch answers 404 for it. The function
# that reads it takes it for off while it is here, whatever row an earlier build stored. To offer
# one, move its entry into FEATURE_FLAG_REGISTRY.
WITHHELD_FLAGS: dict[str, dict[str, str]] = {
    # v1.8.0 ships without standing orders (#1169): they wait for their page and a longer trial run.
    AGENT_STANDING_ORDERS_FLAG: {
        "label": "Standing orders",
        "description": (
            "Let a signed-in person keep a question that Ask has just answered as a standing order, and renew "
            "one. It also needs Ask on, AI features on and the AI-inference consent. Turning this off deletes "
            "nothing: people still read and delete their own orders, and an administrator still lists and stops "
            "them. While it is on, each kept question is asked again every 24 hours as the person who kept it, "
            "within the organization's daily model budget for standing orders."
        ),
    },
}
