"""Versioned system prompts (TR-AI-04): ``ai/prompts/{task}.v{n}.md`` with ``{placeholders}``.
The version string (e.g. ``analysis.v1``) is stored on every output row. Placeholders take
trusted business settings only; customer and knowledge text go in the contents."""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

PROMPTS = Path(__file__).parent / "prompts"
PLACEHOLDER = re.compile(r"\{([a-z_]+)\}")
# suggest.v2: reuse KNOWN GAPS labels (C-034). suggest.v3: small talk (a greeting, thanks, goodbye
# or "ok") is answered without knowledge and states no business fact (C-062;
# docs/ai-eval-log.md). suggest.v4 (Bedrock model test, 2026-12-15): asking for a human, holidays
# the hours don't name, a rule the request can't meet, no invented names, the customer's script.
# comment_analysis and post_summary: TR-AI-11 (T6.2).
CURRENT = {
    "analysis": 1,
    "suggest": 4,
    "summary": 2,
    "comment_reply": 1,  # C-241: AI suggest in the comment reply box
    "comment_analysis": 2,  # v2: platform-neutral (YouTube comments, YT4)
    "post_summary": 1,
    # The composer's Write with AI and Suggest hashtags (FR-PUB-02, T7.4).
    "caption": 1,
    "hashtags": 1,
    # Ask Amplychat's planner and report (TR-AGT-02, TA.2). agent.v2: the TA.6 eval (the
    # member's role, answering the question asked, brackets only for citations, drafted text only
    # from results; docs/ai-eval-log.md). agent.v3 (GR-38): compare_periods for period
    # comparisons, and, with visuals on, a line that a visual shows the figures. agent.v4
    # (GR-36): flows and segments may be proposed for approval; a proposal is never "done".
    # agent.v5 (C-224): which tool for which question, and no derived numbers, for Kimi K2.5.
    # agent.v6 (C-231): the rule about changes is a placeholder, filled by the workspace's mode
    # (read only: as v5; read and write: the change tools and their approval cards).
    "agent": 6,
    # summary.v2: a concrete next step from the conversation and the knowledge the latest draft
    # used; polish.v1: the composer's AI Polish (C-063).
    "polish": 1,
    # address.v1 (C-218): a customer's reply read into an order's delivery address fields.
    "address": 1,
    # brand_profile.v1 (GR-49): the AI settings drafted from the website and captions.
    "brand_profile": 1,
}


@dataclass(frozen=True)
class Prompt:
    task: str
    version: str  # "analysis.v1"
    template: str

    def render(self, **values: str) -> str:
        """Fill every placeholder; a missing value is an error, an unused one is ignored."""

        def fill(match: re.Match[str]) -> str:
            name = match.group(1)
            if name not in values:
                raise KeyError(f"{self.version} needs {{{name}}}")
            return values[name]

        return PLACEHOLDER.sub(fill, self.template).strip()


@lru_cache
def load(task: str, version: int | None = None) -> Prompt:
    n = version or CURRENT[task]
    path = PROMPTS / f"{task}.v{n}.md"
    return Prompt(task=task, version=f"{task}.v{n}", template=path.read_text(encoding="utf-8"))
