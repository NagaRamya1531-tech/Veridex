export UV_CACHE_DIR ?= $(CURDIR)/.veridex/uv
M07_RUN = uv run --locked --group dataset --group embeddings
M07_VALIDATE = $(M07_RUN) python -m veridex.datasets validate --manifest datasets/releases/v0.1.0/manifest.json --questions datasets/releases/v0.1.0/questions.json

.PHONY: gate-M07 regression-M07
gate-M07: regression-M07
	$(M07_RUN) python scripts/m07_postgres.py evaluate

regression-M07:
	uv sync --locked --group dataset --group embeddings
	$(M07_RUN) ruff check .
	$(M07_RUN) ruff format --check .
	$(M07_RUN) mypy src scripts/m07_postgres.py
	$(M07_VALIDATE)
	$(M07_VALIDATE) --root datasets/raw/v0.1.0 --release --inspect
	$(M07_RUN) python scripts/m07_postgres.py test

.PHONY: gate-M08
gate-M08: gate-M07
	$(M07_RUN) pytest -q tests/test_indexing.py

.PHONY: gate-M09
gate-M09: gate-M08
	$(M07_RUN) mypy src scripts/evaluate_retrieval.py
	$(M07_RUN) pytest -q tests/test_retrieval.py
	$(M07_RUN) python scripts/evaluate_retrieval.py

.PHONY: gate-M10
gate-M10: gate-M09
	$(M07_RUN) mypy src scripts/evaluate_context.py
	$(M07_RUN) pytest -q tests/test_context.py
	$(M07_RUN) python scripts/evaluate_context.py

.PHONY: gate-M11
gate-M11: gate-M10
	$(M07_RUN) mypy src scripts/evaluate_generation.py
	$(M07_RUN) pytest -q tests/test_generation.py
	$(M07_RUN) python scripts/evaluate_generation.py

.PHONY: gate-M12
gate-M12: gate-M11
	$(M07_RUN) mypy src scripts/evaluate_benchmark.py
	$(M07_RUN) pytest -q tests/test_evaluation.py
	$(M07_RUN) python scripts/evaluate_benchmark.py docs/milestones/evidence/M12-v1.json

.PHONY: gate-M13
gate-M13: gate-M12
	npm --prefix apps/web --cache .veridex/npm ci
	npm --prefix apps/web run build
	$(M07_RUN) python scripts/m07_postgres.py browser

.PHONY: gate-M14 operations-M14 security-M14 container-M14
gate-M14: gate-M13
	$(MAKE) security-M14
	$(MAKE) operations-M14
	$(MAKE) container-M14

security-M14:
	uv audit --locked
	npm --prefix apps/web --cache .veridex/npm audit --audit-level=low
	$(M07_RUN) python scripts/m14_scan.py

operations-M14:
	$(M07_RUN) mypy src scripts/m14_scan.py tests/operations.py
	$(M07_RUN) pytest -q tests/test_operations.py tests/test_indexing.py
	$(M07_RUN) python scripts/m07_postgres.py operations

container-M14:
	docker compose config -q
	sh ops/smoke.sh

.PHONY: gate-M15 experiments-M15
gate-M15: gate-M14
	$(MAKE) experiments-M15

experiments-M15:
	$(M07_RUN) mypy src scripts/evaluate_advanced.py tests/test_advanced.py
	$(M07_RUN) pytest -q tests/test_advanced.py
	$(M07_RUN) python scripts/evaluate_advanced.py docs/milestones/evidence/M15-v1.json

.PHONY: demo demo-build demo-stop demo-status demo-reset gate-M16
demo-build:
	@for tool in uv npm initdb pg_ctl; do command -v $$tool >/dev/null || exit 1; done
	npm --prefix apps/web --cache .veridex/npm ci
	npm --prefix apps/web run build

demo: demo-build
	$(M07_RUN) python scripts/demo.py start

demo-stop demo-status demo-reset:
	$(M07_RUN) python scripts/demo.py $(@:demo-%=%)

gate-M16: demo-build
	$(M07_RUN) mypy src scripts/demo*.py
	$(M07_RUN) python scripts/demo.py gate
	$(MAKE) gate-M15

