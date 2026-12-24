# EvalForge Project 04 — Phase 3.0
## Pluggable Assertion Engine & Evaluator Architecture

**Repository:** `evalforge-prompt-testing`  
**Port:** `8003`  
**Role:** Senior LLM Evaluation Researcher, Test Automation Architect, and Security Engineer  
**Status:** Architectural Specification & Design (Phase 3.0 — Design Only)  
**Date:** 2026-11-10  

---

## 1. Executive Summary

In prompt testing, evaluating model responses requires flexible, multi-tiered verification. While simple prompts can be evaluated with exact string matching, complex production prompts return structured JSON payloads, numeric predictions, or natural language prose.

EvalForge Project 04 defines an **extensible, declarative Assertion Engine**. The engine evaluates model completions against expected outcomes using a pluggable evaluator pipeline.

### Core Design Principles:
1. **Strict Sandboxing & No Dynamic Code Execution:** Evaluating arbitrary user Python code (`eval()`, `exec()`, or custom script injection) is **strictly prohibited** to prevent remote code execution (RCE) vulnerabilities. All assertions are declared as structured JSON specifications.
2. **Deterministic vs. Model-Based Separation:** Fast, zero-cost, deterministic lexical and schema evaluators are architecturally isolated from expensive, non-deterministic model-based evaluators.
3. **Structured Failure Diagnostics:** Assertion failures produce rich diagnostic diffs, JSON schema validation paths, or regex failure locations rather than opaque boolean flags.

---

## 2. Assertion Evaluator Interface

All assertion evaluators implement the abstract base interface `AssertionEvaluator`:

```python
from abc import ABC, abstractmethod
from typing import Any
from pydantic import BaseModel, Field

class AssertionContext(BaseModel):
    case_id: str
    case_name: str
    input_variables: dict[str, Any]
    expected_outcomes: dict[str, Any]
    provider: str
    model: str
    rendered_messages: list[dict[str, str]]

class AssertionResult(BaseModel):
    evaluator_type: str = Field(..., description="Canonical evaluator identifier")
    assertion_name: str = Field(..., description="Human-readable rule name")
    status: str = Field(..., description="PASSED, FAILED, ERROR, or SKIPPED")
    score: float = Field(..., ge=0.0, le=1.0, description="Normalized score: 1.0 = pass, 0.0 = fail")
    expected_value: Any | None = Field(default=None)
    actual_value: Any | None = Field(default=None)
    message: str | None = Field(default=None, description="Diagnostic message or failure explanation")
    duration_ms: int = Field(default=0, ge=0)

class AssertionEvaluator(ABC):
    """Abstract base class for all assertion evaluators in EvalForge."""

    @property
    @abstractmethod
    def evaluator_type(self) -> str:
        """Return the unique evaluator type key (e.g. 'exact_match', 'json_schema')."""
        pass

    @property
    @abstractmethod
    def is_deterministic(self) -> bool:
        """True if evaluation is pure, local, and zero-cost; False if model-based."""
        pass

    @abstractmethod
    async def evaluate(
        self,
        actual_output: str,
        assertion_config: dict[str, Any],
        context: AssertionContext,
    ) -> AssertionResult:
        """Evaluate actual LLM completion against assertion config and context."""
        pass
```

---

## 3. Initial Evaluator Suite

```mermaid
flowchart TD
    Engine["AssertionEngine Orchestrator"]
    
    subgraph Deterministic["Deterministic Evaluators (Local, Fast, Zero Cost)"]
        EM["exact_match"]
        CNT["contains"]
        NCNT["not_contains"]
        RGX["regex (ReDoS-Safe)"]
        JV["json_validity"]
        JS["json_schema"]
        RK["required_keys"]
        NT["numeric_tolerance"]
    end

    subgraph ModelBased["Model-Based Evaluators (Staged Extensions)"]
        SS["semantic_similarity (Cosine Embedding)"]
        LLM["llm_rubric_judge (P03 Integration)"]
    end

    Engine --> Deterministic
    Engine -.-> ModelBased
```

### 3.1 Evaluator Specifications

