---
title: "Architecture documentation (Arc42)"
type: "architecture-concept"
status: "draft"
tags: ["arc42", "index"]
created: "2026-12-20"
---

# Architecture documentation (Arc42)

Entry point for the Arc42 documentation of ai-verticals. Load this file plus the one section a task needs (see `docs/AGENTS.md`).

The sections that exist were harvested on 2026-12-20 from the code comments on `main`, so they describe why the code is the way it is. Goals, context, building blocks and deployment are still to be written, by interview with `.agents/skills/product-capability/SKILL.md`. Until then the directory map in the root `AGENTS.md` stands in for §5.

| Section | File | State |
| --- | --- | --- |
| 1. Introduction and goals | `01_introduction_and_goals.md` | missing |
| 2. Constraints | `02_architecture_constraints.md` | missing |
| 3. Context and scope | `03_context_and_scope.md` | missing |
| 4. Solution strategy | `04_solution_strategy.md` | missing |
| 5. Building block view | `05_building_block_view.md` | missing (see root `AGENTS.md`) |
| 6. Runtime view | [06_runtime_view.md](06_runtime_view.md) | draft: daily pipelines, import, classifier runs |
| 7. Deployment view | `07_deployment_view.md` | missing |
| 8. Cross-cutting concepts | [08_crosscutting_concepts.md](08_crosscutting_concepts.md) | draft: scraping, prune, relevance, dedup, salary, company identity, LLM, auth, UI, CV editor |
| 9. Architecture decisions | [09_architecture_decisions.md](09_architecture_decisions.md) | ADRs 0001 to 0004 |
| 10. Quality requirements | `10_quality_requirements.md` | missing |
| 11. Risks and technical debt | [11_risks_and_technical_debt.md](11_risks_and_technical_debt.md) | draft |
| 12. Glossary | `12_glossary.md` | missing |
