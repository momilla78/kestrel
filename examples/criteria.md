# Search criteria — sample persona

> **Fictional sample.** "Alex" is an invented candidate used to show how Kestrel works. Replace
> this file with your own criteria (and `profile.yaml` next to it) before a real run.
>
> The model reads this whole file on every assessment. The section numbers matter: the
> assessment instructions refer to them (§5 blocking filters, §6 false gaps, §7–§9 scoring).

## §1 Who

Alex, Senior Platform Engineer, based in Amsterdam. Open to roles in the Amsterdam area (on site
or hybrid) or fully remote from the Netherlands or anywhere in the EU. Not relocating.

## §2 Career

- 9 years in infrastructure and platform teams: 4 at a payments scale-up, 3 at a logistics
  software company, 2 at a hosting provider.
- Built and ran an internal developer platform on AWS for ~120 engineers: EKS clusters,
  Terraform modules, GitHub Actions pipelines, golden paths for new services.
- Led the migration of 60 services from VMs to Kubernetes, with zero-downtime cut-overs.
- On-call lead for two years: SLOs, incident reviews, runbooks, error budgets.
- Cost work: cut the AWS bill by a third with rightsizing, Savings Plans and spot node groups.
- Mentors two mid-level engineers; no formal people management.

Tools: AWS (EKS, IAM, VPC, RDS, Lambda), Terraform, Kubernetes, Helm, Argo CD, GitHub Actions,
Prometheus, Grafana, OpenTelemetry, Go and Python for tooling, Bash.

Certifications: AWS Solutions Architect Associate, CKA.

Languages: English C2 (daily working language), Spanish native, Dutch A2.

## §3 Target roles

High priority: Senior / Staff Platform Engineer, Senior Site Reliability Engineer, Senior
Infrastructure Engineer, Senior Cloud Engineer.

Medium priority: Senior DevOps Engineer, Developer Experience / Developer Productivity Engineer,
Kubernetes Engineer.

## §4 Roles to ignore

Junior and entry-level roles, internships. Frontend, mobile, data science, machine learning
research. Engineering Manager and other people-management roles. Sales, solutions sales,
support desk.

## §5 Blocking filters

- **B1 — Language.** Dutch required at C1 or native level ("vloeiend Nederlands", "moedertaal")
  blocks: Alex is A2. Dutch "is a plus" does not block.
- **B2 — Role.** The role itself is one of §4, judged by its title and main duties. A domain Alex
  has not worked in is a gap (§8), never a B2.
- **B3 — Location.** On site or hybrid outside the Amsterdam area, or remote limited to a country
  other than the Netherlands, blocks. Remote from the Netherlands, the EU/EMEA or anywhere is fine.

## §6 False gaps (never count them)

- "Experience with GCP or Azure" when AWS experience is strong: the concepts transfer.
- A specific CI tool (GitLab CI, Jenkins, CircleCI) when GitHub Actions is there.
- "Degree in Computer Science or equivalent experience": 9 years is the equivalent.
- Years of experience asked above 9 only when the posting says "or equivalent".

## §7 Content match

Score 0–100 how well the role's real duties match §2 and §3, ignoring language requirements.

## §8 Real gaps and their weight

- Required skill never used (e.g. on-premise bare metal, mainframe, Windows Server): −10 each.
- Domain never worked in and named in the required qualifications (e.g. robotics, medical
  devices, GxP): −10; only "nice to have": −3.
- Heavy travel (above 30%): −10.
- People management as a main duty: −15.

## §9 Screening probability and thresholds

Screening probability = content match minus the gaps of §8, capped at 40 when a language
requirement blocks (B1). Thresholds: 75 and above Apply, 60–74 Consider, below 60 or any blocking
filter Discard.

## §10 Output

Every field of the schema, in English. Quotes are copied verbatim from the posting.
