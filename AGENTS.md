# Veridex engineering workflow

`VERIDEX_SPEC.md` is authoritative. Read it and this file before every milestone.
Preserve the spec unless the user explicitly authorizes a change. Document proposed
resolutions to inconsistencies before relying on them.

1. Inspect the workspace, Git status, and remote main. Verify the remote baseline.
2. Propose numbered milestone substeps with the business problem, fundamentals,
   production approaches, component contracts, alternatives, design decisions,
   learning objectives, acceptance criteria, and quality gates.
3. Wait for explicit milestone authorization. That approval covers the agreed
   implementation, commit, push, PR, and eligible merge. Honor any narrower terms.
4. Branch from verified `origin/main`. Build only the authorized scope in small,
   reviewable steps. Prefer vertical slices and measure a conventional baseline
   before adding advanced techniques.
5. Run relevant unit, integration, lint, type, security, and evaluation checks.
   Review the full diff. Record actual commands, outcomes, limitations, and any
   unverified gates. Capture demonstrations or measurements where relevant.
6. Update applicable documentation, roadmap, changelog, ADRs, and milestone report.
   Distinguish implemented, partial, and planned functionality.
7. Commit intended files using a conventional message. Push the branch and open
   a PR with scope, evidence, and limitations. Verify CI, required reviews, and
   mergeability. Merge when authorized and all applicable gates pass.
8. Verify remote main and fast-forward local main safely. Report outcomes, Git
   references, limitations, learning points, and proposed next scope. Stop for
   explicit authorization before starting the next milestone.

Use typed Python and locked dependencies. Keep secrets and confidential data
out of Git, logs, and external prompts. Use provenance-verified fixtures.
Avoid import-time network calls and model downloads. Never fabricate evidence,
force-push, rewrite history, bypass protection, or take destructive actions
without appropriate authorization. Paid APIs, cloud provisioning, and public
deployment require separate authorization.
