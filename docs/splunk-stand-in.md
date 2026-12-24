# Trying a Splunk destination without a Splunk

`backend/scripts/splunk_stand_in.py` takes the place of Splunk's HTTP Event Collector (HEC) on your
computer. It checks the token, answers with the codes Splunk documents, keeps every event it accepts,
and can fail when you tell it to. Use it to see what LoonInspect sends, and to watch a delivery retry.

**It is not Splunk.** It indexes and searches nothing, applies no `props.conf`, and speaks plain HTTP
only. "Tested against the stand-in" is what a check with it shows. It does not show that a real
Splunk accepts, parses or searches the events. For that, follow [`splunk-setup.md`](splunk-setup.md).

It is a developer's tool: it runs from a source checkout and is not in the container image or the Mac
app. It needs macOS or Linux and Python 3.9 or newer, and installs nothing.

## Start it

From the top of the checkout:

```bash
python3 backend/scripts/splunk_stand_in.py run
```

It prints the URL and the token to enter, and then one line for each request. Leave it running, and
stop it with Control-C.

In LoonInspect, open **Settings › Destinations › Add destination** and choose Splunk:

| Field | What to enter |
| --- | --- |
| URL, when LoonInspect runs in Docker Desktop | `http://host.docker.internal:8088/services/collector` |
| URL, when LoonInspect runs on this computer, as the Mac app does | `http://127.0.0.1:8088/services/collector` |
| Secret | the token it printed |
| Transport security | **Allow HTTP (lab only)** |

Save it, and press **Test**. A line with `200` appears where the stand-in runs. Events that were
already waiting follow within about 30 seconds, and a device's own events come with the next
collection.

**A destination that already has a token.** LoonInspect never shows a saved token again. Start the
stand-in with `--learn-token` and it accepts the first token that arrives, then only that one. It
keeps the token's SHA-256, not the token.

## See what arrived

```bash
python3 backend/scripts/splunk_stand_in.py show
```

It counts the events by `sourcetype` and names the Jamf Pro servers they came from. **Repeats** counts
events that arrived more than once, which is expected after a lost answer: LoonInspect delivers at
least once and sends the whole delivery again.

Every accepted event is one line of `~/.looninspect-splunk-stand-in/events.jsonl`, with the HEC event
under `hec`. For example, the app names one Mac sent, with `jq`:

```bash
jq -r 'select(.hec.sourcetype == "loon:jamf:mac:app") | .hec.event.app.name' ~/.looninspect-splunk-stand-in/events.jsonl
```

**That file is a real fleet's inventory when a real fleet sends it.** Only your account can read it,
and it is outside the checkout so that it cannot be committed. Delete it when you are done:

```bash
python3 backend/scripts/splunk_stand_in.py clear
```

## Make it fail

While it runs, choose its answer from another window. This one refuses the next three requests, then
accepts again:

```bash
python3 backend/scripts/splunk_stand_in.py answer busy --times 3
```

Without `--times` it keeps giving that answer until you run `answer ok`. Starting it again also
returns it to `ok`.

| Answer | What the stand-in does | Kept? | What LoonInspect shows |
| --- | --- | --- | --- |
| `ok` | accepts | yes | a delivery |
| `busy` | 503, code 9 | no | `HTTP 503` |
| `full` | 429, code 26 | no | `HTTP 429` |
| `error` | 500, code 8 | no | `HTTP 500` |
| `disabled` | 403, code 1 | no | `HTTP 403` |
| `bad-token` | 403, code 4 | no | `HTTP 403` |
| `wrong-index` | 400, code 7 | no | `HTTP 400` |
| `too-large` | 413 | no | `HTTP 413` |
| `hang-up` | closes the connection without an answer | no | *The endpoint returned an invalid HTTP response* |
| `lose-answer` | accepts, then closes without an answer | yes | the same words, and the retry arrives as repeats |
| `slow` | accepts, then answers after 30 seconds | yes | *The endpoint timed out*, and the retry arrives as repeats |

To see a refused connection instead, stop it. A failed delivery is tried again after 60 to 90 seconds,
then waits about twice as long each time ([`troubleshooting.md`](troubleshooting.md) §3 has the ladder).
**Test** is sent once and never retried, and it counts as one of `--times`.

## When it does not work

| What you see | What to do |
| --- | --- |
| `Port 8088 is already in use` | A real Splunk or another program has it. The message has the command that names it. Or start with `--port 18088` and use that port in the URL. |
| `A stand-in is already running` | Use that one, or give this one its own `--folder`. |
| **Test** says *Connection refused* and no line appears | Check that it is running, and that the URL is the one for where LoonInspect runs. Inside a container, `127.0.0.1` is the container. |
| **Test** says plain `http://` is refused | Set Transport security to **Allow HTTP (lab only)**. |
| `403 refused: the token is not the one it accepts` | Enter the token from the file that line names. With `--learn-token`, delete the file it names to learn a new one. |
| `503 refused: events.jsonl would pass its limit` | It holds 1 GB. Run `clear`, or start it with a larger `--max-mb`. Nothing is lost: LoonInspect sends the refused events again. |
| `503 refused: … could not be written` | Check the disk's free space and who owns the folder. |

**On Linux**, Docker does not reach a program that listens on `127.0.0.1` of the host. Start it with
`--listen` and the address of the Docker bridge, usually `172.17.0.1`, and see
[`splunk-setup.md`](splunk-setup.md) §3 for the `host.docker.internal` name. Any address other than
`127.0.0.1` lets other computers reach it, and the token and the inventory are not encrypted on the way.

## What it does not imitate

- TLS. To test a certificate, use a real HEC ([`splunk-setup.md`](splunk-setup.md) §5).
- Tokens in the URL or as Basic authentication, compressed requests, `/raw`, and indexer acknowledgment.
  LoonInspect uses none of them, and the stand-in refuses them.
- More than one index. A request that names an index other than `main` is refused; LoonInspect names none.
- Splunk's parsing: timestamps, line breaking, truncation and field extraction.

The codes come from Splunk's *Troubleshoot HTTP Event Collector* page, read on 2026-12-24. That page
does not say what happens to the events before a malformed one. The stand-in keeps them, which is the
case LoonInspect's delivery is written for (`_attempt_hec_delivery` in `backend/app/core/outbox.py`).
