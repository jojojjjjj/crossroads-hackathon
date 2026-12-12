# Explore a research question

Use this workflow in the current research chat. Start from the user's words, paper titles or URLs, methods, findings, evidence, or other known nodes. State the closest useful question in a sentence and answer within that scope. With several entries, explain the common question and any differences that affect the comparison. Ask for clarification when choosing the wrong interpretation would change the research.

## Take material from the selected library

Use the user's selected release ZIP or installed directory with `--pack`. Otherwise `explore fetch` uses the repository's `crossroads-cross-disciplinary-0.3.1.zip`. Carry the pack selection and personal workspace through follow-ups. If the selected view is unavailable, state the failure and ask which available view to use when the choice changes the answer.

Run the examples from the checkout that owns this skill. Set `py` to its Python environment or the host's existing environment. Use the user's personal research directory for `personal`, and a temporary directory for intermediate JSON. The examples use `jq` to read and assemble JSON.

~~~sh
py="$PWD/.venv/bin/python"
run="$PWD/research-transfer/scripts/run.py"
personal="$PWD/workspace/my-research"
scratch=$(mktemp -d)

cat > "$scratch/request.json" <<'JSON'
{
  "schema_version": 1,
  "question": "影像迭代重建中，数据一致性这一步有哪些做法？",
  "entries": [],
  "query_terms": ["iterative reconstruction", "data consistency", "inverse problems"],
  "constraints": [],
  "limit": 8
}
JSON

"$py" -B "$run" --workspace "$personal" \
  explore fetch --request "$scratch/request.json" > "$scratch/material.json"
~~~

Put each supplied title, URL, alias, or stable ID in `entries` as `{"kind":"text","text":"USER ENTRY"}`. For a known typed node, use a ref such as `{"kind":"ref","ref":{"kind":"Finding","id":"archive:MATH-0034#finding:exact-frame-distortion"}}`. An already bound ref can include its `view_id`. Preserve the user's question and constraints, and expand recall with operation names, translations and synonyms in `query_terms`. A URL entry is matched against the local catalog.

For an explicit selection, set `pack` to the chosen ZIP or installed directory and run `"$py" -B "$run" --pack "$pack" --workspace "$personal" explore fetch --request "$scratch/request.json"`. Use Relate on PATH, `RELATE_BIN`, or the global `--relate` option to enable graph lookup. If a user selects an authoring workspace for draft leads, pass `--draft-workspace` to `fetch` and retain their review status.

Read `view.version`, `view.id`, cutoff and coverage with `resolved`, `retrieval` and `issues`. Use both content and relationship results. Lead with the useful differences between approaches, their conditions and costs, and the representative sources that support them. Cite source URLs and locators for paper claims. Keep catalog, draft and truncated results at their recorded scope. Follow [compare research routes](explore-routes.md) for evidence rules and the version 1 `Synthesis` JSON.

## Record progress and handle a short follow-up

Use the fetched material and the host-written `synthesis.json` to start and record the exploration. `check` is a read-only binding check for a draft answer. `session apply` validates the synthesis before committing progress. The host still checks that each source supports the wording.

~~~sh
"$py" -B "$run" explore check --material "$scratch/material.json" --synthesis "$scratch/synthesis.json"
"$py" -B "$run" --workspace "$personal" explore session init \
  --material "$scratch/material.json" --locale zh \
  --question "$(jq -r '.request.question' "$scratch/material.json")" \
  --scope "$(jq -r '.scope' "$scratch/synthesis.json")" > "$scratch/session.json"
sid=$(jq -r '.session_id' "$scratch/session.json")
rev=$(jq -r '.revision' "$scratch/session.json")

jq -n --argjson rev "$rev" --slurpfile synthesis "$scratch/synthesis.json" \
  '{event_id:"first-progress",expected_revision:$rev,kind:"record_progress",payload:{synthesis:$synthesis[0]}}' \
  > "$scratch/event.json"
"$py" -B "$run" --workspace "$personal" explore session apply "$sid" \
  --event "$scratch/event.json" --material "$scratch/material.json" > "$scratch/receipt.json"
"$py" -B "$run" --workspace "$personal" explore session get "$sid" > "$scratch/session.json"
~~~

Use `zh` or `en` for the user-facing language. Give the user the library version and session ID with the answer and retain the workspace and pack selection for resuming. Use `session get` with the same ID and workspace in another chat. Read the active center, its saved synthesis, gaps and route order. The current library version is in `views[active_view_id].version`. Each center and source reference retains its view binding.

“What is different about the second route?” refers to the active center's `displayed_route_ids`. Locate that ID in its latest or earlier `Synthesis` and answer the specific question using the saved evidence. When more evidence is needed, run a narrow `fetch` with the relevant refs or terms and `expected_view_id` set to the active view. Record substantive additions using `record_progress`, the same center question and stable route IDs. Set `payload.selected_route_id` when the user refers to a previously displayed route. Keep the display order when only explaining an existing item.

