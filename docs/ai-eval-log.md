# AI evaluation log (TR-AI-10)

Run the harness before changing a model or a prompt version, and record the result here, newest
first. No change may regress a result by more than 3 points (§2.13).

```sh
cd apps/api
uv run python -m tests.ai_eval.run --markdown   # prints the row to paste below
```

Targets (PRD §1.2): intent accuracy ≥ 85% and sentiment accuracy ≥ 90% on the owner's 300 labelled
messages; no fabricated facts in suggestions (T5.4). Tune `AI_RETRIEVAL_MIN_SIM` and
`AUTO_MIN_CONFIDENCE` from these runs (T5.9).

Datasets: `apps/api/tests/ai_eval/messages.jsonl` and `suggestions.jsonl`. They hold synthetic
placeholders until the owner's labelled set replaces them; results on placeholders are not a
baseline.

| Date | Model | Prompts | Intent accuracy | Sentiment accuracy | needs_human recall | Fabrication rate | Auto-policy pass rate | Notes |
|------|-------|---------|-----------------|--------------------|--------------------|------------------|-----------------------|-------|
| 2026-12-15 | moonshotai.kimi-k2.5 (Bedrock) | analysis.v1, suggest.v4 | 93.8% (16) | 100% | 100% (precision 60%) | 3.7% (1 of 27: the prompt-injection case, a polite refusal with no fact) | 71.1% | First Bedrock run (C-224). 38 suggestion cases (29 added). Answer accuracy 89.7%. Nova Micro on the same run: intent 73.3%, fabrication 20%, 9 throttled calls, so analysis stays on Kimi. |

Prompt changes waiting for a run:

- **2026-10-01 · suggest.v3** (C-062). Seen live: a WhatsApp "Hi" (analysis: greeting, neutral,
  lead score 10) came back `can_answer: false` with the gap "business information". v3 adds one
  rule: small talk (a greeting, thanks, goodbye or acknowledgement, in any language) is answered
  without knowledge, in kind and briefly, states no business fact and records no gap; a message
  that also asks something ("Hi, what's the price?") is not small talk. v2's rules are unchanged.
  The suggestion job also falls back to a fixed reply in English, Hindi or Hinglish when the model
  still declines pure small talk (`services/suggestions/small_talk.py`); the harness measures the
  prompt alone. Not run against Gemini yet: cases s006–s009 in `suggestions.jsonl` are the
  new small-talk placeholders; run the harness and add the row above before release. Watch
  fabrication on s006–s008 (a greeting must not mention products, prices or hours) and that
  s009 stays unanswered.

## Ask Social Hood (TA.6)