.PHONY: gate-M17
gate-M17: gate-M16
	$(M07_RUN) pytest -q tests/test_pillow_security.py
	apps/web/node_modules/.bin/prettier --check apps/web/src/main.tsx apps/web/src/demo.tsx apps/web/src/styles.css apps/web/src/demo.css apps/web/demo.spec.ts

.PHONY: gate-M18
gate-M18: gate-M17
	$(M07_RUN) pytest -q tests/test_email.py
	apps/web/node_modules/.bin/prettier --check apps/web/src/main.tsx apps/web/demo.spec.ts

.PHONY: provider-M19 gate-M19
provider-M19:
	$(M07_RUN) mypy src scripts/evaluate_provider.py
	$(M07_RUN) pytest -q tests/test_provider_rag.py

# No API call in hosted CI. The owner-host gate requires inherited raw corpus
# checks and an actual bounded provider evaluation; neither can be substituted.
gate-M19:
	env -u OPENAI_API_KEY $(MAKE) gate-M18 provider-M19
	$(M07_RUN) python scripts/evaluate_provider.py

.PHONY: gate-M20
# Re-execute every unpaid inherited check. Revalidate M19's already accepted
# live run against unchanged reference code and full owner evidence. A changed
# protected source requires a new explicitly approved paid qualification.
gate-M20:
	env -u OPENAI_API_KEY $(MAKE) gate-M18 provider-M19
	$(M07_RUN) mypy src scripts/verify_provider_evidence.py
	$(M07_RUN) python scripts/verify_provider_evidence.py
	apps/web/node_modules/.bin/prettier --check apps/web/src/api.ts

.PHONY: cloud-M21
# Candidate container and non-superuser migration contract. Does not certify live
# TLS connectivity, corpus, worker recovery or a public production release.
cloud-M21:
	$(M07_RUN) mypy src scripts/cloud_migrations.py scripts/cloud_seed.py scripts/cloud_parser_smoke.py
	$(M07_RUN) pytest -q tests/test_cloud.py
	sh ops/cloud-migration-smoke.sh
	docker build -f ops/cloud.Dockerfile -t veridex-cloud-m21-test .
	$(M07_RUN) python scripts/cloud_parser_smoke.py
	@output=$$(docker run --rm veridex-cloud-m21-test 2>&1); status=$$?; test $$status -eq 78 && test "$$output" = cloud_persistent_volume_required

.PHONY: reliability-M22 gate-M22
reliability-M22:
	$(M07_RUN) mypy src scripts/cloud_reliability.py tests/operations.py
	$(M07_RUN) pytest -q tests/test_cloud_query.py tests/test_cloud_reliability.py

# The inherited operations drill now independently rebuilds the restored
# index. The live hosted latency/trace/authorization gate remains separate.
gate-M22:
	env -u OPENAI_API_KEY $(MAKE) gate-M20 cloud-M21 reliability-M22

.PHONY: showcase-M23 gate-M23
showcase-M23:
	$(M07_RUN) mypy src scripts/showcase_smoke.py
	$(M07_RUN) pytest -q tests/test_public_showcase.py
	apps/web/node_modules/.bin/prettier --check apps/web/src/main.tsx apps/web/src/showcase.tsx apps/web/src/showcase.css apps/web/showcase.spec.ts

# Inherited real PostgreSQL/browser pipeline also runs M23 public parity and
# revocation checks. The anonymous hosted HTTPS acceptance gate is separate.
gate-M23:
	env -u OPENAI_API_KEY $(MAKE) gate-M22 showcase-M23

.PHONY: ui-M24 gate-M24
# The real, isolated Chromium tests run in the inherited M13/M14 gates.
# Require their visual evidence alongside the locked build and formatting.
ui-M24:
	npm --prefix apps/web run typecheck
	apps/web/node_modules/.bin/prettier --check apps/web/src/showcase.tsx apps/web/src/showcase.css apps/web/showcase.spec.ts
	@for path in showcase-desktop showcase-evidence showcase-mobile showcase-mobile-evidence; do test -s ".veridex/$$path.png" || exit 1; done

gate-M24:
	@rm -f .veridex/showcase-desktop.png .veridex/showcase-evidence.png .veridex/showcase-mobile.png .veridex/showcase-mobile-evidence.png
	env -u OPENAI_API_KEY $(MAKE) gate-M23 ui-M24
	@echo "M24 OWNER GATE PASSED"

