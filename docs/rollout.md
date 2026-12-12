# Rolling Kestrel out for a team

Kestrel is built as a personal tool: one profile, one deployment. This note looks at it the way a
programme would: what it would take to roll it out for a team that follows openings on behalf of
several people, such as a recruiting, outplacement or career-services team. It covers the plan,
the risks and how success would be measured.

## Who uses it, and for what

| Role | Uses Kestrel to | Owns |
|---|---|---|
| Consultant / recruiter | Review the offers for each person they support; label Yes / No with reasons | The labels and the decision to share an offer |
| Person searching | Agree the criteria; apply (Kestrel never applies) | Their `criteria.md`, and the decision to apply |
| Platform owner | Run the deployment, add employers and ATS readers, watch cost | Terraform, the register, the breaker |
| Data protection officer | Approve what personal data is processed, where, for how long | The processing record |

## Phases

1. **Pilot, 2–3 weeks, one profile.** Deploy as is. Seed the register with 50–100 employers. Label
   every offer the model keeps, and a sample of those it discards. Exit when the precision below
   is stable for a week and the run has had no unexplained silence.
2. **Calibration, 2 weeks.** Read the labels with their reasons (the page's Stats section). Turn
   repeated "No" reasons into criteria or code rules; re-run the evaluation on the saved postings
   to check the change before deploying it. Each rule gets a unit test.
3. **Multi-profile, from week 5.** One profile directory per person (`KESTREL_PROFILE_DIR`); the
   readers and the dedupe are shared, the assessment runs once per profile. The open design point
   is the per-run model limit, which becomes per profile.
4. **Steady state.** Weekly review of the KPIs; monthly review of blocked and silent sources and of
   the cost.

## Risks

| Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|
| A site's terms or `robots.txt` change | Medium | Source lost | Read on every run; the source goes silent and alerts after two days; never bypassed |
| An ATS changes its API | Medium | Source lost | One small reader per ATS with tests on recorded payloads; silent-source alert |
| The model is confidently wrong | High | Missed or wrong offers | Quotes verified in code, rule-based language and location checks, labels measure the rest |
| Cost runaway | Low | Bill | Per-run limit, hourly alarms, automatic breaker, budget alert |
| Personal data (profiles, labels) | Certain | Compliance | Data stays in one AWS account and Region; no salary in prompts; profiles deleted with the deployment |
| Alert fatigue | Medium | Offers ignored | One status line a day, full recap every three days, alerts said once |

## KPIs

All of them come from data Kestrel already keeps: the offers on S3 and the labels on the page.

| KPI | Definition | Proposed target (pilot) |
|---|---|---|
| **Precision** | Share of offers the model kept (Apply or Consider) that the reviewer labels Yes | ≥ 60% |
| **Missed good offers** | Share of a labelled sample of model discards that the reviewer would have kept | ≤ 5% |
| **Agreement** | Share of labelled offers where reviewer and model agree (shown on the page) | rising week on week |
| Time to first look | Hours from a posting appearing to its first appearance in a recap | ≤ 24 h for Apply |
| Source health | Sources read without error on a run / sources in the register | ≥ 95% |
| Cost per relevant offer | Monthly AWS bill / offers kept by the model | tracked, no target |

Precision is the number to watch: it tells whether the reviewer's time goes into offers worth it.
Missed good offers keeps precision honest, since precision alone can be raised by keeping less.

## What is deliberately out of scope

Applying, filling in forms, contacting employers, and reading any site that does not allow it.
These stay with people.
