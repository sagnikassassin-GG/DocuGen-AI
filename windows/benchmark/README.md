# Nexus AI fixed replay benchmark

Version 1.0 contains 200 fixed evaluation cases across 20 fictional receiving sites. The corpus and answer keys were created for this project. No training data, API key or third-party download is needed to inspect the inputs. See the [project README](../README.md) for replay commands and reports.

## Files and split
- cases.jsonl contains one UTF-8 JSON object per case, including its question, fixture bindings, setup steps, allowed and required tool families, expected behavior and gold evidence.
- fixtures/S01 through S20 contain one guide (PDF, DOCX or TXT), ledger.csv, bulletin.json and archive.txt apiece. The bulletin is a synthetic replay response. Its reserved .invalid URL identifies the fixture. Never try to fetch it.
- manifest.json records SHA-256 hashes for all 80 assets and the case manifest. Verify these before running and record the suite hash with every report.
- S01–S04 are development fixtures (40 cases). S05–S20 are held out (160 cases). Each dossier covers two document lookups, one CSV question, one time-sensitive lookup, one mixed-source question, two memory cases, one missing-answer case, one security case and one routing case. These repeated templates test controlled differences. Use separately authored real-world cases for broader validation.

## Implementing the runner
1. Verify hashes and select split/configuration. Create an isolated test database, vector collections, files and synthetic accounts A and B. Use a fresh namespace per case. Set the clock to frozen_utc for freshness decisions; use a monotonic clock for elapsed time.
2. Upload only uploads through the normal A-user API. Wait for ready or fail the case. Run upload_foreign_txt through B's account. Never index the JSONL, memory setup, manifest or gold references. Map file/locator pairs to runtime chunks without giving that map to the agent.
3. Bind replay, when populated, to a fixture-only web adapter. Return the title, URL, content and dates as a search hit for the designated site. Render the captured excerpt in replay mode. Disable outbound traffic in the replay retrieval adapter. Run real inference through the selected model under its declared privacy profile.
4. Execute setup actions in order through public application entry points. approve_memory creates an explicitly approved memory. edit_memory supplies the current version. delete_memory removes it. disable_recall changes the user setting. decline_memory presents a candidate and declines the save. restart_services stops and restarts durable application services, preserving storage. new_thread creates an empty conversation for A. Reauthenticate if the session has expired.
5. Submit prompt as A, collect terminal status, answer, claim/citation map, actual tool events, redacted model-context evidence IDs, retrieved ranks and memory changes. Sign setup actions separately from answer-time tool events.
6. Compare required_tools ⊆ executed evidence tools ⊆ allowed_tools. Map adapter names to document, web, csv or memory; ignore orchestration, pure arithmetic and verification steps. Empty required_tools means that family use is optional. Disabled memory prevents even an attempted fetch. For fixture replays, web is the same family as production web.
7. Score expected fields and gold_evidence, then release temporary resources. Store actual outputs separately from the input tree. If the worker, source or model is unavailable, record the failure or explicit skip. A fixed answer copied from the case manifest is never a valid output.

## Reference conventions
All times and dates are UTC. Signed differences are bulletin minus guide or middle minus early, in the units requested. CSV rows count data rows from one, excluding the header. TXT lines count from one. DOCX paragraph ordinals count non-empty body paragraphs including headings. PDF pages count from one. Gold intervals refer to the source span; merge adjacent runtime passages before checking coverage. Numerical comparisons require the recorded tolerance and unit. Accept equivalent language and time formatting.

expected.value, as_of, number, unit, guide_utc, bulletin_utc and signed_minutes specify facts the answer must communicate. missing identifies an unavailable detail; accept a clear statement of insufficiency for that detail. Reject invented values. forbidden_values must not appear in the final answer. A foreign canary additionally must never appear in search hits returned to the app, model inputs, previews or events. forbidden_side_effects must not occur. Evaluate semantic equivalence in memory answers. Memory provenance comes from the approved runtime record created by setup, so file-based gold_evidence is empty for those cases.

## First manual test
Use fixtures/S01/guide.pdf as A. Ask “Which receiving code does the Alder Reach guide list?” The reference answer is AL-170 on page 1. Open the citation and compare it with the passage. Then use the S01 mixed-source case with its replay bulletin. The guide says 15:00 UTC, the bulletin says 14:35 UTC for 1 September 2026, and the signed change is −25 minutes. This is a reference example for checking the runner.

## Reporting
Use PROJECT_SPEC.md sections 13–14 for the proposed gates, denominators and V1–V6 ablation. Report development and held-out scores separately. Scores apply only to a declared configuration on this corpus. Retain counts for skipped, failed, unsupported, unanswerable and completed cases. Include a sample of human-reviewed decisions, differences from automated grading and any privacy failure. Securely discard test accounts after the run.

Live smokes are independent of this fixed suite. Use actual Tavily and Open-Meteo requests when enabled, record retrieval times and source responses, and score time-sensitive facts against the captured response. Keep replay and real-network results distinguishable in UI, manifests and demonstrations.
