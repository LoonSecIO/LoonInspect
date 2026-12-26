# Independent review for agent-authored pull requests

**Proposal for discussion, 2026-12-26.** Start with a report on each agent-authored pull request. Requiring that report to pass would be a separate change to the [branch controls](BRANCHING.md#6-control-register). Human review and the maintainer’s merge decision stay in place.

## What counts as independent?

A reviewer must be a different agent and use a different inference service from **every** agent that contributed to the change. The reviewer reads the full diff and leaves edits to the authors. A reviewer who contributes a fix becomes an author for the next round.

| Author | Reviewer | Result under this proposal |
| --- | --- | --- |
| Claude Code using Anthropic | Codex using OpenAI | Eligible |
| Codex using OpenAI | Antigravity using Google Gemini | Eligible |
| Claude Code using Anthropic | Antigravity using the same Anthropic service | Ineligible |
| Qwen served on local hardware | A different agent using the same Qwen model served by Hugging Face | Eligible if both services are verified |
| Two agents on separate machines using the same inference server | Either agent | Ineligible |

Record the model family separately. Downloading a model from a catalog and running it locally counts as local inference. For a gateway or a fallback, use the service that actually answered. If the route cannot be verified, leave the result unresolved. A bot name, commit trailer or pull request description cannot prove that route.

## Keep authorship and review separate

1. The author publishes a branch. The author’s GitHub App opens the pull request. The identity that pushed the branch, the Git commit author and the pull request opener can differ.
2. A trusted coordinator records the repository ID, pull request number, base and head commit IDs, contributing agents and the services observed by their launchers. It assigns an eligible reviewer.
3. The reviewer’s App submits a review for that head. Record the review ID, the reviewer’s numeric bot ID, the reviewed base, the observed service and a verdict. A public comment can carry an advisory verdict without approving a merge.
4. A separate coordinator App verifies the records, the review’s identity and commit, and the current base and head. Only this App publishes the proposed `independent-provider-review` check. Neither the author nor the reviewer can certify its own independence.

An eligible review with no blockers can pass only if all evidence matches and no blocking finding remains unresolved. Recheck on every push, base change, dismissed review or replacement verdict. A changed commit pair needs a fresh review. A missing record, unavailable coordinator or conflicting verdict must never produce a passing result. A maintainer classifies human-only work explicitly so missing agent metadata cannot silently exempt a change.

## Trial and enforcement

First compare the reports with human decisions. Exercise a valid review, two clients on the same service, a mixed-provider change, an unknown fallback, a copied bot comment, a dismissed review and a push after a clear verdict. Check that a stale success cannot survive a base update. Keep the existing requirement to bring the branch up to date with `main`.

Before making the check mandatory, resolve how to verify the serving route for each client. Test outages and recovery. If two open pull requests can share a head commit, require the coordinator to withhold success unless every applicable pull request for that commit qualifies. GitHub checks attach to commits.

After maintainer approval, propose the check and its expected App ID in [the versioned main ruleset](../.github/rulesets/main.json). Review that change separately, apply it through the repository’s [configuration process](../.github/scripts/apply-repo-config.sh) and compare the live rule with the reviewed definition. Keep all existing checks. Roll back the added requirement through the same process if necessary.

An Actions workflow could notify the coordinator and display results. Keep signing keys outside pull request jobs. Evaluate policy from trusted configuration and never execute pull request code in a job with permission to publish the verdict.

See GitHub’s [installation identity](https://docs.github.com/en/apps/creating-github-apps/authenticating-with-a-github-app/authenticating-as-a-github-app-installation), [check run API](https://docs.github.com/en/rest/checks/runs#create-a-check-run) and [required status check source](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/available-rules-for-rulesets#require-status-checks-to-pass-before-merging) documentation.
