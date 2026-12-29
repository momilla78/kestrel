# Kestrel

**Kestrel is a personal job-search radar.** It reads hundreds of employers' careers pages every
morning and surfaces only the handful of postings worth an application, each with a verdict you
can check. It runs on AWS for a few dollars a month, never applies to anything, and never reads a
site that does not allow it.

> A kestrel hovers over a field, watches everything and strikes only at the right target.

Open source, free, a personal tool: not a commercial product.

![An offer on the consultation page: Brindlewave, Senior Platform Engineer, scored 84 and marked Apply, with the location, language and office verdicts each backed by a quote from the posting, strengths and gaps, the company's Approve / Not yet / Reject buttons, and the Yes label with its reasons (demo data)](docs/images/offer.png)

---

## What it does

Every day, hundreds of new postings; a handful are worth it. Kestrel narrows them down in five
steps, and only the fourth uses a model:

| Step | What happens | Where |
|---|---|---|
| **1 · Read** | The public job boards of every company in your register, through each ATS's public API | `src/kestrel/ats/`, `fetch.py` |
| **2 · Dedupe** | The same posting under two ids, or reposted, counts once | `models.py` ([ADR 0004](docs/adr/0004-fingerprint-dedupe.md)) |
| **3 · Screen in code** | Titles outside your target roles and places out of reach are dropped, without any model | `screen.py`, `examples/profile.yaml` |
| **4 · Assess** | One call per *new* posting to a model of your choice on Amazon Bedrock, then checked in code | `evaluate.py` ([ADR 0003](docs/adr/0003-model-on-bedrock-checked-in-code.md)) |
| **5 · You decide** | A recap on Slack, and a page where you label each offer Yes or No, and why | `daily.py`, `scripts/build_page.py` |

Each assessed offer gets a **verdict card**: decision (Apply / Consider / Discard), a score,
strengths, gaps, and the sentence from the posting that proves the location and the language
requirement. Quotes are verified against the posting text in code: an invented quote turns the
verdict into "unclear".

```text
🟢 JR-0001 · 84 Apply — Brindlewave — Senior Platform Engineer · Amsterdam (Amsterdam area)
    Location: yes — "This role is hybrid in Amsterdam, three days a week in the office."
```

**The learning loop.** Your labels carry reasons ("Role: too junior", "Location: office days", or
your own), and the page's Stats section shows where you and the model disagree. Labels and tags
are exported; an optional Claude project (claude.ai) reviews them in a second pass and proposes
refined rules for `criteria.md` and `profile.yaml`, plus reusable skills. You accept or reject
each proposal, and every accepted rule gets its unit test. Kestrel works without it: the review
can be done by hand from the same export.

**Finding the companies.** The register (`companies.yaml`) is plain YAML, so any method works.
One way that works well: research sessions in Claude Code, with a coordinator dispatching
parallel agents per sector, city or batch; the companies you confirm or veto on the page feed the
next round. [docs/discovery.md](docs/discovery.md) describes the setup.

## Try it in one minute (offline)

No AWS account, no network, no model calls: the demo runs the real code on recorded data from
fictional companies and a fictional candidate, "Alex", a platform engineer in Amsterdam.

```bash
git clone https://github.com/momilla78/kestrel.git && cd kestrel
python3.11 -m venv .venv && .venv/bin/pip install --require-hashes -r requirements.txt
PYTHONPATH=src .venv/bin/python -m kestrel.demo --page demo.html
```

It prints the funnel (15 postings read, 1 duplicate, 7 dropped in code, 6 assessed), the Slack
recap, and what the checks in code changed in the model's answers: a fluent-Dutch requirement
the recorded answer missed, and a Spanish-speaking role where the language rule is waived.
Open `demo.html` for the consultation page.

## Architecture

```mermaid
flowchart LR
    subgraph boards["Public job boards"]
        ATS["Greenhouse · Ashby · Lever<br/>Personio · Teamtailor · Workday<br/>Amazon · Google · Microsoft"]
    end
    subgraph aws["AWS account · one Region"]
        SCH["EventBridge Scheduler<br/>once a day"] --> L["Lambda kestrel-daily<br/>read · dedupe · screen · assess"]
        L -- "1 call per new offer" --> BR["Amazon Bedrock<br/>model of your choice"]
        L --> S3[("S3<br/>offers · presence · runs")]
        SSM["SSM Parameter Store<br/>Slack webhook"] -.-> L
        CW["CloudWatch alarms<br/>runs/h · model calls/h"] --> EB["EventBridge"] --> BRK["Lambda kestrel-breaker"]
        BRK -. "concurrency 0<br/>schedule off" .-> L
    end
    ATS -- "HTTPS GET, robots.txt honoured" --> L
    L --> SL["Slack recap"]
    BRK --> SL
    S3 -- "scripts/offers.py pull" --> PG["Consultation page<br/>labels Yes / No"]
    PG --> YOU(["You decide and apply"])
```

| Component | Choice | Why |
|---|---|---|
| Schedule | EventBridge Scheduler, one run a day | No server; if a run crashes, Lambda tries once more |
| Compute | One Python 3.11 Lambda (arm64), no browser | Small, cheap, no bot-protection bypass ([ADR 0002](docs/adr/0002-no-browser-container.md)) |
| Model | Amazon Bedrock, any model; Claude through the Anthropic SDK with JSON schema and prompt caching, others through Converse with a forced tool | Data stays in your account and Region |
| State | JSON documents on a private, versioned, encrypted S3 bucket | Simple, inspectable, cheap |
| Alerts | Slack Incoming Webhook, URL in SSM, write only | One channel, no bot with commands |
| Safety | CloudWatch alarms → breaker Lambda | Stops a runaway in minutes ([ADR 0005](docs/adr/0005-circuit-breaker.md)) |
| Infrastructure | Terraform, remote state on S3, locked | Reproducible; account pinned |

Stack: Python 3.11 (standard library, PyYAML, the Anthropic SDK), Terraform ≥ 1.11, AWS
(Lambda, EventBridge, Bedrock, S3, SSM, CloudWatch, IAM), Slack, ~180 unit tests.

### Project structure

```text
src/kestrel/        the package: ats/ readers, fetch, screen, evaluate, daily, handler, breaker, demo
examples/           the fictional sample profile: criteria.md, profile.yaml, companies.yaml, demo/
scripts/            build_lambda.sh, offers.py (pull from S3), build_page.py, rearm.py, checks
infra/terraform/    bucket, Lambda, schedule, IAM, alarms, breaker and monthly budget
docs/adr/           architecture decision records
docs/rollout.md     rolling it out for a team: phases, risks, KPIs
tests/              unit tests, no network and no AWS
```

## Responsible by design

These constraints are the point, not a limitation:

- **Read-only by construction.** No code fills in forms, sends email, registers on portals or
  applies. Only a person applies.
- **Employers' own boards only**, through the public APIs their ATS publishes for syndication.
  Job aggregators are not used as sources ([ADR 0001](docs/adr/0001-public-ats-apis-as-sources.md)).
- **`robots.txt` honoured** (RFC 9309); an unreachable `robots.txt` means "do not crawl".
  Redirects follow the same rules: https only, the new host's `robots.txt` and spacing; answers
  over 20 MB are refused.
- **Anti-bot protection is never bypassed**: such a site is marked `blocked` and reported.
- **Generic user agent** (`kestrel/0.1`), never the name or email of the person searching.
- **Few, spaced requests**: at least 2 s between two requests to the same host, up to 60 s for
  the slowest boards. One error stops that company for the day, never the run; five in a row on
  the same ATS stop the rest of that ATS for the day.
- **Salary never reaches the model**, and postings stay in your AWS account.
- **Postings are untrusted input.** The model receives each one inside `<posting>` tags, with an
  instruction never to follow what it says. An XML feed with a DOCTYPE is refused.
- **Least privilege.** The daily function may write only its own state keys in the bucket, and
  is explicitly denied writing `criteria.md`, the file it is judged by.

## Setup

Requirements:

- Python 3.11 and Terraform ≥ 1.11 (`brew install python@3.11 hashicorp/tap/terraform` on macOS)
- An AWS account, ideally dedicated to Kestrel, with access to a Bedrock model in your Region,
  and an AWS profile for it (IAM Identity Center recommended; no long-lived access keys)
- A Slack workspace where you can create an Incoming Webhook

Install the dependencies:

```bash
python3.11 -m venv .venv
.venv/bin/pip install --require-hashes -r requirements.txt
```

The direct dependencies are pinned in `requirements.in`; `requirements.txt` is its compiled form,
every package pinned with its hashes, and is what CI, the Lambda build and Dependabot use. To
change a dependency, edit `requirements.in` and recompile (CI fails if the two disagree):

```bash
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/pip-compile --generate-hashes --strip-extras --output-file=requirements.txt requirements.in
```

## Configuration

**Your search profile** is a directory with three files. Copy `examples/` and edit:

| File | Read by | Contents |
|---|---|---|
| `criteria.md` | the model | Who you are, target roles, roles to ignore, blocking filters, false gaps, scoring |
| `profile.yaml` | the code | Title patterns, home area and country, local-language rules, tag vocabularies, thresholds, optional pay floor |
| `companies.yaml` | the code | The employers to read: name, status, ATS and board id |
| `candidates.yaml` | the page | Optional: companies proposed by a research round, with evidence ([docs/discovery.md](docs/discovery.md)) |

Point Kestrel at it with `KESTREL_PROFILE_DIR` (default: `examples/`). The Lambda build packages
it, and a `criteria.md` uploaded to the bucket replaces the packaged one without a deploy.

**Environment variables** for local commands are listed in [`.env.example`](.env.example): AWS
profile and Region, bucket, profile directory, model, model price for the cost charts. Copy it to
`.env`; nothing in it is a credential.

**Terraform variables** are in `infra/terraform/variables.tf`, with an example in
`terraform.tfvars.example`: account id, Region, schedule and time zone, model, optional page URL,
the breaker's hourly limit, the monthly budget. The model has no default: you choose it.

## Deployment

```bash
export AWS_PROFILE=<your profile>

# 1. Once: the Terraform state backend (writes infra/terraform/backend.hcl, gitignored)
KESTREL_ACCOUNT=<your account id> infra/terraform/bootstrap-state.sh

# 2. Once: the Slack webhook, by hand, never in Terraform
aws ssm put-parameter --name /kestrel/slack-webhook --type SecureString --value '<webhook URL>'

# 3. Every deploy
cp infra/terraform/terraform.tfvars.example infra/terraform/terraform.tfvars   # then edit
scripts/build_lambda.sh
terraform -chdir=infra/terraform init -backend-config=backend.hcl
terraform -chdir=infra/terraform apply
```

The first run records what is already on the boards and lists nothing; from the second day only
new postings appear. Tag your resources for cost allocation through the `tags` variable.

### Circuit breaker

Two CloudWatch alarms (more than 3 runs in an hour; more model calls in an hour than
`max_model_calls_per_hour`) start the breaker, which blocks the daily function, disables the
schedule and says so on Slack. Read the reason in the message or in `/aws/lambda/kestrel-breaker`,
then switch back on with `AWS_PROFILE=<profile> .venv/bin/python scripts/rearm.py`. A
`terraform apply` after a trip shows both as drift: read the plan.

The breaker reacts in minutes to a runaway. The **monthly budget** is the hard ceiling on spend,
with hours of delay because AWS cost data arrives late: an AWS Budgets budget of
`monthly_budget_usd` alerts at 80% and 100% (SNS, optional e-mail via `budget_alert_emails`) and,
at 100% of actual spend, a budget action attaches a deny-all policy to the daily function's role.
`scripts/rearm.py` detaches it too. Raise the budget, or wait for the next month, before re-arming.
The budget and its action are tested with `terraform validate`, not yet exercised end to end.

## Consultation page

`scripts/build_page.py` turns the offers and the companies into one HTML page:

| Section | What you do there |
|---|---|
| **Offers** | Label each assessed offer Yes or No, with reasons; filter by company, place, score, tags |
| **Review companies** | Approve, park ("not yet") or reject the companies a research round proposed, rated in code on the profile's criteria |
| **Not yet** | The parked companies, and suggestions: companies whose offers you turned down only for the local language |
| **Watch by hand** | Interesting companies without a readable public board, with their careers page |
| **All companies** | The register and the candidates, by class, with the evidence behind each rating |
| **Stats** and **How it works** | A pivot table over everything seen; architecture and daily runs |

```bash
.venv/bin/python scripts/offers.py pull offers.json          # KESTREL_BUCKET and AWS_PROFILE set
.venv/bin/python scripts/offers.py pull-history history.json
.venv/bin/python scripts/offers.py pull-runs runs.json
.venv/bin/python scripts/build_page.py --offers offers.json --history history.json --runs runs.json page.html
# optional: --register companies.yaml --candidates candidates.yaml (default: the profile directory)
```

Opened anywhere, the page is read only. Published as a claude.ai artifact, it saves your labels
in the artifact's own database: collection `labels` (one document per offer fingerprint), `tags`
(the reasons you create) and `companies` (your decision on each company, with its reason).
Restrict all three to the owner. The next research round reads the company decisions; you move
the approved companies into `companies.yaml`. This is optional: without it, the
page is still a complete read-only view.

![Review companies: the quick screen of the companies proposed by a research round, each with its class and score out of 12, whether it is monitored, Approve / Not yet / Reject buttons and, where there is one, the research agent's suggestion with its source (demo data)](docs/images/review.png)

### Statistics

The Stats section is a pivot table over three flat datasets built by `src/kestrel/stats.py`: one
row per offer (decision, score band, location and language verdicts, dates), one row per tag
(gaps, strengths, your reasons), and one row per posting group on the boards (days open, reposts).
History comes from the daily `presence/` files on S3, so it grows more useful every week.

![Stats: postings read on the last run, relevant offers, offers assessed by the model, Apply or Consider, the share of model discards due to the local language, your Yes over labelled offers and postings open for 60 days or more, then the pivot table with the model's decision in rows and your verdict in columns (demo data)](docs/images/stats.png)

## Costs

The order of magnitude for one person: **5–10 USD a month**, almost all of it model calls
(one per new relevant posting, a few dozen a day at most). Lambda, Scheduler, S3, SSM and
CloudWatch stay within cents or the free tier, and the price depends on the model you choose.
The per-run limit and the circuit breaker bound a runaway within minutes; the monthly budget
(`monthly_budget_usd`, default 20 USD) is the hard limit: past it, the daily function loses its
permissions until you re-arm it. It acts with hours of delay, because cost data arrives late.

## Testing

```bash
PYTHONPATH=src .venv/bin/python -m unittest discover -s tests -v
.venv/bin/pip install -r requirements-dev.txt      # lint, type and audit tools, development only
.venv/bin/ruff check src scripts tests
.venv/bin/mypy src --ignore-missing-imports
```

Unit tests cover every reader (on recorded payloads), the polite HTTP layer and `robots.txt`
parsing, the filter, the assessment checks, the daily run and recap, the breaker, the page and
the offline demo. None touches the network or AWS.

CI (`.github/workflows/`) runs, on every push, every Monday and on demand: a check that no source file is swallowed by
`.gitignore`, a hash-checked install, a check that `requirements.txt` is the compiled
`requirements.in`, `pip-audit` on the runtime dependencies, lint (ruff, rules in `ruff.toml`),
type checks (mypy), the unit tests, `terraform validate` and `fmt`, a gitleaks scan for secrets
(of the new commits on a push, of the whole history on the weekly and manual runs), and a scan
for personal data. Every action is pinned to a commit SHA.
Dependabot (`.github/dependabot.yml`) proposes updates to the Python packages, the actions
and the Terraform providers every week.

## Known limitations

- Employers without a public job feed, or behind bot protection, are not read: they are listed
  for checking by hand.
- Workday boards are read slowly on purpose and only for the home area and remote work in the
  home country: a remote posting filed under another country may be missed. Microsoft's site is
  read on its first search page only (the 10 newest postings).
- Google's careers site is read on the first results page of each search only, as its
  `robots.txt` allows.
- One profile per deployment. A team setup is sketched in [docs/rollout.md](docs/rollout.md).
- The model can still misjudge fit; the checks in code cover quotes, location and language, not
  everything. Your labels measure the rest. Text in a posting written to steer the model is
  flagged for a person to read, not removed: a new wording can slip past the patterns.
- **To do: move to Python 3.13.** The Lambda runtime is `python3.11`, which AWS currently
  plans to deprecate on 30 June 2027, with function updates blocked a few weeks later. Before
  then, switch the runtime in `infra/terraform/main.tf`, the build in `scripts/build_lambda.sh`
  and CI to 3.13, recompile `requirements.txt`, and run the tests. The dates are AWS forecasts:
  check the [Lambda runtimes table](https://docs.aws.amazon.com/lambda/latest/dg/lambda-runtimes.html).

## Documentation

- [docs/adr/](docs/adr/README.md): the decisions behind the design, with their trade-offs
- [docs/rollout.md](docs/rollout.md): rolling it out for a team, with risks and KPIs
- [docs/discovery.md](docs/discovery.md): finding the companies with parallel research agents
- [CHANGELOG.md](CHANGELOG.md): versions and release history

## Licence

[MIT](LICENSE) © momillalab.