.PHONY: answers-M25 gate-M25
answers-M25:
	$(M07_RUN) mypy src scripts/showcase_answer_smoke.py
	$(M07_RUN) pytest -q tests/test_showcase_answers.py tests/test_public_showcase.py
	apps/web/node_modules/.bin/prettier --check apps/web/src/showcase.tsx apps/web/src/showcase.css apps/web/showcase.spec.ts
	@for path in showcase-answer-desktop showcase-answer-mobile; do test -s ".veridex/$$path.png" || exit 1; done

gate-M25:
	@rm -f .veridex/showcase-answer-desktop.png .veridex/showcase-answer-mobile.png
	env -u OPENAI_API_KEY $(MAKE) gate-M24 answers-M25
	@echo "M25 OWNER GATE PASSED"

.PHONY: provider-M26 gate-M26
# No inference or key in hosted CI. Real external acceptance is a separate
# owner gate and deployed HTTPS gate; neither is waived by this target.
provider-M26:
	$(M07_RUN) mypy src scripts/evaluate_showcase_groq.py scripts/showcase_groq_smoke.py
	$(M07_RUN) pytest -q tests/test_showcase_groq.py tests/test_public_showcase.py tests/test_showcase_answers.py
	npm --prefix apps/web run typecheck
	apps/web/node_modules/.bin/prettier --check apps/web/src/showcase.tsx apps/web/src/showcase.css apps/web/showcase.spec.ts
	@for path in showcase-ai-desktop showcase-ai-mobile; do test -s ".veridex/$$path.png" || exit 1; done

gate-M26:
	@rm -f .veridex/showcase-ai-desktop.png .veridex/showcase-ai-mobile.png
	env -u OPENAI_API_KEY -u GROQ_API_KEY -u VERIDEX_SHOWCASE_GROQ_KEY -u VERIDEX_SHOWCASE_GROQ_FREE_CONFIRMED $(MAKE) gate-M25 provider-M26
	@echo "M26 OWNER OFFLINE GATE PASSED"

.PHONY: workflow-M27 gate-M27
workflow-M27:
	$(M07_RUN) mypy src
	$(M07_RUN) pytest -q tests/test_browser_auth.py tests/test_email.py tests/test_private_answers.py tests/test_cloud_query.py
	npm --prefix apps/web run typecheck
	apps/web/node_modules/.bin/prettier --check apps/web/src/api.ts apps/web/src/main.tsx apps/web/src/styles.css apps/web/workspace.spec.ts
	@for path in workspace-signin-m27 workspace-ingestion-m27; do test -s ".veridex/$$path.png" || exit 1; done

# A new provider benchmark isn't required because M27 doesn't change the
# qualified provider. Re-run all prior offline gates and keep the owner and
# hosted authenticated workflow as separate, mandatory acceptance checks.
gate-M27:
	@rm -f .veridex/workspace-signin-m27.png .veridex/workspace-ingestion-m27.png
	env -u OPENAI_API_KEY -u GROQ_API_KEY -u VERIDEX_SHOWCASE_GROQ_KEY -u VERIDEX_SHOWCASE_GROQ_FREE_CONFIRMED $(MAKE) gate-M26 workflow-M27
	@echo "M27 OWNER OFFLINE GATE PASSED"

.PHONY: evidence-M28 gate-M28
evidence-M28:
	$(M07_RUN) mypy src scripts/quality_evidence.py scripts/showcase_trace_smoke.py
	$(M07_RUN) pytest -q tests/test_quality_evidence.py tests/test_cloud_query.py
	$(M07_RUN) python scripts/quality_evidence.py
	npm --prefix apps/web run typecheck
	apps/web/node_modules/.bin/prettier --check apps/web/src/quality.tsx apps/web/src/quality.css apps/web/src/quality-data.json apps/web/src/showcase.tsx apps/web/showcase.spec.ts
	@for path in showcase-quality-desktop showcase-quality-mobile; do test -s ".veridex/$$path.png" || exit 1; done

gate-M28:
	@rm -f .veridex/showcase-quality-desktop.png .veridex/showcase-quality-mobile.png
	env -u OPENAI_API_KEY -u GROQ_API_KEY -u VERIDEX_SHOWCASE_GROQ_KEY -u VERIDEX_SHOWCASE_GROQ_FREE_CONFIRMED $(MAKE) gate-M27 evidence-M28
	@echo "M28 OWNER OFFLINE GATE PASSED"

