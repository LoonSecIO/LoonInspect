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
