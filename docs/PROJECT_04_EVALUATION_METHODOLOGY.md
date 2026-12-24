# EvalForge Project 04 — Prompt Testing Framework
## Evaluation Methodology & Statistical Regression Framework (Phase 0)

**Author:** Principal LLM Evaluation Architect & Statistical Testing Engineer  
**System Name:** `evalforge-prompt-testing` (Project 04)  
**Status:** Canonical Methodology Specification (Phase 0 — Design Only)  
**Scope:** Assertion Mechanics, Paired Regression Testing, McNemar Statistics, and Quality Gates  

---

## 1. Assertion Engine Taxonomy & Mechanics

The framework provides a pluggable assertion engine that evaluates raw LLM completions against defined acceptance criteria. To maintain scientific integrity, evaluators are strictly partitioned into **Deterministic Evaluators** and **Model-Dependent Evaluators**.

### 1.1 Evaluator Classification Matrix

| Evaluator Name | Evaluator Type | Determinism | Computational Cost | External Dependencies | Primary Use Case |
| :--- | :---: | :---: | :---: | :---: | :--- |
| **`exact_match`** | Deterministic | 100% Deterministic | $O(N)$ CPU | None | Deterministic commands, code identifiers, exact keywords |
| **`contains` / `does_not_contain`** | Deterministic | 100% Deterministic | $O(N)$ CPU | None | Keyword presence, negative constraint enforcement |
| **`regex_match`** | Deterministic | 100% Deterministic | $O(N)$ CPU | None | Date formats, UUIDs, currency values, phone numbers |
| **`json_schema`** | Deterministic | 100% Deterministic | $O(N)$ CPU | Draft-07 Validator | Structured JSON contracts, API payloads |
| **`keys_and_types`** | Deterministic | 100% Deterministic | $O(N)$ CPU | None | Fast dictionary shape validation |
| **`semantic_similarity`** | Model-Dependent | Semi-Stochastic | $O(N \cdot D)$ GPU/CPU | Embedding Model | Open-ended summaries, conversational responses |
| **`custom_python`** | Deterministic* | Deterministic* | Sandbox Bound | Restricted Standard Lib | Algorithmic logic, mathematical balance checks |

*\*Provided the custom function does not call random generators or external network APIs.*

---

## 2. Granular Evaluator Specifications

### 2.1 Exact Match (`exact_match`)
- **Evaluation Rule:** Computes string equivalence between candidate response $R$ and expected reference $E$.
- **Options:**
  - `case_sensitive` (bool, default: `true`).
  - `strip_whitespace` (bool, default: `true`).
  - `normalize_newlines` (bool, default: `true`): Replaces `\r\n` with `\n`.
- **Scoring:** Binary: $1.0$ if $R_{\text{norm}} = E_{\text{norm}}$, else $0.0$.
- **Diagnostic:** `"Exact match failed. Expected: '...', Received: '...' (Levenshtein distance: D)"`.

### 2.2 Substring Evaluators (`contains`, `does_not_contain`)
- **Evaluation Rule:** Searches for target substring $S$ within candidate response $R$.
- **Options:** `case_sensitive` (bool), `min_occurrences` (int, default: 1).
- **Scoring:**
  - `contains`: $1.0$ if count of $S$ in $R \ge \text{min\_occurrences}$, else $0.0$.
  - `does_not_contain`: $1.0$ if count of $S$ in $R = 0$, else $0.0$.
- **Diagnostic:** `"Required substring '...' not found"` or `"Forbidden substring '...' present 2 times"`.

### 2.3 Regular Expression Match (`regex_match`)
- **Evaluation Rule:** Compiles regex pattern $P$ and tests for match against candidate response $R$.
- **Options:**
  - `mode`: `"search"` (anywhere in string) or `"fullmatch"` (entire string).
  - `flags`: `["IGNORECASE", "MULTILINE", "DOTALL"]`.
  - `expected_groups`: Map of capture group names/indices to expected extracted values.
- **Scoring:** $1.0$ if pattern matches and group expectations hold, else $0.0$.
- **Diagnostic:** `"Regex pattern '...' failed to match response"`.