.PHONY: ui-M30 gate-M30
# Isolated presentation fixture checks use the built application and Chromium.
# The inherited gate separately verifies the actual API, database and index.
ui-M30:
	npm --prefix apps/web run build
	apps/web/node_modules/.bin/prettier --check apps/web/src/evidence-model.ts apps/web/src/evidence-reader.tsx apps/web/src/evidence-reader.css apps/web/src/main.tsx apps/web/src/showcase.tsx apps/web/src/showcase.css apps/web/evidence-reader.spec.ts apps/web/m30.playwright.config.ts
	npm --prefix apps/web test -- --config=m30.playwright.config.ts
	@for path in m30-workbook-desktop m30-workbook-mobile m30-email-desktop; do test -s ".veridex/$$path.png" || exit 1; done

gate-M30:
	@rm -f .veridex/m30-workbook-desktop.png .veridex/m30-workbook-mobile.png .veridex/m30-email-desktop.png
	env -u OPENAI_API_KEY -u GROQ_API_KEY -u VERIDEX_SHOWCASE_GROQ_KEY -u VERIDEX_SHOWCASE_GROQ_FREE_CONFIRMED $(MAKE) gate-M28 ui-M30
	@echo "M30 OWNER OFFLINE GATE PASSED"

.PHONY: corpus-M31 gate-M31
corpus-M31:
	$(M07_RUN) mypy src/veridex/corpus31.py src/veridex/corpus31_review.py
	$(M07_RUN) pytest -q tests/test_corpus31.py
	$(M07_RUN) python -m veridex.corpus31 --report .veridex/m31-extraction.json

# Preserve the original corpus, database, Docker, browser and replay gates.
gate-M31: gate-M30 corpus-M31
	@echo "M31 OWNER OFFLINE GATE PASSED; independent label review still required"

.PHONY: review-M31
review-M31:
	$(M07_RUN) mypy src/veridex/corpus31_review.py
	$(M07_RUN) python -m veridex.corpus31_review .veridex/m31-independent-review.json

.PHONY: experiment-M32 gate-M32
experiment-M32:
	$(M07_RUN) mypy src scripts/experiment32.py
	$(M07_RUN) python scripts/experiment32.py

gate-M32: gate-M31 review-M31 experiment-M32
	@echo "M32 OWNER GATE PASSED"

.PHONY: experiment-M33 gate-M33
experiment-M33:
	$(M07_RUN) mypy src scripts/experiment33.py
	$(M07_RUN) python scripts/experiment33.py

gate-M33: gate-M32 experiment-M33
	@echo "M33 OWNER GATE PASSED"

.PHONY: experiment-M34 gate-M34
experiment-M34:
	$(M07_RUN) mypy src scripts/experiment34.py
	$(M07_RUN) python scripts/experiment34.py

gate-M34: gate-M33 experiment-M34
	@echo "M34 OWNER GATE PASSED"

.PHONY: experiment-M35 gate-M35
experiment-M35:
	$(M07_RUN) mypy src scripts/experiment35.py
	$(M07_RUN) python scripts/experiment35.py

gate-M35: gate-M34 experiment-M35
	@echo "M35 OWNER GATE PASSED"

.PHONY: ui-M36 gate-M36
ui-M36:
	apps/web/node_modules/.bin/prettier --check apps/web/src/folio.tsx apps/web/showcase.spec.ts apps/web/src/showcase.tsx apps/web/src/showcase.css apps/web/src/styles.css apps/web/src/demo.css apps/web/src/evidence-reader.css apps/web/src/quality.css
	@for path in showcase-desktop showcase-mobile showcase-quality-desktop workspace-signin-m27 m30-workbook-mobile; do test -s ".veridex/$$path.png" || exit 1; done

gate-M36: gate-M35 ui-M36
	@echo "M36 OWNER GATE PASSED"

.PHONY: experiment-M37 gate-M37
experiment-M37:
	$(M07_RUN) mypy src scripts/experiment37.py tests/test_benchmark37.py
	$(M07_RUN) pytest -q tests/test_benchmark37.py
	$(M07_RUN) python scripts/experiment37.py

gate-M37: gate-M36 experiment-M37

