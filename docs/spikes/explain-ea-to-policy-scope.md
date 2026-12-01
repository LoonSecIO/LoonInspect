---
question: Starting from a Mac's extension attribute value, which links to smart-group membership and policy scope can Explain this prove from what 1.5.1 collects, and what does each remaining link need?
owner: kylepazandak
opened: 2026-12-01
review-date: 2026-12-08
---

# Explain: from an extension attribute to group membership and policy scope

Opened for [#1076](https://github.com/LoonSecIO/LoonInspect/issues/1076). The spike stays open: this entry is the half that needs no Jamf tenant, and the live pass on an NFR instance is still owed.

## 2026-12-01: local replay

**1.5.1 already collects everything needed to go from the value to the group. It collects nothing about policies, so every chain stops at the group.**

- **Today's answer** to a right-click on `LI Lab - OS Update Ring = Pilot` shows fourteen facts about the value, the field format and the Mac, and none about a group or a policy. It fails all four checks of the issue's `check-pilot.py`, facts only and with a local model.
- **From collected data alone**, a prototype on this branch leads with: *"This Mac's LI Lab - OS Update Ring is Pilot. Jamf lists it in LI Lab - Pilot Macs, whose criteria test this attribute (is Pilot). LoonInspect does not collect policy scope, so what that group puts a Mac in scope for is not known."* It fails one check: the policy's name.
- **Policy targets, limitations, exclusions and run history** are not collected. R3, R7 and the policy sentence of every other case wait on the reads [#996](https://github.com/LoonSecIO/LoonInspect/issues/996) is capturing.
- **A model does not fix the first view.** Given the new relationship facts first, the 27B local model still opened with the Mac's model, OS version and field type.

Everything below was produced on a synthetic lab. Group membership in it was decided by the harness standing in for Jamf, so each statement about what Jamf lists is an assumption until the live pass repeats it.

### How it was replayed

`backend/tests/explain_lab.py` is the issue's lab as a stand-in Jamf Pro tenant: Macs A and B, the three `LI Lab` extension attribute definitions from the issue's request bodies, the static groups Test Macs and Exceptions, and the three smart groups with their two-clause criteria. It extends the existing `tests/jamf_fake.FakeJamf`, so every row is written by the product's own sweep (`run_enabled_collections`) and has the shape a real pass leaves: ledger spans, device rows, the extension attribute projection and the group membership projection. The first sweep recorded 2 Macs, 5 groups and 3 definitions.

`docs/spikes/explain-ea-to-policy-scope/replay.py` arranges each case, sweeps again, and clicks through `POST /api/explain` as a signed-in account. A panel test (`frontend/src/features/explain/firstView.lab.test.tsx`) renders each reply in the real panel and keeps the text visible before anything is expanded. Replies, first views and checker output are under `docs/spikes/explain-ea-to-policy-scope/results/`: `baseline/` is 1.5.1 with only the harness added, `prototype/` is this branch.

Each run made 25 clicks. 23 were answered and 2 were refused with 404, which is the wanted result for those two (a key or a device scope from another connection).

### The current answer against the desired first view

**Desired (R1, from the issue):** "This Mac is in the Pilot update ring. Jamf lists it in LI Lab - Pilot Macs, which puts it in scope for LI Lab - Pilot Notice." A missing run record is told apart from unavailable history, and nothing suggests an OS update was installed.

**1.5.1, facts only** (`results/baseline/R1.first-view.txt`). Nothing is collapsed in the 1.5.1 panel, so this is all initially visible:

```text
Attribute on device 1 ea:1:201
Verified facts
Current value          ["Pilot"]
Model disclosure       The current value is withheld from the model.
Last recorded change   No recorded change
Attribute              LI Lab - OS Update Ring
Description            Assignment to a test OS rollout wave. The assignment alone does not schedule an OS update.
Data type              STRING
Input type             POPUP
Pop-up choices         ["Broad", "Hold", "Pilot"]
Origin                 Jamf extension attribute
Fleet distribution     Value charts are off for this extension attribute.
OS version             14.6.1
Model                  Mac15,7
Managed                true
Last inventory         2026-12-01T09:00:00+00:00
AI features are off.
What was withheld or not read
The current value is withheld from the model.
```

```text
$ python3 check-pilot.py results/baseline/R1.first-view.txt
Missing fixture name: LI Lab - Pilot Macs
Missing fixture name: LI Lab - Pilot Notice
Missing explanation of the policy scope
Unrelated inventory or field metadata is visible
```

**1.5.1 with a model.** Ollama was running on this Mac with two models, reached through the product's own provider path with reasoning set to none, as the #995 benchmark ran them. Both fail the same four checks, because the facts above are still on screen.

| Model | Result | Summary shown |
| --- | --- | --- |
| `qwen3.5:2b` | `unusable_reply` | None. "The model reply could not be used. Try again." |
| `qwen3.8:27b-mlx` | answered | "The subject is a managed Mac15,7 running macOS 14.6.1. The Jamf extension attribute 'LI Lab - OS Update Ring' is a STRING type with a POPUP input. No recorded change was observed for this attribute. The last inventory was on 2026-12-01T09:00:00+00:00. No observed value for the attribute is present in the supplied facts." |

The model was never given the value: an extension attribute's value is withheld from every model, and that rule is kept.

**Prototype, facts only** (`results/prototype/R1.first-view.txt`):

```text
Attribute on device 1 ea:1:201
What this value does here
This Mac's LI Lab - OS Update Ring is Pilot. Jamf lists it in LI Lab - Pilot Macs, whose criteria test this attribute (is Pilot). LoonInspect does not collect policy scope, so what that group puts a Mac in scope for is not known.
LI Lab - OS Update Ring: Assignment to a test OS rollout wave. The assignment alone does not schedule an OS update.
LI Lab - Pilot Macs
Policy scope: not collected
Evidence (24)
AI features are off.
What was withheld or not read
The current value is withheld from the model.
```

```text
$ python3 check-pilot.py results/prototype/R1.first-view.txt
Missing fixture name: LI Lab - Pilot Notice
```

Two cautions about that one remaining line:

- **The scope check passes for the wrong reason.** The checker looks for the word "scope", and the sentence that says policy scope is not collected contains it. Nothing here explains a policy's scope.
- **The checker does not catch the model's summary.** With the prototype, the 27B model wrote: "The subject is a managed Mac15,7 running OS 14.6.1. It belongs to the group 'Referencing group 1' based on the attribute 'LI Lab - OS Update Ring'. This attribute is a Jamf extension attribute of type STRING with a POPUP input. …" That is the reported problem in the model's words, and it passes the metadata check only because it does not use the phrases "OS version" or "input type". An earlier run of the same click, not kept, worded it "with input type POPUP" and was flagged.

### What each link needs

"Provable now" means from rows a 1.5.1 sweep already writes, with no new Jamf read.

| # | Link | Provable now | Needs new collection | Needs a Jamf privilege |
| --- | --- | --- | --- | --- |
| 1 | The Mac's current value of the attribute | Yes | No | Already held (inventory) |
| 2 | The value's definition: name, description, data type, input type, pop-up choices | Yes | No | Already held: Read Computer Extension Attributes. Without it the definition census is skipped and nothing downstream can be joined |
| 3 | What a script attribute measures | Its description, yes. Its script text is kept only when script collection is on, reaches no model (ruling 9 on #960), and was not used | No | Already held |
| 4 | The smart groups whose criteria name the attribute, on the same connection | Yes, where the criterion's name resolves to exactly one visible definition. Jamf's criteria carry the attribute's name and no id | No | Already held: Read Smart Computer Groups |
| 5 | Whether the Mac's value satisfies that clause | Not decided by LoonInspect. The clause can be shown beside the value | No data is missing. It needs a ruling, below | None |
| 6 | Whether Jamf lists the Mac in the group | Yes: in, not in, or unknown | No | Already held |
| 7 | The group's other clauses, including one "member of" step into another group | Yes, with the group reader's limits: the first group reference in a definition, one level deep, four criteria of the referenced definition | No | Read Static Computer Groups when the referenced group is static. Without it the step reads "unknown" |
| 8 | Groups that require membership of that group (the indirect step) | Yes, one level outwards | No | Already held |
| 9 | When the membership began | Yes, when the change log holds the add or remove | No | Already held |
| 10 | Policies that target the group | No | Policy scope: targets | Yes. #996 found policies only in Jamf's Classic API, from Jamf's reference and not yet from a tenant; its step 7 finds the privilege |
| 11 | A policy's limitations | No | Policy scope: limitations | As 10 |
| 12 | A policy's exclusions, and whether one decides the result | No | Policy scope: exclusions | As 10 |
| 13 | Whether a policy ran on this Mac | No | One Mac's policy history | #996 lists computer history as Classic, under Read Computers, from Jamf's reference |
| 14 | "No policy references this group" | No | A policy scope read known to be complete | As 10 |

The replay's request log is the evidence for rows 10 to 14. Across both connections and every sweep the connector asked Jamf for the version, the collection settings, departments, buildings, extension attribute definitions, the smart-group list and each smart group, the static-group list, and computer inventory. The lab tenant raises if any path containing "polic" is requested, and it never did.

**A ruling this needs (row 5).** The issue's R2 and R6 wording says a criterion "does not match" and that "less than is false" at equality. `explain_group.py` opens with "Jamf alone evaluates criteria", and the prototype keeps that: it shows the clause, the Mac's value and what Jamf listed, and draws no conclusion of its own. In the replay that was enough to show the boundary: with the threshold at 12 and the Mac at 12 the first view reads "is 12 … does not list it … (less than 12)", and at 13 it reads "lists it". My recommendation is to keep it that way. Writing our own evaluator means matching Jamf's handling of case, whitespace, types and empty answers, and being wrong in the first view when we do not.

### Case by case

Every row is from `results/prototype/`. "Stops at" is the last link the first view could verify.

| Case | Arranged | First view from collected data | Stops at |
| --- | --- | --- | --- |
| R1 | The lab as built | Value is Pilot. Jamf lists the Mac in Pilot Macs, whose criteria test this attribute (is Pilot) | The group. No policy named, no claim about a run or an OS update |
| R2 | The same click on B, then A moved to Broad and swept again | Value is Broad. Jamf does not list it in Pilot Macs (is Pilot). After the move, A's answer is the same as B's, with the change from Pilot in the evidence. A's earlier membership is not reported as current | The group |
| R3 | A back to Pilot and added to Exceptions | Identical to R1. LoonInspect observes A in Exceptions, and cannot know that Pilot Notice excludes that group | The group. **The exclusion that decides the result is invisible** |
| R4 | A still Pilot, removed from Test Macs | Value is Pilot. Jamf does not list it in Pilot Macs, whose criteria test this attribute (is Pilot) "and also require membership of LI Lab - Test Macs, where Jamf does not list this Mac" | The group. The matching value is shown not to establish membership |
| R5 | Chrome Version: a version on A, "Missing at standard path" on B, then "Unknown" on B | The value, Chrome Check's clause (is Missing at standard path), and listed or not listed. The definition's own description sits beside the attribute's name as its source. "Unknown" is shown as its own value and is not listed | The group. What the script measured rests on the description; the script text was not read |
| R6 | Data Free GiB at 12 against less than 20, then the threshold at 12, at 13, then an empty answer | Listed at 20; not listed at 12; listed at 13; "This Mac reported no value" and not listed when empty | The group. No claim that cleanup happened |
| R7 | Trigger the policy and compare before and after | Not replayed | Nothing to replay: no policy history is collected |
| R8 | Partial and ambiguous evidence, six ways | See the list below | The last verified link, named in the sentence |
| R9 | Nested Pilot requires Pilot Macs; then it is deleted | Both steps named: listed in Pilot Macs, "also lists it in LI Lab - Nested Pilot, which requires membership of LI Lab - Pilot Macs". After the deletion, Pilot Macs alone | The group. "No policy reference found" cannot be said, because policy scope is never read |

R8 in detail:

- **Policy scope unavailable.** That is every case today, and the last sentence of every first view says so.
- **Static groups denied** (the list answers 403). The Mac is still shown in Pilot Macs. The first view adds that the last catalog pass could not confirm which groups still exist, and the "member of Test Macs" step in the evidence reads "Unknown: incomplete smart or static group catalog".
- **A partial membership read** (one membership row without a group id). "LI Lab - Pilot Macs tests this attribute (is Pilot), but the last inventory read does not show whether Jamf lists this Mac in it."
- **A second connection** reusing every name and numeric id, with its own Pilot Macs selecting Hold. Each connection's click answered from its own rows only. A key from the other connection, and a device scope bound to the other connection, were both refused with 404.
- **A reference by another group, and a matching literal under another attribute.** A was also in a group testing `LI Lab - Decoy Ring is Pilot` and in an unrelated static group. Neither appears anywhere in the answer.
- **Two definitions with one name.** The reference is not attributed: "that name does not resolve to this definition alone on this Jamf connection". This can only be replayed locally; I do not know that Jamf allows it.

### The prototype

All of it is spike code, to be read and re-derived, not merged.

- **`backend/app/core/explain_relationships.py`** is the reverse lookup: from the device and the definition to the current smart groups on the same connection whose criteria name it, with Jamf's observed membership for each, and one step outwards to groups that require one of those. It calls `explain_group`'s `_criterion_facts`, which runs `criterion_keys` and `_nested_group`, and counts a group only where that reader resolved a criterion to this definition. It wraps `explain_attribute.attribute_facts` without changing it.
- **What it adds to the answer.** Reader-only `lead` sentences, each carrying a link to its source; two facts a model may read, which carry no name and no literal (`group_reference`: an ordinal and in, not in or unknown; `policy_scope`: "Not collected"); and the group reader's criterion facts for each referencing group, reader-only.
- **`frontend/src/features/explain/ExplainPanel.tsx`** leads with the sentences under "What this value does here", lists each source once as a link (the attribute with its description, each group, and "Policy scope: not collected"), and puts every other fact behind a closed "Evidence (n)" disclosure. An answer with no lead sentences renders exactly as before.
- **Kept as they were:** the device filter (`deviceScope`), the tenant session, the connection boundary, the evidence source switches (with definitions off, the answer is the 1.5.1 answer), the withholding of values, names and operands from a model, and ruling 9 on script text. No Jamf client code was written.
- **`backend/tests/test_explain_relationships_db.py`** is the ring case as a regression from the click, facts only, through the real sweep: R1, R2, R4, the two R8 decoys, the duplicate name, and R9 before and after.

What the prototype gets wrong on purpose, for the implementation to fix: the sentences are English text built in the backend, where the page's other strings are English and German; it reads a nested step's state back out of the group reader's text; and a `lead` sentence is cut at 256 characters like any other fact.

### Also seen

- **Membership is as fresh as the last sweep, and the label says otherwise.** In R6 the threshold was edited with no new inventory from the Mac. The next sweep recorded the membership change while "Last inventory" stayed at 09:06. The group reader calls this "Membership at last inventory".
- **The panel's title is two ids**: "Attribute on device 1 ea:1:201".
- **"What was withheld or not read"** shows "The current value is withheld from the model" in the first view even when no model is configured.
- **Both local models end as `budget_exhausted`** when the provider card leaves reasoning effort unset. The replay sets it to none.

### Replayed only locally

Every case here: R1 to R6, R8 and R9. In each, what "Jamf lists" was decided by `LabJamf.lists()`. Its assumptions, for the live pass to check one by one:

1. `is` on a string attribute is exact equality. Case and surrounding whitespace were not varied.
2. `less than` on an integer attribute compares numbers, and an empty answer matches nothing.
3. After a criteria edit Jamf recalculates membership without new inventory, and the inventory API returns the new list under the unchanged report date. R6's boundary rows depend on this.
4. A static group's members carry it in their inventory's group list.
5. A smart group's criteria name an extension attribute by its display name. What a rename does to existing criteria was not replayed.
6. A static-group list that answers 403, a membership row with no id, and two definitions sharing a name are shapes this harness made up.

### What still needs the live NFR pass

- The lab built in Jamf as the issue describes, swept by LoonInspect, with R1 to R6, R8 and R9 repeated and Jamf's own screens as the answer key.
- The six assumptions above.
- R3 and R7 in full, and the policy sentence of every case. Both need policy scope and one Mac's policy history, so both follow #996.
- R9's last clause: "no policy reference found" only when policy scope was read completely.
- The per-case record the issue asks for: Jamf version, pseudonymous connection, object ids, collection times, expected and observed answer.
- A second authorized instance, when there is one.

### Proposed pieces

Each is one issue and one pull request. The first five need nothing from Jamf that 1.5.1 lacks. None is filed; filing and scheduling are Kyle's.

| # | Piece | Needs first |
| --- | --- | --- |
| 1 | **Explain: the group reader returns its steps as data.** A criterion pairing and a nested "member of" step become structured results (group, operator, observed state) that the reader then words. No change to any answer. It also moves `display_value` and `shareable_value` out of `explain_attribute`, which removes the import cycle the prototype works around | Nothing |
| 2 | **Explain: from an extension attribute to the groups whose criteria name it.** The reverse lookup and the indirect step as relationship facts in the attribute answer, facts only, with the lab tenant and the ring regression (R1, R2, R4, R8, R9) | 1 |
| 3 | **Explain: the panel leads with the answer and folds the evidence.** The lead travels as codes and parameters so the panel words it in English and German; sources as links; evidence behind a disclosure; the title names the Mac and the attribute; a first-view regression in the frontend lane | 2 |
| 4 | **Explain: what a model is given for an attribute value.** Relationship facts first; the Mac's OS, model and managed state and the field's types left out unless a criterion depends on them; a new prompt version with held-out cases and a live run, by #995's method | 2 |
| 5 | **Explain: say when membership was last read.** The collection time beside the membership, in place of "at last inventory" | Nothing |
| 6 | **Explain: the policy sentence.** Which policies target the group, which exclude the Mac, an exclusion deciding the result (R3), an unresolved limitation named as one, and "no policy reference found" only on a complete read (R9) | 2, and #960 stage 5's policy census and "which policies scope a group in or out", which wait on #996 |
| 7 | **Explain: execution as its own fact.** A successful run claimed only with a matching policy, Mac, result and timestamp; a missing record told apart from unavailable history (R1, R7) | 6, and #960 stage 5's read of one Mac's policy logs |

Pieces 6 and 7 add no collection of their own. The collection they need is already listed, unfiled, under stage 5 of #960.

### Reproduction

The branch is `spike/explain-ea-to-policy-scope`. The baseline is at `b1b34cde`, which is 1.5.1 (`cc13e279`) plus the harness.

```sh
docker run -d --name loon-spike1076-db -p 127.0.0.1:55476:5432 \
  -e POSTGRES_USER=looninspect -e POSTGRES_PASSWORD=looninspect -e POSTGRES_DB=looninspect postgres:17-alpine
docker exec loon-spike1076-db psql -U looninspect -d looninspect \
  -c "CREATE ROLE looninspect_app LOGIN PASSWORD 'looninspect_app' NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS" \
  -c "CREATE DATABASE looninspect_lab OWNER looninspect_app"

cd backend
DATABASE_URL=postgresql+asyncpg://looninspect_app:looninspect_app@127.0.0.1:55476/looninspect_lab \
ENCRYPTION_KEY="$(openssl rand -base64 32 | tr '+/' '-_')" \
uv run --frozen python ../docs/spikes/explain-ea-to-policy-scope/replay.py /tmp/lab --model qwen3.8:27b-mlx

cd ../frontend
EXPLAIN_LAB_IN=/tmp/lab EXPLAIN_LAB_OUT=/tmp/lab npx vitest run src/features/explain/firstView.lab.test.tsx
python3 ../docs/spikes/explain-ea-to-policy-scope/check-pilot.py /tmp/lab/R1.first-view.txt
```

The replay wants an empty database each time, and `--model` wants that model already loaded in Ollama on the same Mac. `docs/BRANCHING.md` §3.1 has this branch deleted once the finding merges, so the recorded results last only as long as it does; what this entry concludes is in the tables above.

### What was not measured

- The lookup's cost on a real catalog. The lab has five groups; the read is one containment filter over a connection's current group definitions, then the group reader once per referencing group, capped at ten.
- Criteria joined with OR, or grouped with parentheses. The prototype's "also require" wording assumes AND, which is all the lab uses.
- An attribute tested by more than two groups. The first view names two and counts the rest.
- Multi-value attributes, a renamed attribute, and a definition that has left Jamf.
- More than one model run per click. Each model answered R1 once per recorded run.