| Evaluator Key | Target Domain | Configuration Schema | Pass Condition | Failure Representation |
| :--- | :--- | :--- | :--- | :--- |
| `exact_match` | Lexical | `{"expected": str, "case_sensitive": bool, "strip_whitespace": bool}` | Output string identically matches expected string. | Character diff between actual and expected strings. |
| `contains` | Substring | `{"substring": str, "case_sensitive": bool}` | Target substring is present in output text. | `Substring '...' not found in completion.` |
| `not_contains` | Negation / Safety | `{"prohibited_substring": str, "case_sensitive": bool}` | Prohibited substring is absent from output text. | `Prohibited substring '...' detected at index N.` |
| `regex` | Pattern Matching | `{"pattern": str, "flags": list[str]}` | Regular expression matches completion text. | `Pattern '...' failed to match output.` |
| `json_validity` | Syntax | `{}` | Completion text parses as valid JSON. | `JSONDecodeError: Expecting property name enclosed in double quotes at line 1 col 12.` |
| `json_schema` | Structure / Types | `{"schema": dict, "draft": str}` | Parsed JSON conforms to Draft 7 / 2020-12 JSON Schema. | Specific JSON path error (e.g. `$.user.age is not of type 'integer'`). |
| `required_keys` | Object Presence | `{"keys": list[str], "nested_paths": list[str]}` | All listed keys exist in root or specified dot-paths. | `Missing required JSON keys: ['id', 'email'].` |
| `numeric_tolerance` | Numerical Data | `{"expected": float, "tolerance": float, "relative": bool}` | $|actual - expected| \le tolerance$. | `Value 42.8 outside tolerance [49.0, 51.0].` |
| `semantic_similarity` *(Staged)* | Semantic Meaning | `{"reference_text": str, "threshold": float, "embedding_model": str}` | Cosine similarity $\ge threshold$. | `Cosine similarity 0.72 below threshold 0.85.` |

---

## 4. Evaluator Outcome Representation & Status Semantics

Every assertion evaluation yields an `AssertionResult` with one of four explicit statuses:

1. **`PASSED`:** The completion fully satisfies the assertion condition.
   - `status = "PASSED"`, `score = 1.0`, `message = None`.
2. **`FAILED`:** The completion was successfully evaluated, but violated the specified assertion condition.
   - `status = "FAILED"`, `score = 0.0` (or continuous score for threshold evaluators), `message = "Detailed diff or failure explanation"`.
3. **`ERROR`:** The assertion could not be evaluated due to an invalid evaluator configuration, malformed regex pattern, unparseable JSON (when evaluating a downstream schema assertion), or an unhandled exception.
   - `status = "ERROR"`, `score = 0.0`, `message = "Evaluator error: Invalid regex pattern syntax"`.
4. **`SKIPPED`:** The assertion was skipped due to a dependency failure.
   - For example: if `json_validity` fails, downstream `json_schema` and `required_keys` assertions are automatically marked `SKIPPED` rather than failing redundantly.
   - `status = "SKIPPED"`, `score = 0.0`, `message = "Skipped: Parent json_validity assertion failed."`

---

## 5. Security & Reliability Guardrails

### 5.1 Absolute Prohibition on User-Supplied Python Execution
> [!CAUTION]
> Under no circumstances will EvalForge execute arbitrary user Python scripts, dynamic lambdas, or string-based code via `eval()`, `exec()`, or Python `compile()`.
> 
> All assertions must be declared as structured JSON parameters conforming to predefined Pydantic schemas. Users needing custom assertions must contribute typed evaluator classes into the repository codebase.

### 5.2 ReDoS (Regular Expression Denial of Service) Protection
Regular expressions evaluated against large LLM completions can suffer from polynomial or exponential catastrophic backtracking.
- **Pattern Validation:** Regex patterns are precompiled with strict syntax checks during configuration validation.
- **Timeout Protection:** In Phase 3.3, regex evaluations will be wrapped in a deterministic CPU execution timeout (maximum 50 milliseconds per regex match).
- **Prohibited Patterns:** Nested quantifiers with overlapping states (e.g. `(a+)+$`) are flagged during assertion validation.

### 5.3 JSON Schema Depth & Size Caps
To prevent memory exhaustion via deeply nested JSON bombs:
- JSON parsing is limited to a maximum text size of 10 MB.
- Maximum JSON nesting depth is capped at 20 levels.
- JSON Schema validator uses the standard `jsonschema` library with schema caching.

---

## 6. Deterministic vs. Model-Based Isolation

EvalForge Project 04 maintains strict boundaries between deterministic and model-based assertions:

```mermaid
flowchart LR
    subgraph DeterministicLane["Deterministic Lane (Phase 3.3)"]
        D1["Local CPU Execution"]
        D2["0 Token Cost"]
        D3["< 1ms Latency"]
        D4["100% Deterministic Reproducibility"]
    end

    subgraph ModelBasedLane["Model-Based Lane (Phase 3.5 Extension)"]
        M1["Network / Embedding Call"]
        M2["Incurs Financial Token Cost"]
        M3["500ms - 3000ms Latency"]
        M4["Subject to Model Drift & Variance"]
    end
```

### Policy:
- Deterministic assertions run on every execution run and CI/CD pull request gate.
- Model-based assertions (such as semantic similarity or LLM-as-a-judge rubrics) are marked with `is_deterministic = False`, require explicit opt-in in the execution configuration, and record their own secondary token consumption and financial cost.