### 2.4 JSON Schema Validation (`json_schema`)
- **Evaluation Rule:** Parses candidate response $R$ as JSON and validates against a Draft-07 / Draft-2020-12 JSON Schema.
- **Pre-parsing Extractor:** Automatically extracts JSON blocks enclosed in markdown code fences (` ```json ... ``` `) if raw response contains explanatory surrounding prose.
- **Scoring:** $1.0$ if JSON is valid and schema conforms, else $0.0$.
- **Diagnostic:** Detailed JSON schema error path (e.g. `"$['data']['items'][2]['price']: -5.0 is less than minimum of 0.0"`).

### 2.5 Required Keys and Types (`keys_and_types`)
- **Evaluation Rule:** Validates dictionary keys without requiring a full schema definition.
- **Config:** `{"required_keys": {"intent": "string", "confidence": "float", "tags": "list"}}`.
- **Scoring:** $1.0$ if all keys exist with matching types, else $0.0$.
- **Diagnostic:** `"Key 'confidence' has type 'str', expected 'float'"`.

### 2.6 Semantic Similarity (`semantic_similarity`)
- **Evaluation Rule:** Computes cosine similarity between normalized sentence embeddings of candidate response $\mathbf{v}_R$ and reference answer $\mathbf{v}_E$:
  $$\text{sim}(\mathbf{v}_R, \mathbf{v}_E) = \frac{\mathbf{v}_R \cdot \mathbf{v}_E}{\|\mathbf{v}_R\|_2 \|\mathbf{v}_E\|_2}$$
- **Threshold Rule:** $\text{sim} \ge \tau$ (e.g. $\tau = 0.85$).
- **Scoring:** Continuous score $s = \text{sim}$, outcome is `PASSED` if $s \ge \tau$, else `FAILED`.
- **Provenance Capture:** P04 permanently records `embedding_model` (e.g. `all-MiniLM-L6-v2`) and `embedding_revision` to ensure reproducible scoring.

### 2.7 Custom Python Evaluator (`custom_python`)
- **Evaluation Rule:** Invokes a user-defined Python function:
  ```python
  def evaluate(response_text: str, context: dict) -> tuple[bool, float, str]:
      # Returns: (passed: bool, score: float, diagnostic_message: str)
      ...
  ```
- **Security Sandbox:** Restricted execution namespace blocking `os`, `sys`, `subprocess`, `socket`, `builtins.open`, and network access. Maximum timeout of $1000\text{ms}$ enforced.

---

## 3. Regression Analysis & Comparative Methodology

### 3.1 Paired Binary Contingency Matrix
When comparing baseline prompt run $R_{\text{base}}$ against candidate prompt run $R_{\text{cand}}$ on the same $N$ test cases:

```
                          Candidate Run (R_cand)
                         PASS               FAIL
                   +------------------+------------------+
             PASS  |        a         |        b         |  (Total Baseline Pass: a + b)
Baseline Run       | (Persistent Pass)| (New Regression) |
  (R_base)         +------------------+------------------+
             FAIL  |        c         |        d         |  (Total Baseline Fail: c + d)
                   |  (New Fix / Pass)| (Persistent Fail)|
                   +------------------+------------------+
                   |  Total Cand Pass |  Total Cand Fail |
                   |     (a + c)      |     (b + d)      |
```

- $a$: Cases passing in both runs.
- $b$: Cases passing in baseline but failing in candidate (**Regressions**).
- $c$: Cases failing in baseline but passing in candidate (**Improvements / Fixes**).
- $d$: Cases failing in both runs.

### 3.2 Pass Rate Delta
$$\Delta P = P_{\text{cand}} - P_{\text{base}} = \frac{a + c}{N} - \frac{a + b}{N} = \frac{c - b}{N}$$

### 3.3 Statistical Hypothesis Testing: McNemar's Test
To test whether the difference between candidate and baseline prompt versions is statistically significant (rather than attributable to random stochastic sampling):
- **Null Hypothesis ($H_0$):** Marginal probabilities of success are identical ($p_b = p_c$). The prompt modification had no differential effect.
- **Alternative Hypothesis ($H_1$):** Marginal probabilities differ ($p_b \neq p_c$).

#### Asymptotic Test with Yates' Continuity Correction ($b + c \ge 25$):
$$\chi^2 = \frac{(|b - c| - 1)^2}{b + c}$$
Under $H_0$, $\chi^2$ follows a chi-square distribution with $1$ degree of freedom ($\text{df} = 1$). A two-sided $p$-value is calculated:
$$p = P(\chi_1^2 \ge \chi^2)$$

