---
question: Can an NFR Jamf Platform integration read a Blueprint's group scope and component types, and also read inventory for the same Mac?
owner: kylepazandak
opened: 2026-12-01
review-date: 2026-12-08
---

# Jamf Platform API and Blueprints

Interim finding for [#997](https://github.com/LoonSecIO/LoonInspect/issues/997). NFR results are pending. The companion [#996 capture](https://github.com/LoonSecIO/LoonInspect/issues/996) reads device history and DDM status from Jamf Pro.

## What the current reference establishes

Create an integration in **Jamf Account › Integrations** at **Platform environment** scope for the environment containing NFR. Jamf documents a regional gateway at `https://{region}.api.jamfcloud.com`. Use that same host for the OAuth client-credentials exchange and reads. Blueprint calls take the `X-Environment-Id` header. The old `apigw.jamf.com` host belongs to the beta. Jamf documents a 900-second access token and six-month integration validity. Record the issued TTL and the integration expiry shown in Account separately. [Getting started](https://developer.jamf.com/platform-api/reference/getting-started-with-platform-api) · [GA migration](https://github.com/jamf/terraform-provider-jamfplatform/blob/main/docs/guides/platform-api-ga.md)

| Read | Permission | What to verify in NFR |
| --- | --- | --- |
| `GET /blueprints/v1/blueprints` | `blueprints:read` | A page of summaries is readable. An empty page is a valid observation. |
| `GET /blueprints/v1/blueprints/{id}` | `blueprints:read` | The returned ID matches the selected Blueprint, its scope contains the expected group ID, and its steps contain the expected component. Record any activation predicate's presence. |
| `GET /pro/v4/computers-inventory` with `section=GENERAL` and an exact numeric ID filter | `devices:read` | The same Platform token and environment header can read the inventory list used by LoonInspect, filtered to the designated NFR Mac. Compare its UDID privately against the direct Pro record. |

The detail schema names `scope.deviceGroups` and `steps[].components[].identifier`. These are configuration evidence. Delivery and application on a Mac need device-side status. A successful inventory comparison establishes overlap for that operation only. Other LoonInspect reads, including Classic policy history, require their own evidence before any credential replacement decision. [List](https://developer.jamf.com/platform-api/reference/listblueprints) · [Detail](https://developer.jamf.com/platform-api/reference/getblueprint) · [Computer inventory](https://developer.jamf.com/platform-api/reference/get_v4-computers-inventory-1)

## NFR handoff

1. In Jamf Account, select the NFR environment and grant **Blueprints Read**. Add **Devices Read** for the inventory comparison. Record the region, environment UUID and integration expiry locally. If the permission or environment is unavailable, record that point and check whether NFR has a Platform environment with Blueprints enabled.
2. Choose one existing test Blueprint, ideally a draft with one known test group and a harmless, identifiable component such as Software Update Settings. Copy the Blueprint and platform device-group UUIDs. If no example exists, the list read can still be measured. A scoped draft is sufficient for the definition check. A device-delivery claim needs an already assigned test Mac and a separate status check.
3. From this spike's checkout run `python3 backend/scripts/probe_jamf_platform_blueprints.py` in a local terminal. It prompts for region, environment UUID, a client ID and a hidden client secret, followed by optional test object IDs. The computer ID is the numeric Jamf Pro ID used in #996. It prints a small JSON report. Only that report and the expected fixture type/expiry date belong in the findings. Blueprint settings, credentials, inventory values and IDs stay local.
4. Compare the report with the objects visible in Jamf. Record the UTC test time, role grants, integration expiry and whether each read returned the expected object. A denied or missing read remains an observation; the HTTP status alone does not establish why. If there are multiple Pro instances in the environment, confirm the Mac against its direct Pro record before interpreting a matching numeric ID.

## Decision still open

Capture the live evidence before proposing a connection setting. Record the required credential scope, coverage by endpoint, which fields can be retained, and how expiry would be surfaced. If the NFR subscription lacks Blueprints, document what Account actually offers and retain the definition and device-delivery checks as unverified.
