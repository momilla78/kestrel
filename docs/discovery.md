# Finding the companies

Kestrel reads only the employers listed in `companies.yaml`. Building that register is a separate
research step, and Kestrel does not depend on how it is done: a spreadsheet, a friend's list or
an afternoon of browsing all work. This page describes one setup that works well: research
sessions in Claude Code, with a coordinator that dispatches parallel agents, and a person who
confirms or vetoes every candidate on the consultation page.

Everything below uses the sample persona (Alex, Senior Platform Engineer, Amsterdam or remote in
the Netherlands) and invented companies.

## The shape of a round

```text
coordinator ───┬── agent: sector "developer tools"     ─┐
               ├── agent: sector "fintech"             ─┤
               ├── agent: city "Utrecht"               ─┼──> candidates.yaml ──> page: approve / not yet / reject
               └── agent: batch "vetted, ATS unknown"  ─┘                          │
                                                                                   v
                             next round reads the register + your decisions  <──── companies.yaml (approved)
```

1. The coordinator reads the criteria, the register and your earlier decisions, and splits the work.
2. Each agent researches its slice and returns candidates with evidence, in a fixed format.
3. The coordinator merges and deduplicates the results into `candidates.yaml`, in the profile
   directory, next to `companies.yaml`.
4. The page shows them in **Review companies**, rated in code on the criteria of `profile.yaml`
   (`company_rating`). You approve, park or reject each one, with a reason.
5. Approved companies go into `companies.yaml`; rejections keep their reason, so later rounds do
   not propose them again.

## How to split the work

Agents run in parallel, so each one needs a slice that does not overlap with the others:

| Split | Use it when | Example slice |
|---|---|---|
| Sector | The register is thin in an industry that hires the role | "developer tools", "fintech", "energy" |
| City | Location is the hard filter | "Amsterdam", "Utrecht", "remote-first, Netherlands payroll" |
| Batch | A known list needs checking, not finding | 20 names from a meetup sponsor page, ATS still unknown |

Three to five agents per round is plenty. More agents mostly produce more duplicates.

## The coordinator prompt

A starting point; adapt the slices and the numbers.

```text
You coordinate a research round for a job-search register.

Read examples/criteria.md (who the candidate is and what fits), examples/companies.yaml (companies
already listed: do not propose them again) and my decisions on the consultation page (collection
"companies" of the page's database: rejected companies, with the reason, are not proposed again).

Start one agent per slice, in parallel:
- sector "developer tools", Netherlands
- sector "fintech", Netherlands
- city "Utrecht", any sector

Each agent returns at most 10 candidates in the format below, and nothing it could not check.
Merge the results, drop duplicates and anything already listed or vetoed, and write
examples/candidates.yaml. Do not edit companies.yaml: a person decides.
```

## What each agent returns

Every candidate carries the evidence needed to decide without redoing the research. This is the
format of `candidates.yaml`, the one the page reads (a full sample, with every state the page
shows, is in [examples/demo/candidates.yaml](../examples/demo/candidates.yaml)):

```yaml
candidates:
  - name: Example Robotics
    website: robotics.example.com
    area: "Developer tools · Amsterdam"
    summary: "CI platform for robotics teams"
    why: "Runs its own Kubernetes fleet on AWS; hires senior platform engineers."
    risk: "Dutch 'preferred' on one posting: check whether it is a requirement."
    ats: greenhouse
    board: examplerobotics          # checked: the public board answered and lists open roles
    screen:                         # optional: a suggestion, never a decision
      verdict: keep                 # keep / not_yet / drop / no_role / unsure
      how: code                     # code: counted on the board; agent: the agent's reading
      evidence: "2 platform roles open in Amsterdam"
      url: https://robotics.example.com/careers
    rating:                         # one entry per criterion of profile.yaml, company_rating
      rated: "2026-12-05"
      how: sources                  # sources, or judgement when not checked with sources
      sector: {level: strong, evidence: "Developer infrastructure product", src: https://robotics.example.com/product}
      growth: {level: medium, evidence: "Steady hiring"}
      english: {level: strong, evidence: "English at work"}
      home: {level: strong, evidence: "Amsterdam office"}
    # manual: {careers: https://..., why_not: "own portal, no public feed"}   when there is no board to read
```

The levels are the agents' reading; the class (Priority, Monitor, Low) is computed in code from
them, so the same evidence always gives the same class. Only `https://` links become links on the
page.

The rules the agents follow:

- **Public pages and public job-board APIs only.** The same responsible-reading rules as Kestrel
  itself: `robots.txt` honoured, no login, anti-bot protection never bypassed.
- **Evidence or nothing.** A candidate without a working careers link or a recognisable ATS
  board is reported as "board unknown", not guessed.
- **The board id is verified**, by one read of the public board, so the confirmed entry works on
  the first daily run.

## Confirm or veto

On the page, **Review companies** has two steps: a quick screen of every candidate (class,
suggestion, Approve / Not yet / Reject and an optional reason), then the full cards of the ones
still undecided, with the evidence behind each rating.

- **Approve**: add the company to `companies.yaml` with its ATS and board id and status `"✅"`
  (ATS `manual` when there is no public feed: it then appears under **Watch by hand**).
- **Not yet**: liked, but not for now (a language requirement, timing). In the register it is
  `"✅"` with a `not_yet` note: read every day, reported apart every two weeks, listed under
  **Not yet**.
- **Reject**: with a one-line reason ("consultancy, no product team", "office in Rotterdam only").
  The next round's coordinator reads it, so the same company is not proposed twice, and the
  reasons sharpen what the agents look for.

The daily run then picks up the confirmed companies, and the labels you give their postings tell
you, a few weeks later, which sectors and slices were worth another round.
