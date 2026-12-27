# Conflict audit and decision guide

[中文](AUDIT_GUIDE.md) · [English](AUDIT_GUIDE.en.md) · [Back to README](../README.md)

This guide covers team usage: checking a draft before review, seeing what changed this time after publication, comparing the original documents side by side and recording decisions, and permissions and backup. For installation see [GETTING_STARTED.en.md](GETTING_STARTED.en.md), for configuration see [CONFIGURATION.en.md](CONFIGURATION.en.md), and for the corresponding MCP tools see [INTEGRATIONS.en.md](INTEGRATIONS.en.md).

<a id="跨文档冲突审计与决策演进"></a>

## Audit model

| Concept | Meaning |
| --- | --- |
| Conflict line | A line of text in the wiki containing `CONFLICT:`, with path, line number, and source. `count` and `items` are the raw conflict lines. |
| Issue | Deduplicated conflicts. New-style issues are merged by "entity, field, scope"; each claim's quote must appear verbatim in the source document, and values are normalized by unit and comparison operator. `issues` and `issue_count` refer to issues. |
| Release changes | Classification relative to the previous version: New in this release, Evidence changed, Came back, Resolved, Not detected in this release. `summary` and `conflict_delta` refer to it. |
| Baseline | The first publication establishes the baseline; existing issues are recorded as "Baseline" and do not count as "New in this release". |
| Decision | The team's decision, recorded separately from "whether the source documents are unified". Saving a decision does not modify the original documents. |

For design details see [跨文档冲突审计与决策演进方案](跨文档冲突审计与决策演进方案.md).

## Before review, check a draft

From "Conflicts & risks", click "Audit a new document", then paste text or choose a Markdown or TXT file. The draft is segmented in memory and **never enters the real corpus, the wiki, or the build trail**. After the check you can copy review comments that include file names and line numbers.

| Action | When to use | How the data is handled |
| --- | --- | --- |
| Try the sample draft | First-time experience | Replays a fixed report for a built-in sample's own draft and reads that sample's sources. The English interface starts from the reading-notes sample; the engineering sample (in Chinese) has its own button beside it. |
| Retrieve evidence only | Judge the differences yourself | Searches the published knowledge base and returns candidate source passages; no model is called. |
| Live check | Review your own draft | Sends the passages under review and the candidate evidence to the configured Q&A model; a single check issues at most one judgment request. |

