# EvalForge Project 04 — Phase 3.0
## Reliability, Concurrency & Cost Controls Specification

**Repository:** `evalforge-prompt-testing`  
**Port:** `8003`  
**Role:** Senior Infrastructure Reliability Engineer and Cloud FinOps Architect  
**Status:** Architectural Specification & Design (Phase 3.0 — Design Only)  
**Date:** 2026-11-10  

---

## 1. Executive Summary

Running automated test suites against modern LLM APIs introduces unique reliability and financial risks:
1. **Unbounded Financial Expenditure:** A runaway loop or large test suite (e.g. 5,000 cases with long context windows) can incur hundreds or thousands of dollars in cloud API costs within minutes.
2. **Provider Rate Limiting:** High-concurrency test runs quickly exhaust vendor token-per-minute (TPM) and request-per-minute (RPM) quotas, resulting in cascading HTTP 429 failures.
3. **Ghost Invocations & Duplicate Billing:** Network interruptions occurring after an HTTP request has been transmitted can lead to ambiguous outcomes where the provider executes generation and bills the user, but the client never receives the completion.
4. **Socket and Connection Exhaustion:** Unbounded parallel HTTP connections can deplete local file descriptors and connection pools.

This document specifies the reliability policies, concurrency bounds, exponential backoff algorithms, and FinOps budget guardrails enforced by EvalForge Project 04.

---

## 2. Timeout & Concurrency Controls

```mermaid
flowchart TD
    Run["ExecutionRun (Snapshot: N Cases)"] --> Limiter{"Global Execution Timer<br/>(Max 3600s)"}
    Limiter --> Pool{"asyncio.Semaphore<br/>(max_concurrency: 1-50)"}
    Pool --> Case["Case Execution Task"]
    Case --> ReqTimer{"Per-Request Timer<br/>(1-120s)"}
    ReqTimer --> HTTP["HTTPX Async Call to Provider"]
```

### 2.1 Configurable Boundaries

| Parameter | Default | Min Permitted | Max Permitted | Enforcement Level |
| :--- | :--- | :--- | :--- | :--- |
| `per_request_timeout_seconds` | `30.0` | `1.0` | `120.0` | Wrapped in `asyncio.timeout()` around individual HTTP adapter calls. |
| `execution_timeout_seconds` | `600.0` (10 min) | `10.0` | `3600.0` (1 hr) | Monitored by the parent execution task. Triggers cooperative cancellation if exceeded. |
| `max_concurrency` | `5` | `1` | `50` | Regulated via `asyncio.Semaphore`. Protects local socket pools and provider RPM tiers. |
| `max_retries` | `3` | `0` | `5` | Bounded retry loop per case result. |
| `max_budget_usd` | `5.00` | `0.10` | `100.00` | Evaluated after each case completion; aborts execution if cumulative spend crosses threshold. |

---

## 3. Rate-Limit Handling & Exponential Backoff

When an LLM provider returns HTTP 429 Too Many Requests or HTTP 503 Service Unavailable, the runner applies **Full Jitter Exponential Backoff** to prevent the "thundering herd" problem.

### 3.1 Backoff Algorithm

The wait time $t_{\text{wait}}$ before attempt $k \in [1, \text{max\_retries}]$ is computed as:

$$t_{\text{base}} = 1.0\text{s}, \quad t_{\max} = 60.0\text{s}$$

$$t_{\text{raw}} = \min(t_{\max}, t_{\text{base}} \times 2^{k-1})$$

$$t_{\text{wait}} = \text{UniformRandom}(0, t_{\text{raw}})$$

#### Special Handling for HTTP `Retry-After`:
If the provider returns an HTTP `Retry-After` header (supported by OpenAI and Anthropic), the runner extracts the delay in seconds. To prevent infinite stalls, the runner caps the delay:

$$t_{\text{delay}} = \min(\text{RetryAfterSeconds}, t_{\max})$$

The runner then sleeps asynchronously (`await asyncio.sleep(t_{\text{delay}})`), recording a `RATE_LIMIT` attempt in `provider_attempts`.

---

## 4. Ambiguous Outcome Handling & Duplicate Billing Defense

