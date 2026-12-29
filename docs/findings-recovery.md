# Recover a refused device filter in Current findings

Open **Posture › Vulnerabilities › Current findings**. A refused device filter
leaves the filter in the address. No unfiltered result replaces it.

1. Look above the lists, in **By app** and beside the coverage count. Each
   can fail independently. When only coverage fails, the lists still show
   findings for the selected Macs.
2. For a temporary failure, use **Refresh filtered results** (**Gefilterte
   Ergebnisse aktualisieren**) to retry without losing the connection or
   search. This works even before the first list appears. Applying the
   unchanged device filter also retries. Reopen a build row to read it again.
3. To correct a condition, use **Device filter applied** where the editor
   is available. For a broken bookmark, ask
   the sender for the complete link. Reloading a broken link repeats the error.
4. To remove just the device restriction, choose **Clear device filter**
   (**Gerätefilter entfernen**). This can include Macs from other connections.
   Check the search, severity and grouping, which stay in place. Use **All Macs**
   to select the intended connection again before sharing a list.
5. Follow an app name or the **Macs** count for a build. The application record
   and device list retain the applied device filter. A build count opens the
   devices carrying that app and version. **By the numbers** still covers the
   whole organization.

| Message or opening words | What to check |
| --- | --- |
| The device filter is invalid. | Look for missing conditions or a link cut short in transit. Rebuild the filter or clear it. |
| The device filter could not be applied. | A long filter may exceed the limit. Clear it and rebuild with fewer conditions. |
| Select a Jamf connection in this organization for the department or building. | The saved connection is unavailable here. Choose a current Jamf connection and reselect the department or building. If the editor is unavailable, choose **Clear device filter** and rebuild the filter before exporting. |
| Inventory attribute unavailable. | Check the attribute's registry key, connection and collection quarantine. |
| Contains requires a string inventory attribute. | Use an exact comparison or **Unknown** for non-text values. |
| The EA regular expression is invalid. | Check brackets and escapes, or use a literal substring. |
| The EA regular expression would take the database too much memory to prepare. | Reduce repeat counts and consecutive optional terms. |
| The EA regular expression starts with '***' or an option that changes its syntax | Remove that prefix or option and use the default syntax. |
| The regex device filter exceeded the database time limit. | Simplify the expression or choose a narrower connection before applying again. |
| The database is still preparing other regex filters. | Wait a few seconds and select **Refresh filtered results**. |

If a list fails independently, follow that list's own instructions in
[troubleshooting §18](troubleshooting.md#18-posture-is-not-in-my-sidebar-or-vulnerabilities-lists-nothing).