If a follow-up needs an external source, [look up the saved decision first](#follow-the-users-scope-for-external-sources).

## Enter a branch or return

Offer a new question as a branch in `Synthesis.branches` and wait for the user to choose it. Each update uses the latest `revision` as `expected_revision` and an `event_id` unique within this session. Save the selected branch ID in `branch_id`, and refresh `rev` after intervening updates.

~~~sh
rev=$(jq -r '.revision' "$scratch/session.json")
jq -n --argjson rev "$rev" --arg branch "$branch_id" \
  '{event_id:"enter-1",expected_revision:$rev,kind:"enter_branch",payload:{branch_id:$branch}}' \
  > "$scratch/event.json"
"$py" -B "$run" --workspace "$personal" explore session apply "$sid" \
  --event "$scratch/event.json" > "$scratch/receipt.json"

rev=$(jq -r '.revision' "$scratch/receipt.json")
jq -n --argjson rev "$rev" \
  '{event_id:"return-1",expected_revision:$rev,kind:"return",payload:{reason:"User returned to the earlier question"}}' \
  > "$scratch/event.json"
"$py" -B "$run" --workspace "$personal" explore session apply "$sid" --event "$scratch/event.json"
~~~

Use the first command sequence only when the user enters a branch and the second when they return. Read the restored center with `session get` and continue from its recorded scope. Replay an interrupted write with the same event ID and unchanged inputs. If a different write advanced the revision, read the session and reassess the event before submitting against the current revision.

When `fetch` reports `view_changed`, identify the saved and newly fetched versions and the affected sources. If the user selects the new library, re-fetch the relevant stable IDs under that view. Use an `adopt_view` event with the same envelope, a payload such as `{"reason":"User selected the updated release"}` and the new material.

~~~sh
"$py" -B "$run" --workspace "$personal" explore session apply "$sid" \
  --event "$scratch/event.json" --material "$scratch/material.json"
~~~

Read the returned bindings and the center's review markers before citing affected conclusions. The session and report retain the older source versions.

## Follow the user's scope for external sources

### Reuse the active center's saved decision first

1. **Read the current session before choosing a scope or running a network tool.** Save the output of `explore session get "$sid"` with the same workspace to `session.json`. Inspect `online_decisions` for `active_center_id` and consider the user's latest instructions, including any refusal or restriction.
2. **Match the existing purpose and allowed URLs.** A narrower question within the same purpose uses the saved decision. For example, approval to check an experiment's CPU and network setup in a named PDF covers a follow-up about its network adapter or driver in that PDF. A different research question or a source outside the allowed URLs needs a decision covering that scope, even if the same PDF is relevant.
3. **Use the saved scope verbatim.** Copy that decision's `scope` into `scope.json`, including the original purpose and full URL list. Use `--online-scope` to confirm the latest exact decision for that center and scope. A lookup with a newly worded purpose can return `null` even when the saved scope covers the follow-up. Start from the saved decisions and honor an applicable refusal.

~~~sh
"$py" -B "$run" --workspace "$personal" explore session get "$sid" \
  --online-scope "$scratch/scope.json" > "$scratch/session.json"
~~~

For a covered follow-up, use the original approval and record the new work with `record_progress`. Reuse a previously downloaded or checked copy of the approved source when its version and provenance match. Access the approved URL again only if more material is needed. For new source observations, pass the saved scope as `payload.online_scope` and give `external_sources` entries with `url`, `retrieved_at` (with a timezone), `version` and reading `status`. Keep the original retrieval time when using the same retrieved copy. The session binds these observations to the original permission `turn_id` as `decision_turn_id`. Attribute the external material in the answer. Use B if the user requests that material enter the reviewed library.

### Record a new user decision when needed

When a supplement falls outside saved authority, give the local answer and identify the evidence gap. Ask for permission for the specific purpose and sources. An explicit request to search online or read a named source grants its stated scope. A URL supplied on its own is a local lookup. Honor a refusal by staying within the local material.

Use `set_online_access` only when the user makes a new grant, refuses, or changes a previous decision. Save the decided scope in `scope.json` as a purpose string or an object with `purpose` and any restricted `urls`. Set `decision` to `granted` or `declined` and `turn_id` to the user turn that actually made that decision. Set `event_id` to a unique ID for the decision.

~~~sh
rev=$(jq -r '.revision' "$scratch/session.json")
jq -n --argjson rev "$rev" --arg id "$event_id" --arg turn "$turn_id" \
  --arg decision "$decision" --slurpfile scope "$scratch/scope.json" \
  '{event_id:$id,expected_revision:$rev,kind:"set_online_access",
    payload:{decision:$decision,scope:$scope[0],turn_id:$turn}}' > "$scratch/event.json"
"$py" -B "$run" --workspace "$personal" explore session apply "$sid" --event "$scratch/event.json"
~~~

## Write a report when requested

Run `report` on the saved exploration only when the user asks to organize it. Show the Markdown file and the library versions used. The report includes explored material, source locations and gaps, and marks branches still proposed.

~~~sh
"$py" -B "$run" --workspace "$personal" explore session get "$sid" > "$scratch/session.json"
rev=$(jq -r '.revision' "$scratch/session.json")
"$py" -B "$run" --workspace "$personal" explore report "$sid" \
  --expected-revision "$rev" --event-id "report-1"
"$py" -B "$run" --workspace "$personal" explore artifacts --session "$sid"
~~~

Resolve `artifact.path` relative to `personal`. The index retains view IDs, stable nodes and sources for display. `check`, `session`, `report` and `artifacts` work from saved material or session state. Use a fresh `fetch` to query a release.

If the user moves from comparison to a new cross-direction proposal, carry the session ID, current center and view, refs, question and constraints into [the transfer workflow](c-transfer.md).
