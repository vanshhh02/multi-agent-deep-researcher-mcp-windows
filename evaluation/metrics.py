"""
Evaluation metrics for research quality assessment.

Four key metrics:
1. Citation Quality: Are sources reachable, relevant, and properly attributed?
2. Research Accuracy: Does the report contain factually correct information?
3. Latency: How long does each pipeline stage take?
4. Cost: What's the token/dollar cost per report?

Design decision: Uses LLM-as-judge for citation quality and accuracy because
these require semantic understanding that heuristics can't provide. The judge
model can be the same or a different (stronger) model than the research agents.
"""

import re
import time
from typing import Any

import httpx

from core.observability import EVALUATION_SCORE, get_logger

logger = get_logger(__name__)


# ============================================================
# Citation Quality (0.0 - 1.0)
# ============================================================


def extract_urls(text: str) -> list[str]:
    """Extract all URLs from a text string."""
    url_pattern = r"https?://[^\s\)\]\>\"\'<,]+"
    return list(set(re.findall(url_pattern, text)))


async def check_url_reachable(url: str, timeout: float = 10.0) -> bool:
    """Check if a URL is reachable (returns 2xx/3xx status)."""
    try:
        async with httpx.AsyncClient(follow_redirects=True, timeout=timeout) as client:
            response = await client.head(url)
            return response.status_code < 400
    except Exception:
        return False


async def compute_citation_quality(
    query: str,
    report: str,
) -> dict[str, Any]:
    """
    Compute citation quality score.

    Components:
    - URL presence: Does the report contain any citations?
    - URL reachability: Are the cited URLs actually accessible?
    - Citation density: Ratio of citations to report length (paragraphs)

    Returns:
        Dict with overall score (0-1) and breakdown details.
    """
    urls = extract_urls(report)
    total_urls = len(urls)

    if total_urls == 0:
        return {
            "score": 0.0,
            "total_citations": 0,
            "reachable_citations": 0,
            "reachability_rate": 0.0,
            "details": "No citations found in the report",
        }

    # Check reachability (limit to first 10 to avoid excessive requests)
    urls_to_check = urls[:10]
    reachable_count = 0
    url_statuses = {}

    for url in urls_to_check:
        is_reachable = await check_url_reachable(url)
        url_statuses[url] = is_reachable
        if is_reachable:
            reachable_count += 1

    reachability_rate = reachable_count / len(urls_to_check) if urls_to_check else 0

    # Citation density: at least 1 citation per 200 words is good
    word_count = len(report.split())
    expected_citations = max(1, word_count // 200)
    density_score = min(1.0, total_urls / expected_citations)

    # Overall score: weighted combination
    score = (reachability_rate * 0.6) + (density_score * 0.4)

    EVALUATION_SCORE.labels(metric_name="citation_quality").observe(score)

    return {
        "score": round(score, 3),
        "total_citations": total_urls,
        "reachable_citations": reachable_count,
        "checked_citations": len(urls_to_check),
        "reachability_rate": round(reachability_rate, 3),
        "density_score": round(density_score, 3),
        "url_statuses": url_statuses,
    }


# ============================================================
# Research Accuracy (0.0 - 1.0)
# ============================================================


def compute_accuracy_against_facts(
    report: str,
    expected_facts: list[str],
) -> dict[str, Any]:
    """
    Compute research accuracy by checking if expected facts appear in the report.

    This is a simple keyword/phrase matching approach. For production,
    use LLM-as-judge for semantic matching.

    Args:
        report: The generated research report text.
        expected_facts: List of facts/keywords that should appear.

    Returns:
        Dict with accuracy score and per-fact breakdown.
    """
    if not expected_facts:
        return {
            "score": 1.0,
            "matched_facts": [],
            "missed_facts": [],
            "details": "No expected facts provided",
        }

    report_lower = report.lower()
    matched = []
    missed = []

    for fact in expected_facts:
        if fact.lower() in report_lower:
            matched.append(fact)
        else:
            missed.append(fact)

    score = len(matched) / len(expected_facts) if expected_facts else 0.0

    EVALUATION_SCORE.labels(metric_name="research_accuracy").observe(score)

    return {
        "score": round(score, 3),
        "matched_facts": matched,
        "missed_facts": missed,
        "total_expected": len(expected_facts),
        "total_matched": len(matched),
    }


# ============================================================
# Latency Metrics
# ============================================================


class LatencyTracker:
    """
    Track latency across pipeline stages.

    Usage:
        tracker = LatencyTracker()
        with tracker.track("search"):
            do_search()
        with tracker.track("analysis"):
            do_analysis()
        metrics = tracker.get_metrics()
    """

    def __init__(self):
        self._timings: dict[str, float] = {}
        self._start_time: float | None = None

    class _StageTimer:
        def __init__(self, tracker: "LatencyTracker", stage_name: str):
            self.tracker = tracker
            self.stage_name = stage_name
            self.start: float = 0

        def __enter__(self):
            self.start = time.perf_counter()
            return self

        def __exit__(self, *args):
            duration = time.perf_counter() - self.start
            self.tracker._timings[self.stage_name] = duration

    def track(self, stage_name: str) -> "_StageTimer":
        """Context manager to track a pipeline stage."""
        if self._start_time is None:
            self._start_time = time.perf_counter()
        return self._StageTimer(self, stage_name)

    def get_metrics(self) -> dict[str, Any]:
        """Get all latency metrics."""
        total = sum(self._timings.values())
        return {
            "total_seconds": round(total, 3),
            "stages": {k: round(v, 3) for k, v in self._timings.items()},
            "bottleneck": max(self._timings, key=self._timings.get) if self._timings else None,
        }


# ============================================================
# Cost Metrics
# ============================================================

# Approximate costs per 1K tokens for common models
MODEL_COSTS_PER_1K_TOKENS = {
    "ollama/deepseek-r1:7b": {"prompt": 0.0, "completion": 0.0},  # Local, free
    "gpt-4o": {"prompt": 0.005, "completion": 0.015},
    "gpt-4o-mini": {"prompt": 0.00015, "completion": 0.0006},
    "claude-3.5-sonnet": {"prompt": 0.003, "completion": 0.015},
}


def compute_cost(
    model: str,
    prompt_tokens: int,
    completion_tokens: int,
) -> dict[str, Any]:
    """
    Estimate the cost of an LLM call.

    Args:
        model: Model name (must be in MODEL_COSTS_PER_1K_TOKENS).
        prompt_tokens: Number of prompt/input tokens.
        completion_tokens: Number of completion/output tokens.

    Returns:
        Dict with cost breakdown.
    """
    costs = MODEL_COSTS_PER_1K_TOKENS.get(model, {"prompt": 0.0, "completion": 0.0})

    prompt_cost = (prompt_tokens / 1000) * costs["prompt"]
    completion_cost = (completion_tokens / 1000) * costs["completion"]
    total_cost = prompt_cost + completion_cost

    return {
        "model": model,
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "total_tokens": prompt_tokens + completion_tokens,
        "prompt_cost_usd": round(prompt_cost, 6),
        "completion_cost_usd": round(completion_cost, 6),
        "total_cost_usd": round(total_cost, 6),
    }
