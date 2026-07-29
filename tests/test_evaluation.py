"""
Evaluation metrics tests.

Tests metric calculation logic with known inputs/outputs.
"""

from unittest.mock import AsyncMock, patch

import pytest


class TestURLExtraction:
    def test_extract_urls(self):
        from evaluation.metrics import extract_urls

        text = (
            "Visit https://example.com and http://test.org/page for more info. "
            "Also see https://api.example.com/v1/docs."
        )
        urls = extract_urls(text)
        assert len(urls) == 3
        assert "https://example.com" in urls
        assert "http://test.org/page" in urls

    def test_extract_urls_no_urls(self):
        from evaluation.metrics import extract_urls

        urls = extract_urls("No URLs in this text at all.")
        assert len(urls) == 0

    def test_extract_urls_duplicates(self):
        from evaluation.metrics import extract_urls

        text = "See https://example.com and https://example.com again"
        urls = extract_urls(text)
        assert len(urls) == 1  # Deduplication


class TestAccuracyMetrics:
    def test_accuracy_all_facts_present(self):
        from evaluation.metrics import compute_accuracy_against_facts

        report = "CRISPR is a gene editing technique that uses guide RNA to direct the Cas9 protein to cut DNA."
        facts = ["gene editing", "guide RNA", "Cas9"]
        result = compute_accuracy_against_facts(report, facts)

        assert result["score"] == 1.0
        assert len(result["matched_facts"]) == 3
        assert len(result["missed_facts"]) == 0

    def test_accuracy_partial_match(self):
        from evaluation.metrics import compute_accuracy_against_facts

        report = "CRISPR is a gene editing technology."
        facts = ["gene editing", "guide RNA", "Cas9", "DNA"]
        result = compute_accuracy_against_facts(report, facts)

        assert result["score"] == 0.25  # 1/4
        assert "gene editing" in result["matched_facts"]
        assert "guide RNA" in result["missed_facts"]

    def test_accuracy_no_facts_provided(self):
        from evaluation.metrics import compute_accuracy_against_facts

        result = compute_accuracy_against_facts("Some report", [])
        assert result["score"] == 1.0

    def test_accuracy_case_insensitive(self):
        from evaluation.metrics import compute_accuracy_against_facts

        report = "Machine Learning is important."
        facts = ["machine learning"]
        result = compute_accuracy_against_facts(report, facts)

        assert result["score"] == 1.0


class TestCostMetrics:
    def test_cost_local_model(self):
        from evaluation.metrics import compute_cost

        result = compute_cost("ollama/deepseek-r1:7b", 1000, 500)
        assert result["total_cost_usd"] == 0.0  # Local model is free
        assert result["total_tokens"] == 1500

    def test_cost_paid_model(self):
        from evaluation.metrics import compute_cost

        result = compute_cost("gpt-4o", 1000, 500)
        assert result["total_cost_usd"] > 0
        assert result["prompt_cost_usd"] > 0
        assert result["completion_cost_usd"] > 0

    def test_cost_unknown_model(self):
        from evaluation.metrics import compute_cost

        result = compute_cost("unknown-model", 1000, 500)
        assert result["total_cost_usd"] == 0.0


class TestLatencyTracker:
    def test_latency_tracking(self):
        import time

        from evaluation.metrics import LatencyTracker

        tracker = LatencyTracker()

        with tracker.track("search"):
            time.sleep(0.01)  # 10ms

        with tracker.track("analysis"):
            time.sleep(0.01)

        metrics = tracker.get_metrics()
        assert "total_seconds" in metrics
        assert metrics["total_seconds"] > 0
        assert "search" in metrics["stages"]
        assert "analysis" in metrics["stages"]
        assert metrics["bottleneck"] in ["search", "analysis"]


class TestCitationQuality:
    @pytest.mark.asyncio
    async def test_no_citations(self):
        from evaluation.metrics import compute_citation_quality

        result = await compute_citation_quality(
            "What is AI?",
            "AI is artificial intelligence. It's very important.",
        )
        assert result["score"] == 0.0
        assert result["total_citations"] == 0

    @pytest.mark.asyncio
    async def test_with_unreachable_citations(self):
        from evaluation.metrics import compute_citation_quality

        with patch("evaluation.metrics.check_url_reachable", new_callable=AsyncMock) as mock_check:
            mock_check.return_value = False

            result = await compute_citation_quality(
                "What is AI?",
                "AI is important. Source: https://fake-url-1.example.com https://fake-url-2.example.com",
            )
            assert result["reachability_rate"] == 0.0

    @pytest.mark.asyncio
    async def test_with_reachable_citations(self):
        from evaluation.metrics import compute_citation_quality

        with patch("evaluation.metrics.check_url_reachable", new_callable=AsyncMock) as mock_check:
            mock_check.return_value = True

            report = (
                "AI is artificial intelligence. https://example.com/ai It uses neural networks. https://example.com/nn "
            )
            result = await compute_citation_quality("What is AI?", report)
            assert result["reachability_rate"] == 1.0
            assert result["score"] > 0
