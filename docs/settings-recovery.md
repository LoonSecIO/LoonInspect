# Recovering a Settings edit

### Edit is unavailable after a save

1. Wait for the connection, collection or destination list to finish loading. If the refresh
   fails, the visible rows show the last successful read. A save can already
   have succeeded even when its new values are missing here.
2. Check that LoonInspect is running. Use **Reload destinations** or
   **Reload collections** to read the saved rows again without repeating the
   change. For a failed connection list, copy any unsaved changes before
   reloading Settings › Connections. Compare the saved values before
   making another change. For a persistent failure, follow
   [troubleshooting §39, step 6](troubleshooting.md#39-a-connections-collections-say-skipped-and-nothing-new-arrives-from-its-jamf-pro).
3. If a connection or collection disappears during an edit, the form keeps
   your text for copying. Cancel that edit and check the audit log with an
   administrator before creating a replacement. Deleting the row yourself
   closes its editor.

After **Enable** or **Disable**, wait until the new state appears before
editing the row. While the form is open, change **Enabled** inside the form
or cancel before switching it on the row.

On Settings › Destinations, wait for the save to finish before switching rows.
If a save fails, the editor keeps your text and shows the reason near Save.

### Jamf sections or re-emit destinations could not be read

1. For a Jamf collection that needs sections, keep a copy of any changes,
   check that LoonInspect is running and reopen the form. An empty section
   list also prevents saving. Check the server version if it stays empty.
   An Addigy schedule and a Jamf group catalog use no section picker.
2. If Re-emit inventory cannot read the targets, nothing is sent. Open
   Settings › Destinations and check that the intended destination is enabled.
   Cancel and reopen Re-emit inventory, then select that destination before
   confirming. **Every enabled destination** sends a copy to all enabled
   destinations. A successful read with none enabled also keeps sending off.
3. If the message returns, check the app log for
   `GET /api/mdm/providers/jamf/sections` or `GET /api/destinations`. For a
   403, ask an administrator to check `connection:read` or `destination:read`
   respectively. If the request never reaches LoonInspect, check connectivity
   and the proxy. For server errors, check `/api/health` and follow
   [troubleshooting §4](troubleshooting.md#4-it-will-not-start-or-it-starts-and-every-connection-is-unreadable).
