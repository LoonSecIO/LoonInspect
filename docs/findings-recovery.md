# Recover a refused device filter in Current findings

Open **Posture › Vulnerabilities › Current findings**. A refused device filter
leaves the filter in the address. No unfiltered result replaces it.

1. Read the reason above the lists, or in **By app** if only that list failed.
   A shared link can fail before the search box appears. **Clear device filter**
   remains available beside the message.
2. If you need to keep the same Macs, use **Device filter applied** to correct
   the conditions where the editor is available. For a broken bookmark, ask
   the sender for the complete link. Reloading a broken link repeats the error.
3. To remove just the device restriction, choose **Clear device filter**
   (**Gerätefilter entfernen**). This can include Macs from other connections.
   Check the search, severity and grouping, which stay in place. Use **All Macs**
   to select the intended connection again before sharing a list.
4. Follow an app name or the **Macs** count for a build. The application record
   and device list retain the applied device filter. A build count opens the
   devices carrying that app and version. **By the numbers** still covers the
   whole organization.

| Message or opening words | What to check |
| --- | --- |
| The device filter is invalid. | Look for missing conditions or a link cut short in transit. Rebuild the filter or clear it. |
| The device filter could not be applied. | A long filter may exceed the limit. Clear it and rebuild with fewer conditions. |
| Inventory attribute unavailable. | Check the attribute's registry key, connection and collection quarantine. |
| Contains requires a string inventory attribute. | Use an exact comparison or **Unknown** for non-text values. |
| The EA regular expression is invalid. | Check brackets and escapes, or use a literal substring. |
| The EA regular expression would take the database too much memory to prepare. | Reduce repeat counts and consecutive optional terms. |
| The EA regular expression starts with '***' or an option that changes its syntax | Remove that prefix or option and use the default syntax. |
| The regex device filter exceeded the database time limit. | Simplify the expression or choose a narrower connection before applying again. |
| The database is still preparing other regex filters. | Wait a few seconds and apply again. |

If a list fails independently, follow that list's own instructions in
[troubleshooting §18](troubleshooting.md#18-posture-is-not-in-my-sidebar-or-vulnerabilities-lists-nothing).
