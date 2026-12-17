# Track 7E.1 algorithm comparison

See `reports/track7e1_algorithm_comparison.json` for each arm and budget, `reports/track7e1_ablation.json` for paired differences, and `reports/track7e1_performance.json` for measured throughput.

The runner uses production candidate generation, APMS, Hybrid and Track 6C preparation; only evaluation is simulated. Track 6C uses a native baseline in these scenarios. Challengers query the same finite evaluator. Unavailable frozen policies are excluded, not impersonated.

Run `python -m benchmarks.track7e1.benchmark --instances 3 --output PATH`; summarize with `python -m benchmarks.track7e1.summarize PATH`. Exact means exact within the enumerated synthetic domain, not across all manufacturing configurations. Regret is undefined without an eligible reference or selected candidate; the report keeps those denominators separate.
