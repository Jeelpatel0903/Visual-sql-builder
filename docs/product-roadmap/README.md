# Visual SQL Builder production roadmap plans

Status: planning baseline  
Plan version: 1.0  
Baseline date: 2026-07-29  
Product baseline: repository state documented by the root `README.md` and the
existing production runbooks

## Purpose

This folder is the implementation source of truth for the next generation of
Visual SQL Builder productivity features. It turns the product-gap analysis
into buildable, testable, observable, reversible production plans.

These documents do not use "100% accurate" to mean that arbitrary SQL or
business intent can always be proven. That promise is impossible for any
database tool. The roadmap instead adopts a stricter and testable contract:

1. Every factual claim is tied to identified evidence.
2. Database-verified, statically proven, inferred, sampled, and unresolved
   results are never mixed.
3. A claim that cannot be proved is labelled or blocked; it is never guessed.
4. No generated change is applied silently.
5. Every production feature has bounded resource use, auditability, staged
   rollout, failure isolation, and a documented rollback.
6. Release is blocked until deterministic acceptance tests and production
   readiness gates pass.

## Plan index

| Order | Plan | Primary outcome |
|---:|---|---|
| 00 | [Master plan](00-master/plan.md) | Scope, priorities, dependencies, release trains, and decision gates |
| 01 | [Daily Workspace V3](01-daily-workspace-v3/plan.md) | Multi-query tabs, recovery, smart editor, formatting, snippets, shortcuts, and environment binding |
| 02 | [Result Workbench](02-result-workbench/plan.md) | Fast result filtering, grouping, calculations, export, pivot, and lightweight charts |
| 03 | [Typed Query Parameters](03-query-parameters/plan.md) | Safe reusable parameter definitions and run profiles without embedding literal values |
| 04 | [Query Accuracy Gate](04-query-accuracy-gate/plan.md) | Grain, fan-out, duplicate, orphan, and aggregate-change evidence before users trust a result |
| 05 | [Query Performance Lab](05-query-performance-lab/plan.md) | Estimated/actual plans, resource evidence, comparisons, and Query Store regressions |
| 06 | [Semantic History and Automation](06-semantic-history-and-automation/plan.md) | Searchable history, semantic revision comparison, reusable tasks, and scheduled read-only exports |
| 07 | [Global Navigation and Safe Refactoring](07-global-navigation/plan.md) | Command palette, go-to-definition, references, impact-aware rename previews, and cross-workspace handoff |
| 08 | [Team Query Library](08-team-query-library/plan.md) | Principal-scoped sharing, roles, review, comments, and Git-compatible artifacts |
| 09 | [Complex Visual SQL](09-complex-visual-sql/plan.md) | Editable visual CTEs, subqueries, set operations, window expressions, and advanced predicates |
| 10 | [SP Regression Testing](10-sp-regression-testing/plan.md) | Parameter cases, rollback-first suites, result-shape/plan regression, and branch evidence |
| 11 | [Shared domain and API models](11-shared-domain-and-api-models/plan.md) | Canonical identities, evidence types, API errors, jobs, retention, encryption, and migrations |
| 12 | [Production readiness](12-production-readiness/plan.md) | Security, reliability, performance, accessibility, observability, rollout, rollback, and release gates |

## Mandatory reading order

Before implementing a feature:

1. Read `00-master/plan.md`.
2. Read `11-shared-domain-and-api-models/plan.md`.
3. Read `12-production-readiness/plan.md`.
4. Read the selected feature's `plan.md`.
5. Re-check the existing feature-specific runbooks under `docs/`.

No feature plan overrides an existing safety invariant unless the change is
explicitly approved, migration-tested, feature-flagged, and reflected in all
affected runbooks.

## Plan status vocabulary

| Status | Meaning |
|---|---|
| Proposed | Requirements are documented but implementation has not started |
| Approved | Product, architecture, security, and operations decisions are closed |
| In implementation | Code and migrations are being developed behind disabled flags |
| Internal validation | Unit, integration, performance, security, and accessibility validation is active |
| Canary | Enabled only for named principals/environments |
| General availability | Release gates passed and operational ownership accepted |
| Suspended | New use disabled while data is retained for investigation or rollback |
| Retired | Feature removed through a separately reviewed migration |

## Change-control rules

- Every requirement has a stable identifier and must map to code, tests, or an
  explicit deferred decision.
- New endpoints use versioned typed contracts and stable machine error codes.
- New persisted data uses additive, idempotent migrations with pre-migration
  backups and downgrade compatibility for at least one released version.
- SQL text, parameter values, result rows, plans, credentials, and definitions
  are classified separately; no plan may treat them as ordinary telemetry.
- Flags default off until the owning feature passes internal validation.
- Production writes, plan forcing, DDL deployment, and unattended mutation
  execution remain out of scope unless a later approved plan explicitly adds
  them.
- Any implementation divergence must update the relevant plan in the same
  change set.

## Global definitions of done

A feature is not production ready until:

- all functional requirements selected for the release are traceable to tests;
- public models reject invalid, oversized, ambiguous, or stale input;
- permission checks and resource ceilings are enforced on the backend;
- sensitive payloads are excluded from logs, telemetry, support bundles, and
  unapproved exports;
- cancellation, timeout, disconnect, database switch, schema change, crash, and
  process restart paths are tested;
- performance budgets pass on the reference small, medium, large, and extreme
  catalogues;
- keyboard-only, screen-reader, contrast, focus, reduced-motion, and responsive
  paths pass;
- migrations and restore from backup are exercised on a copy of production-like
  data;
- feature disablement leaves existing Query Builder, Schema Explorer, SP Viewer,
  SP Profiler, and AI workflows healthy;
- dashboards, alerts, runbooks, retention, ownership, and support diagnostics
  exist;
- the release record contains evidence, known limitations, rollback criteria,
  and the exact build/version tested.

## Explicitly deferred product areas

The following are not part of this roadmap because they do not directly improve
the target SQL Server user's daily accuracy or speed:

- adding more AI providers;
- becoming a full business-intelligence dashboard platform;
- broad multi-database dialect support;
- direct production object deployment;
- unattended INSERT, UPDATE, DELETE, MERGE, EXEC, or DDL scheduling;
- unverified automatic index creation or Query Store plan forcing.

