# Attribute registry

Accounts with `device:read` can browse attribute metadata at `GET /api/attributes`.
Each entry has a stable key, label, origin, section, data type, change level,
effective tracking state, class and departure flag.

Built-in keys use `field:<section>.<field>` and origin `jamf_inventory`.
The registry includes all 94 device fields in the change policy. For the FileVault-enabled
usernames list, `dataType` describes each string element. Only `plain` fields are eligible for charts, including shared model codes, site and department IDs, and posture.
`identifier` covers hostnames, asset tags, barcodes, serial numbers, MAC addresses, provisioning and management IDs,
and procurement references (AppleCare, purchase order and account). `personal` covers assigned user and contact
details, position and FileVault usernames. All three classes remain browsable as metadata.

Extension attributes use `ea:<connectionId>:<definitionId>` and origin
`jamf_extension_attribute`. Their type comes from the latest observed definition.
An open departure marks the entry as departed. A quarantine on any collection for
the connection hides that definition. Value tracking follows the effective change
policy, including per-definition mutes.

Devices › Attributes lists built-ins and extension attributes. Its URL preserves the label search, origin, section and tracked-only filters.
The Jamf definition census reads flat and nested input metadata. The first recovery
of previously unread input metadata establishes a baseline. Later pop-up choice edits
update the ledger and the configured choices returned by the chart.

EA charting defaults off. An administrator can select **Allow value charts** for the connection and definition shown in the row, or use
`PUT /api/attributes/ea/{connectionId}/{definitionId}/chartability` with
`{"chartable": true}` or `{"chartable": false}`. The response echoes the saved choice.
The route requires `system:write`. Approve only definitions whose values are suitable
for grouping. The tenant stores each decision separately by connection and definition.
For #968, check the registry's `chartable` flag on each breakdown request, including
saved links. An EA's `plain` class alone grants no access. Chart approval grants no
model permission. #987 applies the existing AI disclosure policy separately.

## Current value breakdown

`GET /api/attributes/{key}/breakdown` accepts the same JSON `deviceScope` as Devices.
It counts current Jamf Macs. A missing EA row (including Macs on another connection)
counts as `notReported`. An EA row without a nonempty answer counts as `noValue`.
Built-ins use their current ledger section and nested field path. The ledger prunes
empty fields. Missing, null and empty built-in values all count as `notReported`. False and zero are values.

Each Mac counts once per distinct answer. `multiValued` means at least one scoped Mac
has multiple distinct answers. Exact value rows are ordered by descending count and then value.
For exact rows, `limit` defaults to 25 (1–1000). Configured pop-up choices always appear, even at zero.
`otherValues` counts omitted values and `otherDevices` counts distinct Macs holding
any of them. `distinctCount` counts observed nonempty values. Identifier and personal
attributes return `unique: true` and only aggregate counts. EA chart approval and
quarantine are checked on every request, including saved links.

Integer and date attributes default to occupied ranges ordered by ascending bounds.
Each row has inclusive `from` and `to` bounds and a distinct Mac `count`. Signed
64-bit integers use up to twelve equal-width ranges based on the scoped population.
Integer bounds outside the JavaScript safe integer range are decimal strings. Each bound
within that range is a JSON number. Use the returned order for display.
Dates use UTC days through a 90-day span and calendar months for longer spans.
A timestamp without an offset uses UTC. A Mac with answers in several ranges counts
once in each. Range counts have no equivalent exact-value device filter.

`unparsed` counts distinct Macs with a nonempty answer that could not be parsed for
the declared type. Use `exact=true` to see stored values, including malformed ones.
Pop-ups always use exact rows and preserve unused choices.

## Device filters and the device list

Use a registry key in a `deviceScope` condition with `field: "attribute"`. Exact comparisons use the text of a value, including `true`, `false` and `0`. A Mac with several values matches `is` when any value matches and `is_not` when it has values and none match. String attributes also accept `contains`, a case-insensitive literal substring. The `unknown` operator includes both empty answers and Macs that did not report the attribute.

On `GET /api/devices`, `withAttribute=<key>` adds the selected values to each returned row as `attributeValues`. A reported empty answer gives an empty array. A missing answer gives null. The parameter leaves the filtered population and pagination unchanged. CSV applies the same deviceScope and keeps its fixed columns. EA keys select the definition on their named connection.
