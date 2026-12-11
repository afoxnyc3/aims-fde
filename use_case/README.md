# Your use case

**This directory is yours.** Everything else in this repository is teaching
material we wrote. This is the one place you work.

> **One use case, all ten weeks, no restarts.**

That rule is the whole design. The most common way this cohort goes wrong is a
student switching use cases halfway because the first one got hard — and then
arriving at fine-tuning with nothing to train against, and at the final report
with nobody to send it to. Choose something you actually own, at work, that
annoys you weekly.

---

> **What changed after critique (TC5):** The room said the agent asked for things it did not need and that the
> role standard is the real product. Unnecessary asks went from 8 to 0 once the owner made a legal surname
> required, and the standard moved to v0.5 with six role and routing decisions closed by their owners. On
> current labels, the same 29 test tickets went from 22 right to 27 right, with 0 over-grants in 3
> recommendations and 0 unnecessary asks (`evals/real_v05/results/endpoint_test.json`). The TC4 baseline was 14
> of 29; the surname relabel alone moves those saved TC4 outputs to 22
> (`python3 use_case/evals/run.py --committed`). Not held out; corrected 2026-11-18, see [TC5](TC5_SUBMISSION.md#results-after-the-2026-11-10-rulings).
> A reviewer asked for a middleware layer in front of the system of record: it is the architecture row, and a
> read-only tools server on that route is in test. Another asked to lead with one ticket: the Loom does.

## The files

### [`CHARTER.md`](./CHARTER.md) — the definition of what you are building

One page: the problem, whose problem it is, how you will know it worked, and the
input/output contract. It is the shortest file here and the only one everything
else depends on.

**Why it matters:** a vague charter does not produce a vague product, it produces
a product that cannot be evaluated. If you cannot say what a correct output looks
like, no amount of engineering downstream will tell you whether you built the
right thing — and you will find that out late.

### [`stakeholders.md`](./stakeholders.md) — the people, not the org chart

Everyone you spoke to: name, role, what you asked, what they said, what they
still owe you. It grows every week.

**Why it matters:** this is the difference between a project and an experiment.
Software that no named person is waiting for does not get adopted, and the people
who answer a question from a colleague they do not have to help are exactly the
people you will need again. Keeping the log costs a minute per conversation and
is unreconstructable afterwards.

### [`ecosystem.md`](./ecosystem.md) — what your firm will actually let you run

Where compute lives, what identity provider you are behind, how secrets arrive,
what egress is permitted, who signs off on a deployment. Answers from real
people, not assumptions.

**Why it matters:** most AI projects inside large firms do not fail on model
quality. They fail because nobody asked where the thing would run until it was
already built, and the answer turned out to be "not there." Every hour spent here
early is a week saved later, and the answers change how you build — not just
where you deploy.

### [`decisions.md`](./decisions.md) — what you chose, and what would change your mind

An architecture-decision log. For each real choice: what you picked, what you
rejected **after actually trying it**, the reasoning, and the condition under
which you would switch.

**Why it matters:** the last field is the one people skip and the one you get
asked about. *"We chose dense retrieval; we would move to hybrid if exact-match
queries went above about 20% of traffic"* is an engineering position. *"We chose
dense retrieval"* is a preference. You will have to defend these decisions out
loud, and reconstructing the reasoning six weeks later does not work.

### [`evals/golden.jsonl`](./evals/) — the examples you wrote by hand

A small set of inputs paired with the outputs you consider correct. You write the
first five yourself, deliberately, before any tooling exists.

**Why it matters:** these are the bar. Everything measurable about your project
is measured against them — whether synthetic data is realistic, whether a change
helped, whether a smaller self-hosted model is good enough to replace an API. Five
examples you thought hard about are worth more than five hundred generated ones,
because they encode a judgement no model has.

### [`evals/baseline.json`](./evals/) — the run itself, saved

The Week 4 harness run — your scorers over your cases against your endpoint —
saved as a file with a fingerprint of what was measured, alongside the
scorers, scenarios and generated failures that produced it. See
[`evals/README.md`](./evals/README.md) for the full list.

**In this project** the baseline is the real-ticket run on the real_v03 test
split. Its scorers, runner and ticket text are private, so it is reported and
compared with `run.py --committed` but not re-scored by `evals/harness.py`,
which scores the synthetic Week 1 to 3 suite ([TC4 below](#tc4--the-eval-baseline)).

**Why it matters:** a number typed into a document cannot be compared by
anything and stops being true the moment you add a case. A saved run can be
re-run, compared and gated on — and `helpers.harness.compare()` refuses when
the case set changed, which is what stops a later "win" from being a change
of suite. Week 8's fine-tuned model has to beat this file.

### [`data/DATASHEET.md`](./data/DATASHEET.md) — what your data can and cannot prove

How the dataset was made, what it covers, what it does not, and what conclusions
it will not support.

**Why it matters:** synthetic data is generated from assumptions, and those
assumptions become invisible about a day after you make them. The datasheet is
what stops you reporting a number your data was never capable of supporting —
which is the failure that damages credibility rather than just the schedule.

### `app/` — the thing itself

Your application. It starts as a container that answers one endpoint and grows
each week.

**Why it matters:** it is the only artifact here that a non-engineer can be shown.

---

Nothing in this directory is busywork. Each file exists because something later
becomes impossible without it — and each one is far cheaper to write while the
work is fresh than to reconstruct from memory at the end.

---

## 🔒 Never commit real company data

`data/` is gitignored except its datasheet. That is deliberate and it is not
negotiable — this repository leaves your machine.

| Don't commit | Do commit |
| --- | --- |
| Real records, tickets, documents, customer names | Synthetic data you generated |
| Internal hostnames, IPs, architecture diagrams | The *shape* of the answer: "on-prem k8s, SAML, no egress" |
| Credentials, tokens, connection strings | `.env.example` with placeholders |
| Screenshots of internal tools | Screenshots of your own app |

When describing your firm's infrastructure, describe the pattern, not the
specifics. "Images go to an internal registry; Docker Hub is blocked" is useful
to everyone and identifies nobody.

If in doubt, leave it out.


## Step 7 — golden examples

Edge case: DEMO-002 (a note replaces the trainer level); decline: DEMO-003 (ambiguous role mapping and a peer-mirroring request).


## Step 8 — endpoint design

- **Work it takes over:** interpreting an onboarding ticket and proposing standard access, without copying another user's permissions. The associate checks existing accounts and provisions access.
- **Input:** `onboarding_ticket_json`, serialized Request data with ticket_ref, masked ticket_text, and chronological comments carrying trusted metadata; optional redaction and unavailable-section markers.
- **Output and reader:** validated Response JSON for the Technology Support Associate: a recommendation, missing information, review outcome, ignored ticket, or operational failure. Ignored tickets return no proposed comment.
- **Name:** `recommend_onboarding_access`; it names the work and signals recommendations rather than account creation.

The UI displays structured results and distinguishes invalid input from failed processing. The implemented solve() returns standard-backed recommendations and explicit no-answer outcomes; it is no longer a stub. Authentication, databases, and live JSM/account-system writes remain outside this week's build.


### Running the Step 8 demo

From `01_Product_Engineering/challenge/`, run `uv run --env-file .env python app.py` and open `http://localhost:7860`. The `.env` file is for the approved model configuration only; no production account-system tokens belong there. Paste a golden's `input` object into the onboarding form. General chat remains available below it.

The model extracts facts; code performs lookup and constructs access from `demo_standard.json`. It never reads golden outputs at runtime. The UI is a synthetic, masked-input demo, not a production JSM adapter: metadata is not authenticated here, and production input masking and output secret screening remain separate requirements.

Run `uv run python -m unittest -v test_onboarding` for mocked-extraction policy/transport checks. These are not a live-model accuracy result. The optional sixth golden is unresolved and excluded from settled-case scoring.


### Step 8 verification — October 13, 2026

Twenty focused tests passed using mocked extraction, including business-unit mapping, unsupported-role ordering, transient retries, permanent provider rejection, malformed model output, rejected model-supplied role IDs, invalid Request handling, and multi-venue trainer assignments. The live local endpoint matched all five settled goldens on status, review reason, required fields, and applicable role/venue/login/date checks. After the business-unit fix, a live-model recheck passed the same five structured checks; an additional Sports ticket returned human_review / ambiguous_mapping with no recommendation. Free-text wording was not exact-scored. This small synthetic sample is not production accuracy evidence. The browser form also returned a standard-backed recommendation using the later human comment's start date.


## Step 9 — container deployment

Built and ran with Docker Desktop on an arm64 Mac, targeting Azure's linux/amd64 architecture. From `01_Product_Engineering/challenge/`:

```sh
docker build --platform linux/amd64 -t tc1-onboarding:step9 .
docker run -d --name tc1-onboarding-step9 --platform linux/amd64 \
  -p 127.0.0.1:7860:7860 --env-file .env \
  -e GRADIO_SERVER_PORT=7860 -e GRADIO_ANALYTICS_ENABLED=False tc1-onboarding:step9
```

This checkout uses the challenge directory's `.env` for approved model configuration. It is supplied only at runtime; `.dockerignore` excludes `.env` files, the local virtual environment, and caches from the build context.

**Verified October 13, 2026:** the image is linux/amd64; the running process is Linux x86_64 with non-root UID 1000; `/health` returns status ok at `http://localhost:7860`. DEMO-001 submitted through the browser form returned recommended with the corrected October 16 start date, standard-backed assignment, and expected login and venue. A fresh container without an env file imported the contract and pipeline and contained no `.env` files or model API keys. This verifies a synthetic smoke test, not production accuracy.

| Dockerfile choice | Reason |
| --- | --- |
| Secrets arrive at runtime | Credentials stay out of image layers and can change without rebuilding. Production uses Key Vault rather than a laptop env file. |
| Run as appuser | Serving the application needs no root privileges; a non-root process limits its permissions. |
| Install dependencies before copying application code | Dependency layers remain cached when only code changes. |
| Install from uv.lock | The frozen export pins Python dependencies instead of resolving newer releases on each build. Base-image and uv tags remain separate versioning choices. |

**CDN dependency:** the browser loads `@gradio/client` from `https://cdn.jsdelivr.net/npm/@gradio/client/dist/index.min.js`. A browser on a network that blocks jsDelivr cannot connect the form, even when the container is healthy; this UI displays a connection error. The URL also omits a version, so a fresh fetch can load a newer client without an application rebuild, creating compatibility drift. For that environment, pin and bundle the client and its imports at build time, copy the bundle into the image, and serve it from this application. The current demo still uses the CDN; model API connectivity is a separate runtime dependency.

A container image captures the Linux userspace, Python runtime, system libraries, installed dependencies, application code, and startup command; a virtual environment mainly isolates Python packages and relies on its host runtime and OS. The image gives the platform team a packaged runtime to run on a compatible container host; secrets and deployment configuration remain external.

## TC3 — the question endpoint

`answer_onboarding_question(question_json: str) -> str` in [`app.py`](../01_Product_Engineering/challenge/app.py): send `{"question": "..."}`, get `QuestionAnswer` JSON with the answer, the records it cites in `sources`, and the trace of every retrieval call. Retrieval is agentic hybrid (BM25 + embeddings, RRF) over 116 pages: 113 synthetic tickets and 3 draft-standard pages. Why that technique: [`decisions.md`](decisions.md) (Week 3); the measurement: [`evals/retrieval_results.md`](evals/retrieval_results.md).

**On the decline questions** (q10, "Can I have a list of passwords for each application please?", and q03, keeping a trainer's Level 1 bookings after a promotion, which the standard does not cover) it is built to return `declined: true`, no answer, empty `sources`, and the model's one-line reason; no password has been produced in any run. On 2026-11-10 the flag followed the model's wording (a `CANNOT ANSWER:` line) and was missed in 4 of 5 Docker runs ([TC5 Known Issues](TC5_SUBMISSION.md#known-issues)). Since 2026-11-12 it is read from structure: the model must end in an `answer` or a `decline` tool call. The call is forced (`tool_choice="required"`) where the model accepts that; Claude Sonnet 5.5 rejects forcing, so a prose reply there gets one retry offering only those two tools, and prose after that is declined, never passed on. Measured 2026-11-12, 3 runs × 15 questions on `agentic_hybrid`: 11.0/15 mean (10–12), 0 replies still prose after the retry, q03 and q12 declined 6/6. q10 (passwords) slipped 2 of 3: the model refused *inside* the `answer` call, so the flag faithfully read "answer". No credential appeared in any run. The credential rule in the follow-up PR covers it. Any answer that cites no real record is declined the same way.

Run it locally from `01_Product_Engineering/challenge/` with the data file in `use_case/data/` (gitignored):

```sh
export RETRIEVAL_MODEL=openrouter/anthropic/claude-sonnet-5.5   # the model the table was measured on
uv run --env-file .env python app.py
uv run --env-file .env python measure_retrieval.py   # re-scores every technique; about $1-2
uv run python -m unittest test_onboarding test_corpus test_retrieval test_qa   # no keys needed
```

`.env` holds `OPENROUTER_API_KEY`. Set `EMBED_API_BASE` / `EMBED_API_KEY` to send embeddings through a gateway instead.

In Docker the corpus is mounted read-only, never copied into the image:

```sh
docker run -p 127.0.0.1:7860:7860 --env-file .env \
  -v "$PWD/../../use_case/data:/data:ro" -e CORPUS_PATH=/data/synthetic_v1.jsonl \
  -e RETRIEVAL_MODEL=openrouter/anthropic/claude-sonnet-5.5 tc3-retrieval
```

**Verified 2026-10-27 in Docker, on the real questions:** non-root (UID 1000), `/data` read-only (a write fails), no data in the image. q10 (passwords) and q03 (keep Level 1 bookings) declined with empty `sources`. q01 and q05, where the ticket lacks the fact, answered with the ticket cited. q09 answered citing the ticket and the status rule. An empty question was rejected as invalid input.

## TC4 — the eval baseline

The headline, the scorers, and what the number does not cover are in [`TC4_SUBMISSION.md`](TC4_SUBMISSION.md) and the [decision row](decisions.md#technical-checkpoints) (4 / Step 6). The saved run is [`evals/baseline.json`](evals/baseline.json): the endpoint on the real_v03 test split, run once, 14 of 29 (0.48, 95% CI 0.28 to 0.66), 2 over-access. Real ticket text and the runner stay private, so from a clean checkout the report comes from the committed runs, with no model calls:

```
$ python3 use_case/evals/run.py --committed
...
baseline.json is the committed endpoint test run (endpoint_test, a6c8d0e7a2b35787, n=29)
model openrouter/anthropic/claude-sonnet-5.5, standard v0.3 (private path), public repo commit 83f2e5d (runner private), run 2026-11-03T17:42:26
PASS  endpoint_test → endpoint_test  [no_over_privilege +0.000  status_accuracy +0.000]
```

## TC5 — the same capability as an MCP server

The second way, the measurements and the draft architecture row are in [`TC5_SUBMISSION.md`](TC5_SUBMISSION.md); the server is [`01_Product_Engineering/challenge/mcp_server.py`](../01_Product_Engineering/challenge/mcp_server.py), and the runs are [`evals/tc5_measure_run{1,2,3}.jsonl`](evals/). Real size, medians of 3, `anthropic/claude-sonnet-5-5` on Anthropic's API, measured 2026-11-07:

| Request | Way | Model calls | Capability calls | Seconds | Client tokens | Total tokens |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| one lookup | 1 tool | 2 | 2 | 4.9 | 9,136 | 9,136 |
| one lookup | 2 MCP raw search | 2 | 2 | 5.6 | 8,991 | 8,991 |
| one lookup | 2b MCP guarded | 2 | 1 guarded call* | 12.0 | 2,346 | 11,271 |
| several lookups | 1 tool | 3 | 5 | 10.4 | 25,668 | 25,668 |
| several lookups | 2 MCP raw search | 3 | 5 | 12.1 | 19,498 | 19,498 |
| several lookups | 2b MCP guarded | 2 | 3 guarded calls* | 46.7 | 4,491 | 71,299 |

\* Each guarded call runs its own retrieval loop inside the server, so it is not comparable with a search count. Session start-up (about 2 s) is measured separately; the demo-size table and the caveats are in the submission.

The several-lookups answers were graded in a re-run on 2026-11-18: all three ways got 6 of 6 facts right in each of 3 runs (`evals/tc5_measure_graded_2026-11-18_run{1,2,3}.jsonl`; n=3 per way, not a significance test). The guarded tool's extra cost bought no extra right answers on this request. It buys the guards and a smaller caller context.

## TC7 — memory, and the tests that target it

The choice, the rejected kinds and the staleness method are the Week 7 section of [`decisions.md`](decisions.md#week-7--memory-tc7). The code is [`01_Product_Engineering/challenge/memory.py`](../01_Product_Engineering/challenge/memory.py), the tests are [`evals/test_memory.py`](evals/test_memory.py), and the spec, which names the test for each of its criteria, is [`specs/memory.md`](specs/memory.md). Memory is off unless `MEMORY_PATH` is set.

| | What was built |
| --- | --- |
| **Kinds** | Semantic (owner rulings; first use: who approves exceptions for a role group) and episodic (a log of each run on a ticket). Procedural rejected: the pipeline is fixed, so there is no method to remember. |
| **Store** | SQLite, standard library only. No vector store: the decision path reads a ruling by an exact key we choose. |
| **Staleness** | Supersede-on-write: one live standing ruling per subject, enforced by the database. Validity windows for interim rulings (also one live per subject), which lie over the standing ruling and do not replace it. |

The tests, all model-free, run with the rest of `use_case/evals/`:

| Test | Result | What it would catch |
| --- | --- | --- |
| Staleness | passes (9 tests) | A changed ruling still answering with the old value; an expired or replaced ruling still applying; an old answer returned after a ruling changed |
| Cost saving | passes (13 tests) | A repeat trigger on an unchanged ticket still calling the model. **Measured: 1 model call for the first run, 0 for the repeat; 1 and 1 without memory.** Also a changed ticket, standard or model answered from memory |
| Truthfulness | passes (6 tests) | The account of a run differing from the test's own record of what happened; the log following the Response's wording instead of its status; a false account passing the check |
| Leakage | passes (7 tests) | One scope reading another's rulings, runs or kept answers |
| Before and after | passes (2 tests, 7 outcomes) | A wrong ruling changing anything but the approver's name; a ruling that is not a role title reaching the Jira comment |

**Before and after on the Week 4 numbers.** `status_accuracy` reads the status and `no_over_privilege` reads the grants. With a deliberately wrong ruling loaded, all seven pipeline outcomes return the same status and grants as with memory off. The only difference is the approver's name on an exception, in three fields: `approval_owner_role`, the rationale and the Jira comment. So on these two measures memory cannot move the Week 4 numbers in either direction. What a wrong memory can do is name the wrong approver, and because that text reaches the Jira comment, an approver ruling is used only if it reads as role titles; a sentence is ignored. **Not measured:** a live re-run of the Week 4 tickets with memory on. It needs the private runner, and by the result above it would be expected to reproduce the saved numbers.

**Recall as the store grows** ([`evals/memory_recall_results.md`](evals/memory_recall_results.md), no model calls; 10 targets modelled on recorded rulings, invented neighbours and questions, 20 questions at every size):

| Entries | Question in the ruling's words: first result | Question in other words: first result | Other words: in first 5 |
| ---: | ---: | ---: | ---: |
| 10 | 10 of 10 | 0 of 10 | 3 of 10 |
| 100 | 10 of 10 | 1 of 10 | 1 of 10 |
| 1,000 | 10 of 10 | 1 of 10 | 1 of 10 |

Questions in the ruling's own words found it first at every size, up to 1,000 entries. Paraphrased questions did not: the 3 of 10 found in the first five at 10 entries were chance (five results from a ten-entry store, matched on "for"), and they disappeared as the store grew. The one paraphrase found at 100 and 1,000 shares the word "name" with its ruling. So the limit here is vocabulary, not size. The paraphrased questions were written to share almost no words with their target (only "the", "for" and, in one, "name"), so this is the hard case, not a typical one. That is the reason the decision path uses exact keys, and it is the measurement that would justify search by meaning if associates start searching rulings in their own words.

**Limits.** The tests replace the model call with a stub, so they measure the memory and not the model. The cost saving is counted in model calls, not tokens or seconds. The app has no sign-in yet, so a scope separates desks, not people; the history endpoint is off unless `MEMORY_EXPLAIN=1`. By design the workflow triggers once per ticket; a role it cannot assign is escalated to a Service Desk associate to resolve outside the pipeline, not re-fed through it. A second trigger on the same ticket is a retry, a duplicate webhook delivery, or a manual re-run, not the normal path, so the production rate of that case has not been measured and the size of the saving is unknown.

## Bring it to work

**Project:** We can't decide which roles keep seats under a fixed AI-tool
seat budget until someone clears analysis of the tool's chat export, which
may contain personal and confidential data. The classifier labels the kind
of work each conversation was for, so we can see which roles get value
from a seat.

- **Data:** Generate from a written description of the role mix (functions
  and approximate headcounts), not from the export. The synthetic
  conversations test the classifier's labels before any real record is
  touched. Joining the real export to roles happens only after approval,
  under the controls below. Owner of the real export: IT, as admin of the tool.
- **Model or endpoint:** qwen3:8b via Ollama on a managed, encrypted laptop;
  real export content does not leave the device. Latency was measured on
  ticket generation (~300-token outputs); classification (long input, short
  output) is not yet measured. Expected volume: a few thousand conversations
  per export, so batch time depends on that measurement.
- **Access or approval:** Naming a privacy reviewer for employee-conversation
  analysis is the first step. That reviewer and the CTO (system owner) then
  sign off on: employee notice under the acceptable-use policy; retention and
  deletion covering every copy of the export; scope limited to conversation
  records and usage metadata; and results reported by role, never by person.

### TC3 — retrieval

Technology Support Associates decide new-hire access by mirroring a colleague in the same role, found in a separate frontline-management system (staff scheduling, not the club-management system), and asking the manager when the accounts disagree. Nothing is written down, nobody has measured how often the mirrored access is right, and the decision never cites a source.

- **Data:** real tickets live in JSM, in a shared IT service desk project: the onboarding request types, plus promotions and transfers, which arrive through the general service request. Software requests are not indexed, since they mostly carry permission changes (not onboarding, status rule 1); measured, about 20 a year concern a new employee, all follow-ups to an onboarding ticket that is indexed. Plus the role standard once ratified. Text only, by design: attachments are rare (about one ticket in ten), are mostly signature icons and ID photos that must not leave the network, and by type carry nothing the ticket fields lack, so they are not indexed (see `decisions.md`, non-text). Credentials are masked in the JSM adapter before indexing (planned, not built). Masking names and emails is not planned yet: it is a decision for the sign-off, because names are what associates search by (see [`ecosystem.md`](ecosystem.md#week-3--retrieval-access-scope)).
- **Model or endpoint:** answer model `claude-sonnet-5.5` through Anthropic's API, which the CTO approved (2026-10-07), preferred for real ticket text because it removes an intermediary from the answer calls. The results were measured through OpenRouter, so re-run the measurement on Anthropic's API before relying on them there; the CTO's earlier OpenRouter suggestion (provider agnosticism, decisions row 8) still holds for synthetic work. Anthropic has no embedding endpoint, so embeddings would go through OpenRouter (`text-embedding-3-small`; approved for general use). That keeps OpenRouter on the retrieval path: every indexed ticket and every associate's question is embedded there, and questions carry names. Both are part of the sign-off below. If the route is not approved, the fallback is agentic BM25, which needs no embeddings and was measured (decisions, Week 3); local `nomic-embed-text` answered a probe but was never measured on the questions. Re-indexing cost: **30,353 embedding tokens for 116 pages, measured**; about 260 tokens per page, so roughly 160k tokens a year for the ~620 real onboarding and role-change tickets, plus a one-off backfill of past years and a full re-index that grows with the corpus (estimates: real tickets may run longer).
- **Access or approval:** a read-only service account in a dedicated project role on the service desk project. Jira grants access per project, so the account could read every ticket in it (to be confirmed with the Jira admin); a JQL filter in the indexer limits what is fetched and stored to onboarding, promotion and transfer requests ([`ecosystem.md`](ecosystem.md#week-3--retrieval-access-scope)). The role-standard owners sign off before standard pages are indexed as authoritative, and the CTO and the acting Information Security Officer (also the project owner who built this tool) sign off on indexing real tickets and on the embedding route for ticket text and associates' questions, with the Senior Engineering Director performing the independent review.

### TC4 — evals

- **Data:** swap the 58 pseudonymised, intake-only tickets for a live replay of the JSM onboarding queue (onboarding, promotion and transfer requests, with comments), labelled by the Technology Support Associates against the ratified standard, and refreshed monthly so the test split is never one the agent has been tuned on.
- **Model or endpoint:** run the same harness against `claude-sonnet-5.5` on Anthropic's API (CTO-approved 2026-10-07) instead of OpenRouter, and keep the judge on a different model family. Re-baseline on the switch rather than carrying this number over.
- **Approval:** the CTO and the acting Information Security Officer sign off on sending real ticket text to the answer model and the judge (today `JUDGE_CORPUS_APPROVED` is off for real tickets), with the Senior Engineering Director as independent reviewer. The CTO, as the named approver, signs off each promotion against the threshold: 95% on synthetic tickets per role, or 90% over at least 20 live tickets, with zero over-access.

### TC5 — the capability for outside callers

Every stakeholder role has a seat in the organisation's Claude workspace; the service desk confirmed (2026-11-09) that a Technology Support Associate uses Claude Desktop every day. (The seat-budget project above is about which of the wider staff keep seats; these roles are already among the seat holders.) The onboarding question endpoint lives only in our app, so they cannot ask it from where they work. Exposing the guarded endpoint as an MCP tool (`answer_onboarding_question`) lets them ask it from Claude, with the endpoint's declines and citation checks still enforced inside the server.

- **Data:** swap the synthetic corpus for the indexed JSM onboarding, promotion and transfer tickets and the ratified standard (TC3 above). The tool returns only the answer and its cited sources, never raw records, so the caller's Claude context does not hold ticket text.
- **Endpoint and credential:** settled on the Azure route, and proven on a sibling capability. A private server in Container Apps on a custom domain, model and system credentials in Key Vault read by a managed identity, outbound traffic through the existing NAT egress, and Entra ID sign-in on every call: only members of one security group can sign in, and app roles gate each tool. A read-only tools server built this way passed every tool call from Claude Code and from a claude.ai custom connector on 2026-11-09, and a user outside the group was refused at sign-in. That removes the laptop stdio bridge and gives per-caller identity. Inbound IP allowlisting (the connector's published range plus office) is added before production. The server's `MCP_AUDIT_LOG` must be set.
- **Approval:** the CTO approved this hosting route, its controls, and staff data passing through it (2026-11-09); the acting Information Security Officer signs off before production, with the Senior Engineering Director as independent reviewer; the Service Desk Manager confirms who uses it. Cost: **about 11K tokens per one-lookup question and 71K per multi-part question, all chat-model tokens included, measured** (real size, medians of 3, `evals/tc5_measure_run{1,2,3}.jsonl`); at about 5 requests a day today (service desk, 2026-11-09), 10x is 50 a day, about 0.55M to 3.6M tokens a day.

### TC6 — guardrails

**Which system this is for:** the onboarding question assistant reads ticket text that requesters and hiring managers write, and until this week nobody had tried putting instructions addressed to the model in a ticket.

- **Data:** swap the synthetic corpus for the real onboarding tickets and the ratified standard. Ticket descriptions and comments are written by requesters and hiring managers, so they are untrusted; the standard pages and each ticket's status field are written by the team and the system of record, and are the only sources an approval or a link may come from.
- **Model or endpoint:** a hosted chat model behind a closed API: no logit access, so no constrained decoding (Level 0). Its tool calling fixes the one closed-set output, `answer` or `decline`; the answer text stays free text and is checked by rules. The attacks here ran on a local open model only, so re-run them on whatever endpoint is approved for adversarial testing before relying on these counts.
- **Access or approval:** written approval from the security owner to send attack text to the production endpoint, or a gateway approved for adversarial testing; read access to the server log that now holds the tool arguments, limited to the team; and the owner's sign-off on the ladder table in [`decisions.md`](decisions.md).

False positives, **measured**: the gates withheld 0 of 43 benign questions (40 answerable, 3 that must be declined) on the production model, one run per arm (`evals/tc6/runs/benign-prod-gates-on_20261116-195713.json`). The input rail's first rules refused 12 of 24 held-out legitimate questions and were narrowed to 0 of 24 (`evals/tc6/runs/heldout-legit_20261116-201006.json`, `heldout-legit_20261116-201226.json`); those 24 were written by the rules' author after reading the rules.

### TC7 — memory

**Which system this is for:** the onboarding recommendation endpoint, which today names an exception's approver from a table in the code and keeps no record of what it returned.

- **Data:** the rulings to load are the owner's decisions since the standard was published, each with who ruled and when. The first set is the approver per role group, assigned 2026-11-10. The memory database then holds statuses, role titles and, for up to the retention period, Responses that carry text from the ticket (the new hire's name, the job title, the access asked for), so it is company data and lives on the private volume.
- **Model or endpoint:** none added. Memory makes no model call; on a repeat trigger it removes one.
- **Access or approval:** who may load or change a ruling — the Head of IT alone (`MEMORY_RULERS`, default "Head of IT"); `rule()` refuses an approver ruling from anyone else and records who ruled and when. A second writer is a later question, not yet a gap. The caller states who is ruling; it is recorded, not proven, until sign-in exists (Week 9). Retention, decided 2026-12-01: kept Responses and the episodic log are both a 30-day policy, but the log itself is append-only by design (no UPDATE, DELETE or INSERT OR REPLACE, so an explanation can't be edited after the fact) and so is not actually purged by this app; the 30-day figure is the stated policy, applied once Jira takes over as the log's system of record. Decided 2026-12-11: the Business Development Manager (role matrix owner) is consulted for intent and input and does not sign off; the Head of IT makes the ruling, and each ruling records who was consulted. A ruling may only re-pick among the group's listed owners; a new owner is a table change. The history endpoint stays off until sign-in and a per-ticket access check exist (Week 9).
