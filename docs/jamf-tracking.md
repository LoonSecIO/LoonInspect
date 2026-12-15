# Track Jamf profiles, scripts and Blueprints

**Runbook · In development · Off by default**

Use **Settings › Connections › your Jamf Pro connection › Collections › Jamf object tracking**.
The panel requires permission to edit connections (`connection:write`). All four switches
are independent. They add read-only work to this connection’s full device sweeps. Saving
leaves schedules, inventory sections, retention and Jamf permissions unchanged.

## Choose what to collect

| Switch | Required read access | What a sweep records |
| --- | --- | --- |
| **Profile scope** | Jamf Pro · Read macOS Configuration Profiles | All-computers flag and IDs for supported targets, limitations and exclusions. Personal or unsupported conditions appear as redaction markers. |
| **Payload types** | Jamf Pro · Read macOS Configuration Profiles | Type identifiers only when Jamf supplies them separately in the profile list. |
| **Standalone scripts** | Jamf Pro · Read Scripts | The readable script library, including category, priority, parameter labels and interpreter where available. The latest readable source is encrypted. |
| **Blueprints** | Jamf Platform · `blueprints:read` | Ordered steps, component types, declaration metadata, group references and activation changes. Deployment state and aggregate counts have their own coverage row. |

The profile switches share one list request. Scope adds one [Scope subset read](https://developer.jamf.com/jamf-pro/reference/findosxconfigurationprofilesbyidsubset)
per profile. LoonInspect never requests the full Jamf Pro profile or downloads a
`.mobileconfig` to infer types. A PPPC type alone tells you nothing about individual grants.

For **Blueprints**, use an authorized [Jamf Account integration](https://developer.jamf.com/platform-api/reference/platform-api-fundamentals)
scoped to the Platform environment. Enter its **Region**, **Environment ID** (UUID),
**Client ID** and **Client secret**. The Platform session is separate from Jamf Pro.
The integration secret is encrypted at rest.
For a different Jamf Pro tenant, create a separate connection. Reusing a connection
for another tenant can compare unrelated objects with the same numeric ID.
Within a LoonInspect tenant, only one connection can hold a given environment. An environment
may include several Jamf tenants. Check its extent before enabling collection.

Access tokens renew during collection. Track integration expiry separately in Jamf Account.
To rotate the secret, enter its replacement and save. Leaving it blank keeps the saved
secret when the region, environment and client ID are unchanged.

## Verify the first sweep

1. Select **Save tracking settings**. Wait for the next scheduled **Device sweep** or
   select **Run now** on that row if you have `device:sync`. Recent activity, webhooks
   and group catalog refreshes skip these reads.
2. Select **Refresh** beside **Last collection**. Each row shows its own status, counts
   and time. **Complete** with zero discovered means the authorized view returned no
   objects. **Partial** can include usable observations. **Presence unknown** means the
   latest evidence cannot confirm an older entry. **No longer returned** means a complete
   list omitted the entry. Neither establishes deletion. Check the row even if the
   overall sweep succeeded. A missing deployment report leaves the definition intact.
3. Select a row and search by name or ID. The first successful read sets the baseline.
   **View changes** opens later differences recorded under your change tracking policy.
   A repeat sweep with unchanged data should stay quiet.

### Interpret the evidence

- **Profiles.** Open **Profile scope**, choose a profile, enter a **Jamf computer ID** on
  this connection and select **Explain assignment**. Compare the scope and inventory times.
  A Mac can be excluded while inventory still reports the profile installed. Missing group
  evidence or an unevaluated limitation can leave assignment **Unknown**. Installed profiles
  and group memberships come from device inventory.
- **Scripts.** Open **Jamf script** and choose **Show current script** for a readable
  source. A failed read preserves the earlier observation. Treat the displayed text as sensitive. Changes record edits without source or
  digests. There is no source revision history. This collection does not determine which
  policies reference a script or whether removal is safe. Extension attribute scripts
  remain under **Devices › Attributes**.
- **Blueprints.** A conditional step can record an activation edit without revealing
  predicate text. Component metadata distinguishes native declarations from wrapped
  legacy profiles. Payload values stay out of observations, so edits confined to those
  values can go undetected. Group IDs remain unresolved. A definition change alone
  establishes neither deployment nor application to an individual Mac.

## Disable or roll back

Clear the relevant switches and select **Save tracking settings**. Subsequent full sweeps
skip those reads. Existing history and encrypted script records remain. To release the
Platform environment, turn off **Blueprints**, select **Remove saved Platform credentials
when saving** and save. This removes the local link and secret. The integration in Jamf
Account remains unchanged.

For a version rollback, follow [Operations §5](operations.md#5-rollback). A database
downgrade across this feature removes tracking settings, coverage and the saved Platform
integration. Check your backup and access to the original credentials first.

For incomplete results, see [Troubleshooting §55](troubleshooting.md#55-jamf-object-tracking-is-missing-or-incomplete).