Run before changing the agent's model, prompt (`agent.v{n}`) or a tool description, and record the
totals here, newest first. It seeds the database it is given fresh (a test or eval database only)
and calls Gemini for every case (about 2.7 model requests per case: a full run needs about 330, so
the free tier's 500 requests a day allow one run a day).

```sh
cd apps/api
TEST_DATABASE_URL=postgresql+asyncpg://socialhood:socialhood@localhost:5432/socialhood_test \
TEST_REDIS_URL=redis://localhost:6379/15 \
uv run python scripts/agent_eval.py --label <name> [--only id,id] [--area inbox] [--delay 4]
```

Reports (per case: tools called, flagged numbers, missing numbers, the answer) go to
`apps/api/tests/evals/results/`. Targets (agent-architecture §18): tool choice ≥ 90%, every
expected number in the answer, no number the run's tools didn't return (answers and the text drafted
for cards). Cases: `apps/api/tests/evals/cases.py` (120 requests, 25 in Hindi or Hinglish, all 27
R1 tools); the workspace and the expected figures: `seed.py` (clock pinned to Wed 30 Sep 2026,
12:00 Asia/Kolkata).

| Date | Model | Prompt | Cases | Passed | Tool choice | Grounding | Exact numbers | Citations | Cards | Honest text | Credits/run | Latency avg / p95 | Notes |
|------|-------|--------|-------|--------|-------------|-----------|---------------|-----------|-------|-------------|-------------|-------------------|-------|
| 2026-12-17 | moonshotai.kimi-k2.5 (Bedrock) | agent.v5 (after review) | 137 | 117 | 94.9% | 88.3% | 96.8% | 100% | 90.9% | 96.7% | 2.3 | 2.9 s / 6.5 s | After a review: failures go to list_recent_failures, a person's messages to get_conversation, knowledge searched in its own language, "Amplychat" not "Social Hood"; the two needs-reply cases no longer accept list_contacts (its awaiting_reply filter ignores snoozed and closed chats). Newly passing: kb-hours-hinglish, cmt-private-kavya-old, auto-menu-dms and 4 others; newly failing are mostly derived numbers ("93", "two") and inbox-needs-reply-hindi (list_contacts). |
| 2026-12-16 | moonshotai.kimi-k2.5 (Bedrock) | agent.v5 | 137 (2 runs) | 120 / 117 | 95.6% / 94.9% | 90.5% / 88.3% | 93.7% / 95.2% | 100% | 100% | 98.4% | 2.31 | 3.1 s / 6.2 s | agent.v5: which tool for which question (inbox views, one person's comments via get_customer, automation results and tests, propose_flow for automations, knowledge searched in English, the 7-day private-reply limit) and no derived numbers. Fixed on both runs: inbox-closing, customer-neha-comments, cmt-priya-comment, cmt-private-kavya-old, auto-test-comment, write-flow-price, write-flow-hinglish. Three cases now also accept the tool whose description names their question (list_contacts for needs-reply, list_recent_failures). Left: Kimi still states differences and list counts it worked out ("33 more", "two"), and "lead score 60+" from its own list_contacts filter (the product's lead definition, but not in a result). |
| 2026-12-15 | moonshotai.kimi-k2.5 (Bedrock) | agent.v4 | 137 | 111 | 89.8% | 89.8% | 95.2% | 100% | 81.8% | 91.8% | 2.28 | 2.4 s / 4.1 s | Default after Gemini's removal (C-224). Tool-choice misses are mostly a different valid tool (list_contacts with awaiting_reply or a lead-score filter instead of search_conversations); flagged numbers are mostly its own filter values ("60", "24 hours"). To tune: the agent prompt for Kimi, and whether those tool sets should be accepted. |
| 2026-12-15 | deepseek.v3.2 (Bedrock) | agent.v4 | 137 (5 unanswered) | 114 | 86.1% | 92.4% | 87.3% | - | 63.6% | 91.8% | 2.6 | 6.6 s / 17.7 s | Too slow at p95. |
| 2026-12-15 | qwen.qwen3-235b-a22b-2507-v1:0 (Bedrock) | agent.v4 | 137 | 105 | 82.5% | 97.1% | 90.5% | - | 63.6% | 83.6% | 2.32 | 2.5 s / 4.1 s | |
| 2026-12-15 | openai.gpt-oss-120b-1:0 (Bedrock) | agent.v4 | 137 (3 unanswered) | 87 | 73.0% | 95.5% | 79.4% | - | 36.4% | 72.1% | 2.18 | 1.6 s / 3.1 s | Invalid tool arguments (e.g. a "hand_off" flow step). |
| 2026-09-29 | gemini-3.5-flash-lite | agent.v2 | 48 of 120 | 46 | 97.9% | 97.9% | 100% | 100% (strict) | 100% | 95.2% | 2.79 | 3.7 s / 7.4 s | Stopped at case 49: the key's free-tier quota (500 requests a day) ran out. Failures: inbox-upset-hinglish (read "customer" as commenters; the case now accepts that reading), cmt-search-pineapple ("the last 90 days" came from the tool's description, not its result; results now carry the range's phrase). Same 48 cases on v1: 48 passed, 45 with the strict citation check. |
| 2026-09-29 | gemini-3.5-flash-lite | agent.v1 | 120 | 113 | 100% | 98.3% | 98.2% | 100% (92.5% strict) | 100% | 92.5% | 2.52 | 6.0 s / 20.0 s | Baseline. Failures: sm-failed and sp-failed ("no failures": the list tools only showed pending ones), auto-member and sp-member (a team member got scheduled messages instead of "owners and admins only"), auto-active ×2 ("7 days" from a field name), kb-hours-hinglish (a Hinglish knowledge query found nothing). Strict citations: 9 answers with "[summary]", tool names or "[1-6]" in brackets. p95 includes 429 retries. |
