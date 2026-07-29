"""
Research evaluation runner.

Orchestrates all metrics for a completed research job and stores results
in the database. Can also run in CLI mode against the benchmark dataset.

Usage:
    # Evaluate a single job
    evaluator = ResearchEvaluator(db_session)
    await evaluator.evaluate_job(job_id)

    # Run benchmark suite
    python -m evaluation.evaluator --run-benchmark
"""

import asyncio
import json
import sys
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import EvaluationResult, JobStatus, ResearchJob
from core.observability import get_logger
from evaluation.metrics import (
    compute_accuracy_against_facts,
    compute_citation_quality,
    compute_cost,
)

logger = get_logger(__name__)

BENCHMARK_DATASET_PATH = Path(__file__).parent / "benchmark_dataset.json"
BASELINE_PATH = Path(__file__).parent / "baseline.json"


class ResearchEvaluator:
    """
    Evaluates completed research jobs across all quality metrics.
    """

    def __init__(self, session: AsyncSession):
        self.session = session

    async def evaluate_job(self, job_id: str) -> EvaluationResult | None:
        """
        Run all evaluation metrics on a completed research job.

        Args:
            job_id: The research job ID to evaluate.

        Returns:
            EvaluationResult ORM object, or None if job not found/incomplete.
        """
        # Fetch job
        result = await self.session.execute(select(ResearchJob).where(ResearchJob.id == job_id))
        job = result.scalar_one_or_none()

        if not job:
            logger.warning("Job not found for evaluation", job_id=job_id)
            return None

        if job.status != JobStatus.COMPLETED or not job.result:
            logger.warning("Job not completed, skipping evaluation", job_id=job_id, status=job.status)
            return None

        logger.info("Evaluating job", job_id=job_id, query=job.query[:100])

        # --- Citation Quality ---
        citation_result = await compute_citation_quality(
            query=job.query,
            report=job.result,
        )

        # --- Latency (from stored step timings) ---
        step_timings = job.step_timings or {}
        total_latency = step_timings.get("total_seconds", 0)

        # --- Cost ---
        cost_result = compute_cost(
            model="ollama/deepseek-r1:7b",
            prompt_tokens=job.prompt_tokens or 0,
            completion_tokens=job.completion_tokens or 0,
        )

        # --- Create evaluation result ---
        eval_result = EvaluationResult(
            job_id=job_id,
            citation_quality_score=citation_result["score"],
            total_latency_seconds=total_latency,
            search_latency_seconds=step_timings.get("search", None),
            analysis_latency_seconds=step_timings.get("analysis", None),
            writing_latency_seconds=step_timings.get("writing", None),
            cost_per_report_usd=cost_result["total_cost_usd"],
            citation_details=citation_result,
            accuracy_details=None,  # Populated when benchmark facts available
        )

        self.session.add(eval_result)
        await self.session.flush()

        logger.info(
            "Evaluation completed",
            job_id=job_id,
            citation_quality=citation_result["score"],
            latency_seconds=total_latency,
            cost_usd=cost_result["total_cost_usd"],
        )

        return eval_result


async def run_benchmark():
    """
    Run the evaluation benchmark suite.

    Loads queries from benchmark_dataset.json, runs them through the
    research pipeline, evaluates results, and compares against baseline.
    """
    from agents import run_research

    if not BENCHMARK_DATASET_PATH.exists():
        logger.error("Benchmark dataset not found", path=str(BENCHMARK_DATASET_PATH))
        print(f"Error: Benchmark dataset not found at {BENCHMARK_DATASET_PATH}")
        sys.exit(1)

    with open(BENCHMARK_DATASET_PATH) as f:
        benchmark_data = json.load(f)

    # Load baseline for comparison
    baseline = {}
    if BASELINE_PATH.exists():
        with open(BASELINE_PATH) as f:
            baseline = json.load(f)

    print(f"\n{'=' * 60}")
    print("  Research Quality Benchmark")
    print(f"  {len(benchmark_data['queries'])} queries | Baseline: {'loaded' if baseline else 'none'}")
    print(f"{'=' * 60}\n")

    results = []

    for i, item in enumerate(benchmark_data["queries"], 1):
        query = item["query"]
        expected_facts = item.get("expected_facts", [])
        difficulty = item.get("difficulty", "medium")

        print(f"[{i}/{len(benchmark_data['queries'])}] {difficulty.upper()}: {query[:60]}...")

        try:
            # Run research
            import time

            start = time.perf_counter()
            report = run_research(query)
            latency = time.perf_counter() - start

            # Evaluate accuracy
            accuracy = compute_accuracy_against_facts(report, expected_facts)

            # Evaluate citations
            citation_quality = await compute_citation_quality(query, report)

            result = {
                "query": query,
                "difficulty": difficulty,
                "accuracy_score": accuracy["score"],
                "citation_quality_score": citation_quality["score"],
                "latency_seconds": round(latency, 2),
                "matched_facts": accuracy["matched_facts"],
                "missed_facts": accuracy["missed_facts"],
                "total_citations": citation_quality["total_citations"],
            }
            results.append(result)

            print(
                f"  ✓ Accuracy: {accuracy['score']:.1%} | Citations: {citation_quality['score']:.1%} | Latency: {latency:.1f}s"
            )

        except Exception as e:
            print(f"  ✗ Failed: {e}")
            results.append({"query": query, "error": str(e)})

    # Summary
    successful = [r for r in results if "error" not in r]
    if successful:
        avg_accuracy = sum(r["accuracy_score"] for r in successful) / len(successful)
        avg_citation = sum(r["citation_quality_score"] for r in successful) / len(successful)
        avg_latency = sum(r["latency_seconds"] for r in successful) / len(successful)

        print(f"\n{'=' * 60}")
        print("  RESULTS SUMMARY")
        print(f"{'=' * 60}")
        print(f"  Queries run:        {len(successful)}/{len(results)}")
        print(f"  Avg Accuracy:       {avg_accuracy:.1%}")
        print(f"  Avg Citation Score: {avg_citation:.1%}")
        print(f"  Avg Latency:        {avg_latency:.1f}s")

        if baseline:
            print("\n  vs BASELINE:")
            b_acc = baseline.get("avg_accuracy", 0)
            b_cit = baseline.get("avg_citation_quality", 0)
            b_lat = baseline.get("avg_latency_seconds", 0)
            print(
                f"  Accuracy:  {avg_accuracy:.1%} vs {b_acc:.1%} ({'+' if avg_accuracy > b_acc else ''}{(avg_accuracy - b_acc) * 100:.1f}pp)"
            )
            print(
                f"  Citations: {avg_citation:.1%} vs {b_cit:.1%} ({'+' if avg_citation > b_cit else ''}{(avg_citation - b_cit) * 100:.1f}pp)"
            )
            print(f"  Latency:   {avg_latency:.1f}s vs {b_lat:.1f}s")

        print(f"{'=' * 60}\n")

    # Save results
    output_path = Path(__file__).parent / "benchmark_results.json"
    with open(output_path, "w") as f:
        json.dump(
            {
                "results": results,
                "summary": {
                    "avg_accuracy": avg_accuracy if successful else 0,
                    "avg_citation_quality": avg_citation if successful else 0,
                    "avg_latency_seconds": avg_latency if successful else 0,
                    "total_queries": len(results),
                    "successful_queries": len(successful),
                },
            },
            f,
            indent=2,
        )
    print(f"Results saved to {output_path}")


if __name__ == "__main__":
    if "--run-benchmark" in sys.argv:
        asyncio.run(run_benchmark())
    else:
        print("Usage: python -m evaluation.evaluator --run-benchmark")
