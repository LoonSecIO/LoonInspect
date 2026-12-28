# Independent provider review on LoonInspect

[Rule 30575478](https://github.com/LoonSecIO/LoonInspect/rules/30575478) requires
the `independent-provider-review` commit status for pull requests into `main`.
As of December 28, 2026, GitHub accepts this status only from **LoonSec Yatagarasu**
(App ID `6434509`). It is an additional requirement alongside the seven existing
checks. The rule has no bypass actors. A passing status leaves the merge decision
with the maintainer.

## What the author needs to do

1. Open the pull request through the author’s GitHub App. Include one accurate
   `Writer: <model> (<provider>)` line in the description. For example, a change
   by GPT-6 through OpenAI carries `Writer: gpt-6 (openai)`. Credit other
   contributors on their commits.
2. Request a full review from an agent whose provider contributed none of the
   change. A second client using the same provider is ineligible. A reviewer
   who contributes an edit becomes a writer.
3. Answer each objection. On a public repository, keep any unfixed security
   finding private. Ask each objecting reviewer to clear the latest commit.
   Another reviewer cannot withdraw that objection.
4. Check the result on the current head. A push, including a sync with `main`,
   needs a fresh review on the resulting commit. The branch must still be
   current and pass the other [branch controls](BRANCHING.md#6-control-register).

## How to interpret the result

| Result | Next step |
| --- | --- |
| No status | Drafts normally have no new result. For a ready pull request, check the publisher and whether it has processed the current commit. |
| Pending | Obtain an eligible review that covers the current head. |
| Failure | Read the status description. Check attribution, branch origin, outstanding objections and the commit reviewed. Ask the maintainer to resolve uncertain authorship. |
| Success | Verify the expected publisher and the other required checks, then leave the merge decision to the maintainer. |

The coordinator combines the opener’s identity, writer declarations, commit
authors and coauthor credits. It checks the reviewer’s bot identity, provider,
review format and commit against GitHub. A human approval cannot supply a
different provider’s verdict. A formal request for changes by the owner also
blocks the result.

An outside branch requires the maintainer to establish authorship. Preserve
the original credits when moving work to an internal branch. A change of branch
alone provides no evidence of who wrote it. Incomplete or contradictory evidence
must be resolved before relying on the result.

## Who publishes the status

The coordinator reads GitHub metadata and publishes a commit status from the
dedicated App. Its installation here covers LoonInspect only. It has metadata
read access and commit status read and write access. It does not run pull
request code or merge a change. The author and reviewer Apps cannot substitute
their own status for the required source.