Put each rule on its own line. Input is capped at 30,000 characters; the check covers the first 12 non-heading passages, at most 600 characters each. **Verify the "Unjudged" count in the report**. Overlong passages, insufficient evidence, or an unavailable model all affect coverage. Finding no conflict does not prove the full text is consistent. If the model errors, the original text is not echoed back (the provider's exception message may carry draft content), and the report falls back to "Retrieve evidence only".

![A sample check report on the reading-notes sample. The draft on the left plans practice seven days a week; the book on the right asks for six. Below are listed the length-of-session dispute, already open between the book and its review, and the shape of a session that matches the book.](../assets/readme/diff-audit.en.png)

The image above is the fixed replay of the reading-notes sample: the draft plans **15 minutes a day, seven days a week**, while line 10 of *The Starlit Practice* asks for six, and running the draft through the check puts the two statements side by side. Taking **one 45-minute session a week** as the review's advice brings a third value into a dispute that is already open between the book's 15 minutes a day and the review's 60 minutes a week; the three-part session matches the book. Click any line to view the corresponding source evidence. The engineering sample replays the same way from **Try the engineering sample**: a PRD against design and review documents, in Chinese.

## After publication, see only what changed this time

The first publication establishes the baseline. Afterwards you can click the change numbers in the build report to return to the list for that version, or combine filters on entity type, source document, and handling status in the conflict center.

| Release change | How to read it |
| --- | --- |
| New in this release | Issues that had not appeared as of the previous publication |
| Evidence changed | The claims of the same issue have changed, or a rollback means it needs to be re-verified |
| Came back | A dispute that had previously disappeared shows up again, or is brought back by a rollback |
| Resolved | The conflict line is gone and every source clearly gives the same config key with a consistent value |
| Not detected in this release | The conflict line is gone, but the evidence is not enough to confirm the source documents are unified. You can manually link an old record while handling a new issue |

"Not detected in this release" does not claim "both sides agree": model misses, deleted sources, or only one side remaining all land here. After old-style free text is rewritten it may be recognized as a new issue; the system does not inherit old decisions based on similarity alone.

![The conflict center with its filters by release change, entity type, source document and handling status. One decided issue is folded away under "Show 1 decided issue"; the built-in sample has only the initial baseline, so every release-change count is 0.](../assets/readme/conflicts-list.en.png)

## Compare the original documents side by side and record the team's decision

The PRD requires an order to stay unpaid for **30 minutes** before closure; the technical design's `order.close_timeout_sec=900` equals **15 minutes**. Both sides can be searched and scrolled independently. The page marks exact quotes, value matches, or approximate keyword matches, making it easy to re-check. With more than two sources you can switch the comparison target.

![The order-closing timeout compared. Line 9 of the PRD on the left says 30 minutes; line 15 of the technical design on the right configures 900 seconds.](../assets/readme/conflict-review.en.png)

**"Decided" records the team's decision; "Resolved" records whether the source documents are unified.** In this example the team decides to go with 30 minutes, but the technical design still says 900 seconds. Saving the decision collapses the issue; the original documents stay as they are.

- **Open → Acknowledged**, recording who has taken over and which questions need verification.
- **Save decision**, adopting one side or a custom conclusion, filling in the rationale, and optionally adding the scope it applies to. You can decide directly, or reopen or update a decision.
- **Link an old issue**: when handling a new issue related to "Not detected in this release", you can point it to an old record; only the link is recorded, and the old conclusion is not carried over.
- **View decision evolution**, tracing release changes, who decided, the rationale, and the evidence at the time, in chronological order.

![An issue after a decision was saved: “Handle issue · Decided” with the decision form, and the Decision history below it, where the entry records when the demo user decided to follow the PRD (30 minutes) and on what grounds.](../assets/readme/decision-history.en.png)

The decider comes from the token: the name bound to the token, "Local maintainer" when no token is set, or "Demo user" in the sample; the client cannot specify one itself. If the knowledge base or the evidence changed while you were filling in the form, saving returns 409; refresh and re-check. Issues with incomplete evidence, or issues that merge several claims, cannot be marked as decided directly.

## The next question picks up the decision

No rebuild is needed after saving. You can ask directly 「未支付订单现在多久关单？技术方案同步了吗？」 ("How long before an unpaid order is closed now? Has the design doc been updated?"). The Q&A reads a read-only copy annotated with the currently effective decisions. Following the example above, the answer should first state that the review decided to adopt 30 minutes, then point out that the technical design still says 15 minutes, and list the rationale and citations.

When evidence changes, a conflict reappears, or a version is rolled back, old conclusions remain in the timeline, awaiting re-review. Deployments that use a custom Prompt should sync the [conflict evidence rules](../prompts/steering.md) and the [Q&A rules](../prompts/qa_system.md).

## Decision permissions and backup

- When you access directly from the local machine over a loopback address, you can submit real decisions without configuring a token. For team deployments, set a JSON object in the server process environment variable `KW_AUDIT_TOKENS`, with maintainer names as keys and each person's own random token as the value. Afterwards, enter your token in the decision form.
- The token only protects decision writes. Protect the remaining web admin endpoints with HTTPS and a controlled reverse proxy. Docker Compose passes this environment variable through and still starts the sample by default. When using the real knowledge base, switch the start command following the comments in [Compose configuration](../docker-compose.yml). The default-mounted `config.yaml` is read-only.
- Decisions in the built-in sample are kept only within the current browser session and the server process, at most 128 sessions with 200 records each; the sample does not deliver notifications externally.
- When backing up the real knowledge base, back up `workspace/audit/decisions.sqlite3` (handling records), `workspace/audit/revisions/` (version index) together with the wiki and the corpus snapshot. Availability of historical source text depends on `runs_retention`. Prompts you have overridden are in `workspace/prompts` and are not restored by a Git rollback.

<details>
<summary>Maintainer tokens and the interface boundary</summary>

`KW_ADMIN_TOKEN` protects maintainer operations: model settings, configuration read and write, Prompt saving, and channel and notification management. The decision token cannot be used for these operations, and the maintainer token does not correspond to any decider.

Beyond the decision token and the maintainer token, endpoints for browsing, Q&A, building, syncing, document upload, and rollback have no authentication in the code. For a shared deployment, put them behind a reverse proxy with access control as well.

</details>

<details>
<summary>HTTP endpoints and compatibility</summary>

| Endpoint | Purpose |
| --- | --- |
| `GET /api/wiki/conflicts` | `issues` and `issue_count` are the deduplicated issues; `summary` and `conflict_delta` are the release changes. The raw lines remain in `count` and `items`; append `?revision=git:<commit>` to view a historical version. |
| `POST /api/audits/preview` | Passing `{"text":"未支付订单 20 分钟后自动关单","retrieve_only":true}` retrieves evidence only; `replay: true` replays the sample. |
| `GET /api/demo/{sample}/audits/replay` | The fixed replay of a sample's own draft (`engineering` or `reading`), its quotes read from that sample's documents; available whichever knowledge base the service runs. |
| `POST /api/wiki/conflicts/{issue_id}/events` | Submits the handling status, conclusion, and rationale. The server validates `revision`, `evidence_hash`, and `seq`; a concurrent conflict returns 409. |
| `GET /api/wiki/rules/{issue_id}` | Looks up a rule as the team settled it, optionally with `?scope=<scope>`: the decision in force, whether it covers that scope, what waits to be reviewed, where the evidence is, and the version `snapshot`. Calls no model. |

MCP's `list_conflicts` returns the same set of issues, release changes, and decision history; `read_wiki_page` includes that page's conflicts, status, and the decision in force on each issue; `get_rule_context` is the counterpart of `/api/wiki/rules/{issue_id}` above (the three-call recipe is in the [integration guide](INTEGRATIONS.en.md#7-用-mcp-接入)); answers from `ask_question` / `get_answer` carry `decision_version`, `verification_status`, and the same `snapshot`.

</details>