.PHONY: questions-M38 gate-M38
questions-M38:
	$(M07_RUN) mypy src
	$(M07_RUN) pytest -q tests/test_question38.py tests/test_showcase_groq.py tests/test_showcase_answers.py tests/test_private_answers.py

# Groq Free owner qualification is separate and never runs on Actions.
gate-M38: gate-M37 questions-M38

.PHONY: prepare-M39 experiment-M39 gate-M39
prepare-M39:
	$(M07_RUN) python -m veridex.api.semantic

experiment-M39: prepare-M39
	$(M07_RUN) mypy src scripts/experiment37.py scripts/experiment39.py
	$(M07_RUN) pytest -q tests/test_semantic39.py
	$(M07_RUN) python scripts/experiment39.py

gate-M39: prepare-M39 gate-M38 experiment-M39

.PHONY: experiment-M40 gate-M40
experiment-M40:
	$(M07_RUN) mypy src scripts/experiment37.py scripts/experiment39.py scripts/experiment40.py
	$(M07_RUN) pytest -q tests/test_rerank40.py tests/test_semantic39.py
	$(M07_RUN) python scripts/experiment40.py

gate-M40: gate-M39 experiment-M40

.PHONY: claims-M41 gate-M41
claims-M41:
	$(M07_RUN) mypy src scripts/evaluate_showcase_groq.py
	$(M07_RUN) pytest -q tests/test_claims41.py tests/test_showcase_groq.py tests/test_public_showcase.py

gate-M41: gate-M40 claims-M41

.PHONY: finance-M42 gate-M42
finance-M42:
	$(M07_RUN) mypy src
	$(M07_RUN) pytest -q tests/test_financial42.py tests/test_showcase_answers.py

gate-M42: gate-M41 finance-M42

.PHONY: conversation-M43 gate-M43
conversation-M43:
	npm --prefix apps/web run typecheck
	apps/web/node_modules/.bin/prettier --check apps/web/src/follow-up.ts
	$(M07_RUN) mypy src
	$(M07_RUN) pytest -q tests/test_financial42.py tests/test_public_showcase.py

gate-M43: gate-M42 conversation-M43

.PHONY: qualify-M44 gate-M44
qualify-M44: ci-M44
	$(M07_RUN) python scripts/regression44.py

.PHONY: ci-M44
ci-M44:
	$(M07_RUN) mypy src scripts/qualify44.py scripts/regression44.py scripts/fixture44.py
	$(M07_RUN) pytest -q tests/test_reader44.py
	$(M07_RUN) python scripts/qualify44.py development
	$(M07_RUN) python scripts/qualify44.py heldout
	$(M07_RUN) python scripts/qualify44.py challenge
	$(M07_RUN) python scripts/qualify44.py final
	$(M07_RUN) python scripts/regression44.py --generated

gate-M44: gate-M43 qualify-M44

.PHONY: grids-M45 gate-M45
grids-M45:
	$(M07_RUN) mypy src scripts/grids45.py
	$(M07_RUN) pytest -q tests/test_grid45.py

gate-M45: gate-M44 grids-M45
	$(M07_RUN) python scripts/grids45.py

.PHONY: recovery-M46 gate-M46
recovery-M46:
	$(M07_RUN) mypy src
	$(M07_RUN) pytest -q tests/test_recovery46.py tests/test_grid45.py

gate-M46: gate-M45 recovery-M46

.PHONY: archive-M47 gate-M47
archive-M47:
	apps/web/node_modules/.bin/prettier --check apps/web/src/archive.tsx apps/web/workspace.spec.ts
	$(M07_RUN) mypy src
	$(M07_RUN) pytest -q tests/test_archive47.py

gate-M47: gate-M46 archive-M47

.PHONY: compare-M48 gate-M48
compare-M48:
	$(M07_RUN) mypy src
	$(M07_RUN) pytest -q tests/test_archive47.py tests/test_compare48.py

gate-M48: gate-M47 compare-M48

.PHONY: inventory-M49 gate-M49
inventory-M49:
	$(M07_RUN) mypy src scripts/acquire49.py scripts/inventory49.py
	$(M07_RUN) pytest -q tests/test_inventory49.py

gate-M49: gate-M48 inventory-M49
	$(M07_RUN) python scripts/acquire49.py --offline
	$(M07_RUN) python scripts/inventory49.py