#### Exact Binomial Test ($b + c < 25$):
When the total discordant pairs $b + c$ is small, the chi-square approximation fails. The system computes the two-tailed exact binomial probability assuming $B \sim \text{Binomial}(b + c, 0.5)$:
$$p = 2 \cdot \min\left(\sum_{k=0}^{\min(b,c)} \binom{b+c}{k} 0.5^{b+c}, 0.5\right)$$

### 3.4 Scientific Truthfulness Governance
1. **The Small Sample Rule ($N < 20$):** If $N < 20$, the system automatically forces `evaluation_mode: DESCRIPTIVE_ONLY`. The UI and API contract prohibit labeling the prompt change as "statistically validated".
2. **Significance Threshold:** A result is marked `is_statistically_significant = True` **only if** $p < 0.05$ **and** $b + c \ge 10$.

---

## 4. Output Structural Drift Detection

In addition to binary assertion outcomes, prompts frequently experience subtle output deformation:
1. **Token Length Drift Ratio:**
   $$\rho_{\text{len}} = \frac{\frac{1}{N} \sum_{i=1}^N \text{len}_{\text{cand}, i}}{\frac{1}{N} \sum_{i=1}^N \text{len}_{\text{base}, i}}$$
   - If $\rho_{\text{len}} > 1.30$, flag as `VERBOSITY_DRIFT_EXPANSION`.
   - If $\rho_{\text{len}} < 0.70$, flag as `CONCISENESS_DRIFT_TRUNCATION`.
2. **Structural Schema Drift:**
   - Evaluates whether JSON keys or nesting structures shifted between runs.
   - Categorized into:
     - `IDENTICAL_STRUCTURE`: Zero key additions or deletions.
     - `COMPATIBLE_DRIFT`: New optional keys added.
     - `BREAKING_STRUCTURAL_CHANGE`: Previously present keys missing or data types mutated.

---

## 5. Quality Gate Decision Logic

The `QualityGateEngine` enforces deployment readiness via a deterministic multi-stage decision tree:

```mermaid
flowchart TD
    Start["Quality Gate Evaluation Triggered"] --> CheckInfra{"Infrastructure Error Rate<br>> 10%?"}
    
    CheckInfra -->|Yes| Inconclusive["Outcome: INCONCLUSIVE<br>(Excessive provider timeouts / outages)"]
    CheckInfra -->|No| CheckCoverage{"All Required Assertion<br>Types Present?"}

    CheckCoverage -->|No| FailCoverage["Outcome: FAIL<br>(Missing mandatory evaluator)"]
    CheckCoverage -->|Yes| CheckPassRate{"Pass Rate >= min_pass_rate?"}

    CheckPassRate -->|No| FailPassRate["Outcome: FAIL<br>(Pass rate below threshold)"]
    CheckPassRate -->|Yes| CheckCritical{"Critical Failures <= max_critical?"}

    CheckCritical -->|No| FailCritical["Outcome: FAIL<br>(Critical test case failure detected)"]
    CheckCritical -->|Yes| CheckReg{"New Regressions <= max_tolerance?"}

    CheckReg -->|No| FailReg["Outcome: FAIL<br>(Regression tolerance breached)"]
    CheckReg -->|Yes| Pass["Outcome: PASS<br>(All gate conditions satisfied)"]
```

### Discrete Outcomes:
1. **`PASS`:** All policy rules satisfied. Authorizes CI/CD merge or deployment.
2. **`FAIL`:** One or more substantive evaluation rules breached. Blocks deployment.
3. **`INCONCLUSIVE`:** Test run failed due to infrastructural disruptions (e.g. API rate limits or network outages affecting $> 10\%$ of cases). Does not certify prompt quality.

---

## 6. Stochasticity Management Protocols

To achieve reproducibility despite stochastic LLM behavior:
1. **Temperature Locking:** Production test runs mandate explicit temperature capture. For deterministic regression testing, `temperature = 0.0` is recommended.
2. **Seed Locking:** Where supported (e.g. OpenAI `seed`), seeds are persisted in `sampling_params`.
3. **$K$-Pass Repeatability Testing:** For critical prompt releases, the framework supports running $K = 3$ identical passes on the same test suite snapshot, computing:
   - Output consistency rate.
   - Flaky assertion identification (assertions that pass in run 1 but fail in run 2).

