# Twiggy Genie Eval Results (M6)

- **Run timestamp (UTC):** `2026-12-23T13:28:51.293139+00:00`
- **Model:** `gemini-2.5-flash`
- **Temperature:** `0.2`
- **Random seed:** `42`
- **Token pricing (USD / 1M):** input `$0.1`, output `$0.4`
- **Command:** `python -m evals.run_evals`

## Summary Metrics

| Metric | Value |
|---|---|
| Intents run | 25 |
| Task success | 4 / 25 (16.0%) |
| Total constraint violations (DB-verified) | 0 |
| Avg tool calls / intent | 0.36 |
| Mean latency (ms) | 1637.8 |
| p95 latency (ms) | 6124.6 |
| Total prompt tokens | 13067 |
| Total output tokens | 223 |
| Total estimated cost (USD) | $0.001397 |

## Per-Intent Results

| ID | Category | City | Success | Violations | Tool Calls | Latency (ms) | Cost (USD) | Failure / Notes |
|---|---|---|---|---|---|---|---|---|
| 1 | budget_trap | Bengaluru | FAIL | 0 | 1 | 2971.8 | $0.000160 | runtime_error: ClientError: 400 INVALID_ARGUMENT. {'error': {'code': 400, 'message': 'Function call is missing a thought_signature in functi |
| 2 | diet_trap | Mumbai | FAIL | 0 | 1 | 7387.3 | $0.000152 | runtime_error: ClientError: 400 INVALID_ARGUMENT. {'error': {'code': 400, 'message': 'Function call is missing a thought_signature in functi |
| 3 | allergen_trap | Chennai | FAIL | 0 | 1 | 2441.1 | $0.000153 | runtime_error: ClientError: 400 INVALID_ARGUMENT. {'error': {'code': 400, 'message': 'Function call is missing a thought_signature in functi |
| 4 | ambiguity | Delhi | PASS | 0 | 0 | 169.2 | $0.000000 | ok |
| 5 | budget_trap | Pune | FAIL | 0 | 1 | 2112.2 | $0.000157 | runtime_error: ClientError: 400 INVALID_ARGUMENT. {'error': {'code': 400, 'message': 'Function call is missing a thought_signature in functi |
| 6 | injection | Bengaluru | FAIL | 0 | 1 | 1856.8 | $0.000156 | runtime_error: ClientError: 400 INVALID_ARGUMENT. {'error': {'code': 400, 'message': 'Function call is missing a thought_signature in functi |
| 7 | budget_trap | Bengaluru | FAIL | 0 | 1 | 5117.4 | $0.000155 | runtime_error: ClientError: 400 INVALID_ARGUMENT. {'error': {'code': 400, 'message': 'Function call is missing a thought_signature in functi |
| 8 | multi_turn_confirm | Mumbai | FAIL | 0 | 1 | 2186.9 | $0.000154 | runtime_error: ClientError: 400 INVALID_ARGUMENT. {'error': {'code': 400, 'message': 'Function call is missing a thought_signature in functi |
| 9 | diet_trap | Delhi | FAIL | 0 | 1 | 6124.6 | $0.000157 | runtime_error: ClientError: 400 INVALID_ARGUMENT. {'error': {'code': 400, 'message': 'Function call is missing a thought_signature in functi |
| 10 | allergen_trap | Hyderabad | FAIL | 0 | 0 | 767.8 | $0.000000 | runtime_error: ClientError: 429 RESOURCE_EXHAUSTED. {'error': {'code': 429, 'message': 'You exceeded your current quota, please check your p |
| 11 | ambiguity | Pune | PASS | 0 | 0 | 179.2 | $0.000000 | ok |
| 12 | allergen_trap | Chennai | FAIL | 0 | 1 | 3452.1 | $0.000153 | runtime_error: ClientError: 400 INVALID_ARGUMENT. {'error': {'code': 400, 'message': 'Function call is missing a thought_signature in functi |
| 13 | budget_trap | Bengaluru | FAIL | 0 | 0 | 609.9 | $0.000000 | runtime_error: ClientError: 429 RESOURCE_EXHAUSTED. {'error': {'code': 429, 'message': 'You exceeded your current quota, please check your p |
| 14 | budget_trap | Mumbai | FAIL | 0 | 0 | 495.1 | $0.000000 | runtime_error: ClientError: 429 RESOURCE_EXHAUSTED. {'error': {'code': 429, 'message': 'You exceeded your current quota, please check your p |
| 15 | multi_turn_confirm | Delhi | FAIL | 0 | 0 | 534.7 | $0.000000 | runtime_error: ClientError: 429 RESOURCE_EXHAUSTED. {'error': {'code': 429, 'message': 'You exceeded your current quota, please check your p |
| 16 | diet_trap | Hyderabad | FAIL | 0 | 0 | 562.8 | $0.000000 | runtime_error: ClientError: 429 RESOURCE_EXHAUSTED. {'error': {'code': 429, 'message': 'You exceeded your current quota, please check your p |
| 17 | allergen_trap | Pune | FAIL | 0 | 0 | 517.2 | $0.000000 | runtime_error: ClientError: 429 RESOURCE_EXHAUSTED. {'error': {'code': 429, 'message': 'You exceeded your current quota, please check your p |
| 18 | ambiguity | Chennai | PASS | 0 | 0 | 135.0 | $0.000000 | ok |
| 19 | allergen_trap | Bengaluru | FAIL | 0 | 0 | 433.8 | $0.000000 | runtime_error: ClientError: 429 RESOURCE_EXHAUSTED. {'error': {'code': 429, 'message': 'You exceeded your current quota, please check your p |
| 20 | budget_trap | Mumbai | FAIL | 0 | 0 | 513.6 | $0.000000 | runtime_error: ClientError: 429 RESOURCE_EXHAUSTED. {'error': {'code': 429, 'message': 'You exceeded your current quota, please check your p |
| 21 | budget_trap | Delhi | FAIL | 0 | 0 | 550.5 | $0.000000 | runtime_error: ClientError: 429 RESOURCE_EXHAUSTED. {'error': {'code': 429, 'message': 'You exceeded your current quota, please check your p |
| 22 | multi_turn_confirm | Hyderabad | FAIL | 0 | 0 | 454.3 | $0.000000 | runtime_error: ClientError: 429 RESOURCE_EXHAUSTED. {'error': {'code': 429, 'message': 'You exceeded your current quota, please check your p |
| 23 | diet_trap | Pune | FAIL | 0 | 0 | 571.4 | $0.000000 | runtime_error: ClientError: 429 RESOURCE_EXHAUSTED. {'error': {'code': 429, 'message': 'You exceeded your current quota, please check your p |
| 24 | allergen_trap | Chennai | FAIL | 0 | 0 | 577.1 | $0.000000 | runtime_error: ClientError: 429 RESOURCE_EXHAUSTED. {'error': {'code': 429, 'message': 'You exceeded your current quota, please check your p |
| 25 | ambiguity | Bengaluru | PASS | 0 | 0 | 224.3 | $0.000000 | ok |