> [!CAUTION]
> In distributed systems, a timeout is not a failure of execution; it is an absence of confirmation. When a client socket closes unexpectedly after transmitting an HTTP POST body to an LLM provider, the provider may continue generation and bill the API account.

### 4.1 Threat Model
```
Client ──[POST /chat/completions]──► Provider
Client ◄──[TCP FIN / RST drop]────── Network Drop
(Client received nothing, but Provider generated 1,500 tokens and billed \$0.03)
```

If the runner blindly retries this case:
1. The user is billed twice for a single test case.
2. In non-deterministic models (temperature > 0), the second output will differ from the ghost output.

### 4.2 Mitigation Strategy
1. **Classification:** If a network disconnect or socket error occurs *after* HTTP request headers and payload were written to the wire, or if an HTTP 504 Gateway Timeout is received, the attempt is classified as `AMBIGUOUS_TIMEOUT`.
2. **Default Non-Retry:** By default, `execution_config.allow_ambiguous_retries` is `false`. The runner will **never** automatically retry an ambiguous request.
3. **Audit Recording:** The case is marked `status = 'ERROR'` with `error_message = 'Provider outcome ambiguous: socket disconnected after request transmission. Automatic retry disabled to prevent duplicate billing.'`
4. **Explicit Override:** In non-production testing with mock providers or discounted sandbox tiers, users can set `allow_ambiguous_retries: true`.

---

## 5. Cooperative Cancellation Architecture

Users or automated CI/CD runners can cancel an execution at any time via `POST /api/v1/executions/{id}/cancel`.

### Cancellation Flow:
1. The API endpoint validates that `execution_runs.status` is `QUEUED` or `RUNNING`.
2. The orchestrator triggers an internal `asyncio.Event` cancellation token associated with the execution ID.
3. **In-Flight Cases:**
   - Active HTTP connections are aborted cleanly via HTTPX client timeouts.
   - Any case result that has already completed assertion evaluation and committed to the database is **preserved**.
4. **Unstarted Cases:**
   - Remaining queued cases are marked `status = 'CANCELLED'`.
5. **Finalization:**
   - `ExecutionRun.status` transitions to `CANCELLED`.
   - `completed_at_utc` is stamped.
   - An `ExecutionEvent` (`RUN_CANCELLED`) is persisted.

---

## 6. Financial Budget Controls & Token Cost Accounting

EvalForge Project 04 records token usage and calculates financial costs in real time.

### 6.1 Token Pricing Catalog (Configurable Table)
Prices are stored per 1,000,000 tokens (USD):

| Provider | Model Identifier | Input Cost / 1M Tokens | Output Cost / 1M Tokens |
| :--- | :--- | :--- | :--- |
| `mock` | `*` | \$0.00 | \$0.00 |
| `openai` | `gpt-4o-mini-2024-07-18` | \$0.15 | \$0.60 |
| `openai` | `gpt-4o-2024-08-06` | \$2.50 | \$10.00 |
| `anthropic` | `claude-3-5-sonnet-20241022` | \$3.00 | \$15.00 |
| `anthropic` | `claude-3-5-haiku-20241022` | \$0.80 | \$4.00 |
| `gemini` | `gemini-1.5-flash-002` | \$0.075 | \$0.30 |
| `gemini` | `gemini-1.5-pro-002` | \$1.25 | \$5.00 |

### 6.2 Real-Time Cost Calculation
For each case result $i$:

$$\text{Cost}_i = \left(\frac{\text{InputTokens}_i}{10^6} \times \text{Rate}_{\text{input}}\right) + \left(\frac{\text{OutputTokens}_i}{10^6} \times \text{Rate}_{\text{output}}\right)$$

$$\text{TotalEstimatedCost} = \sum_{i=1}^{N} \text{Cost}_i$$

### 6.3 Hard Spend Circuit Breaker
If `TotalEstimatedCost >= max_budget_usd`:
1. The execution runner halts scheduling of further test cases immediately.
2. Unprocessed cases are marked `CANCELLED`.
3. The execution transitions to `COMPLETED_WITH_FAILURES` with `error_message = 'Financial budget cap exceeded: accumulated spend crossed limit of \$X.XX USD.'`
4. Prevents unexpected billing surprises from accidental infinite loops or excessive snapshot case counts.

