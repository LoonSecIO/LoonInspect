# Recover an AI card after another administrator changed it

If **Remove** says the settings were already removed, another administrator or
tab got there first. There is nothing left to remove. API clients receive HTTP
404 in this case, even with a revision header.

If **Save** or **Remove** says your change was not applied, the saved card
changed while you were editing. Your form still holds your edits. The message
names the latest save time and administrator when the saved card provides them.

1. Copy the non-secret values you want to keep. Leave any API key in your
   password manager. **Reload card and discard draft** replaces this form.
2. If the reload fails, check the connection to LoonInspect. Retry the read
   before editing. If someone removed the card, confirm the removal with them
   before creating it again.
3. Compare the endpoint, service and model. Reapply only changes you still need.
   A blank key field keeps a stored key on the same endpoint. For a different
   endpoint, follow [the key checks](troubleshooting.md#43-a-save-is-refused-with-requires-re-entering-a-secret-or-key-and-i-did-not-change-the-url).
4. Save, or confirm Remove again. Verify the Saved label and time. A new conflict
   means the saved card changed again.

API clients can send the exact original `updatedAt` as `expectedUpdatedAt` in
the PUT body or as the `X-Expected-Updated-At` header on DELETE. Send JSON
`null` on a first PUT to prevent replacing an existing card. Keep all fractional
seconds and the time zone. On HTTP 409 with `detail.code` equal to
`card_changed`, fetch the cards again before retrying. Omitting the condition
retains the legacy behavior for older clients.