.PHONY: compare-M50 gate-M50
compare-M50:
	$(M07_RUN) mypy src
	$(M07_RUN) pytest -q tests/test_compare50.py tests/test_financial42.py tests/test_showcase_answers.py

gate-M50: gate-M49 compare-M50

.PHONY: research-M51 gate-M51
research-M51:
	npm --prefix apps/web run typecheck

gate-M51: gate-M50 research-M51

.PHONY: inspector-M52 gate-M52
inspector-M52:
	npm --prefix apps/web run typecheck

gate-M52: gate-M51 inspector-M52

.PHONY: approval-M53 gate-M53
approval-M53:
	$(M07_RUN) mypy src
	npm --prefix apps/web run typecheck

gate-M53: gate-M52 approval-M53

.PHONY: notebook-M54 gate-M54
notebook-M54:
	apps/web/node_modules/.bin/prettier --check apps/web/src/notebook.tsx
	npm --prefix apps/web run typecheck

gate-M54: gate-M53 notebook-M54

.PHONY: accessibility-M55 gate-M55
accessibility-M55:
	apps/web/node_modules/.bin/prettier --check apps/web/evidence-reader.spec.ts apps/web/src/showcase.tsx apps/web/src/showcase.css

gate-M55: gate-M54 accessibility-M55

.PHONY: isolation-M56 gate-M56
isolation-M56:
	$(M07_RUN) mypy src
	$(M07_RUN) pytest -q tests/test_workspace.py

gate-M56: gate-M55 isolation-M56

.PHONY: scale-M57 gate-M57
scale-M57:
	$(M07_RUN) mypy src scripts/scale57.py
	$(M07_RUN) python scripts/m07_postgres.py scale

gate-M57: gate-M56 scale-M57

.PHONY: readback-M58 gate-M58
readback-M58:
	$(M07_RUN) pytest -q tests/test_release58.py

gate-M58: gate-M57 readback-M58

.PHONY: monitor-M59 gate-M59
monitor-M59:
	apps/web/node_modules/.bin/prettier --check apps/web/src/monitor.tsx
	npm --prefix apps/web run typecheck

gate-M59: gate-M58 monitor-M59

.PHONY: recovery-M60 gate-M60
recovery-M60:
	$(M07_RUN) pytest -q tests/test_recovery60.py
	$(M07_RUN) python -c 'import json; d=json.load(open(".veridex/m35.json")); assert d["restored_originals"]>0 and d["synthetic_quota_restored"] is True'

gate-M60: gate-M59 recovery-M60

.PHONY: architecture-M61 gate-M61
architecture-M61:
	$(M07_RUN) pytest -q tests/test_architecture61.py tests/test_public_showcase.py

gate-M61: gate-M60 architecture-M61

.PHONY: portfolio-M62 gate-M62
portfolio-M62:
	$(M07_RUN) python scripts/portfolio.py

gate-M62: gate-M61 portfolio-M62

.PHONY: case-study-M63 gate-M63
case-study-M63:
	$(M07_RUN) python scripts/portfolio.py

gate-M63: gate-M62 case-study-M63

.PHONY: walkthrough-M64 gate-M64
walkthrough-M64:
	$(M07_RUN) python scripts/portfolio.py

gate-M64: gate-M63 walkthrough-M64

.PHONY: interview-M65 gate-M65
interview-M65:
	$(M07_RUN) python scripts/portfolio.py

gate-M65: gate-M64 interview-M65

.PHONY: release-assessment-M66 gate-M66
release-assessment-M66:
	$(M07_RUN) python scripts/portfolio.py

gate-M66: gate-M65 release-assessment-M66

.PHONY: baseline-M67 gate-M67
baseline-M67:
	$(M07_RUN) mypy src scripts/benchmark67.py scripts/score67.py scripts/check67.py
	$(M07_RUN) python scripts/check67.py

gate-M67: gate-M66 baseline-M67
	$(M07_RUN) python scripts/score67.py .veridex/baseline67.jsonl 7d9d3c0f37bd9231e56aaf2409bc65e8b070d428 | cmp - docs/milestones/evidence/M67.jsonl

.PHONY: intent-M68 gate-M68
intent-M68:
	$(M07_RUN) pytest -q tests/test_intent68.py tests/test_showcase_groq.py tests/test_question38.py

gate-M68: gate-M67 intent-M68
