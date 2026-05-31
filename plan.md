## Plan: Jira Project Markdown Exporter

Build a Python CLI tool that exports one Jira Cloud project into a project-named output folder, producing per-issue Markdown + YAML, raw per-issue JSON, per-issue history CSV, ZIP attachments, and a workflow Mermaid diagram.

## Key Decisions
- Auth: Jira Cloud email + API token.
- Config: CLI args + env vars + `.env` support.
- Scope: all issues by default, optional JQL filter, optional `--max-issues`.
- Output: `workflow.mermaid`, per-issue `.md`, `.json`, `-history.csv`, and `attachments/ISSUEKEY.zip`.
- Existing output folder: default abort, with `--overwrite` or `--merge` options.
- Merge mode: upsert-only; no deletion of stale local artifacts.
- Changelog truncation: fail only that issue export; continue overall run.
- Workflow styling: status name labels, category-based color (In Progress blue, Done green, default neutral).

## Verification
1. Run preflight auth/project checks.
2. Run export with `--max-issues 3`.
3. Validate output structure and file formats.
4. Spot-check markdown sections, history CSV, and workflow diagram.

-------------

# Full plan

## Plan: Jira Project Markdown Exporter

Build a Python CLI tool that exports one Jira Cloud project into a project-named output folder, producing per-issue Markdown + YAML, raw per-issue JSON, per-issue history CSV, ZIP attachments, and a workflow Mermaid diagram. The implementation will use modular exporters/parsers so the ticket-to-markdown function mirrors the desired section structure and is easy to extend.

**Steps**
1. Phase 1 - Scaffold and configuration
2. Create a Python package structure with separate modules for CLI, Jira API client, workflow export, issue export, markdown rendering, history CSV rendering, and attachment download/zip handling.
3. Add configuration loading from `.env` and environment variables with CLI overrides for required runtime settings: Jira base URL, project key, optional JQL, optional max-issues, and output mode flags.
4. Define overwrite behavior flags: default abort if output project folder exists, support `--overwrite` (delete/recreate) and `--merge` (update in place) with mutual-exclusion validation.
5. Phase 2 - Jira client and resilient API access (depends on Phase 1)
6. Implement Jira Cloud Basic Auth (email + API token) and preflight checks (auth validity, project existence/access).
7. Implement paginated issue fetching with optional JQL filter and `--max-issues` cap after filtering.
8. Implement shared retry/backoff behavior for API calls: 3 retries with exponential backoff; honor `Retry-After` on 429 before continuing.
9. Phase 3 - Data normalization and rendering pipeline (depends on Phase 2)
10. Build field normalization that serializes all fields into YAML-safe values while preserving complete raw payload separately in per-issue JSON.
11. Build ADF-to-Markdown conversion with best-effort fallback for unsupported nodes and structured warnings.
12. Implement issue markdown composer with explicit sectioned function boundaries matching required output order: Description -> Connected tickets -> Attachments/links -> Comments.
13. Ensure comment rendering is newest-first, includes author name and timestamp in ISO 8601 local timezone.
14. Collect external links from issue body/comments and emit both in markdown sections and structured frontmatter arrays.
15. Phase 4 - Artifact generation (depends on Phase 3)
16. For each issue, generate three files using sanitized issue key naming: ISSUEKEY.md, ISSUEKEY.json, ISSUEKEY-history.csv.
17. Generate history CSV as one row per changelog item with columns: timestamp, author_name, author_account_id, field, from, to, history_id.
18. Generate ZIP-only attachment artifact per issue at attachments/ISSUEKEY.zip; on download collisions append numeric suffix inside ZIP entry names; on repeated failures retry then skip and log warning.
19. Export visible comments only and annotate issue output/summary when permission-limited omissions may exist.
20. Phase 5 - Project-level outputs (depends on Phases 2-4)
21. Generate workflow.mermaid by querying current transitions per exported issue and unioning edges into a project graph.
22. Generate project.json with project metadata and export-summary.json with counts, warnings, skipped attachments/comments, and timing.
23. Phase 6 - Validation and usability hardening (parallel with late Phase 5 where possible)
24. Add structured logging and final summary output for exported counts and warning categories.
25. Add smoke tests/mocked tests for ADF fallback behavior, CSV shaping, filename sanitization, overwrite flag logic, and max-issues limiting.
26. Add CLI help examples and failure messages for missing credentials/config.

**Relevant files**
- Workspace root package metadata and dependency files - define runtime dependencies and CLI entrypoint.
- src package CLI module - parse args, resolve config precedence, orchestrate export flow.
- src Jira API client module - auth, pagination, retry/backoff, rate-limit handling.
- src issue export module - top-level per-issue orchestration and artifact writing.
- src markdown rendering module - sectioned ticket markdown builders for extensibility.
- src ADF parser module - convert Jira document format to markdown with fallbacks.
- src history exporter module - changelog item flattening to CSV rows.
- src attachments module - per-issue ZIP creation and download policy.
- src workflow exporter module - transition union and Mermaid graph rendering.
- tests for parser/export/client behavior - verify key data-shaping and resilience logic.

**Verification**
1. Run preflight command against target Jira cloud instance and project key to confirm auth/project access.
2. Run export with `--max-issues 3` and verify exactly three issues generate `.md`, `.json`, and `-history.csv` files plus ZIP attachments and workflow output.
3. Validate markdown shape manually on sample issues: required section order, newest-first comments, link presence, and timestamp format.
4. Validate YAML/frontmatter includes normalized fields and that raw issue completeness is preserved in corresponding JSON files.
5. Validate history CSV schema/row counts against Jira changelog for sampled issues.
6. Force retry scenarios (mock or network throttling) to confirm 429 `Retry-After` handling and retry-then-skip attachment policy.
7. Validate existing-output behaviors: default abort, overwrite recreation, and merge mode updates.
8. Verify workflow.mermaid edges are unioned from exported issue transition queries.
9. Verify export-summary.json reports totals, warnings, and omissions.

**Decisions**
- Auth: Jira Cloud email + API token.
- Config input: CLI args + env vars + `.env` support.
- Scope: all issues by default, optional JQL filter, optional max-issues cap.
- Workflow source: current available transitions, unioned across exported issues.
- Frontmatter: normalized/sanitized all fields; raw complete issue payload also saved as per-issue JSON.
- Markdown section order: Description -> Connected tickets -> Attachments/links -> Comments.
- Comments order: newest first.
- Links: include externally referenced links in both markdown and frontmatter.
- History CSV granularity: one row per changelog item.
- Timestamp format: ISO 8601 with local timezone.
- Attachments: ZIP-only mode at attachments/ISSUEKEY.zip.
- Filename policy: sanitized issue key filenames.
- Existing output folder behavior: default abort; optional overwrite or merge.
- Merge policy: upsert-only; do not delete stale local artifacts in `--merge` mode.
- Visibility constraints: export visible comments only and note potential omissions.
- Changelog truncation policy: if changelog appears incomplete due to API limits, fail that issue export and continue project export with warning.
- Workflow diagram styling: node labels use status name only; node color reflects category (In Progress = blue, Done = green, To Do/default = neutral).