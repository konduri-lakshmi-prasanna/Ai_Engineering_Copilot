import json
from typing import Any, Dict, List
from llm_client import ask_groq, ask_groq_json
from schemas import CodingAnalysisResult, ComplexityBreakdown

SUPPORTED_LANGUAGES: List[str] = [
    "Python",
    "Java",
    "C++",
    "C",
    "JavaScript",
    "TypeScript",
    "Go",
    "Rust",
    "C#",
    "Other",
]


def _ensure_str_list(value: Any, fallback: List[str]) -> List[str]:
    if isinstance(value, list):
        items = [str(item).strip() for item in value if str(item).strip()]
        return items or fallback
    if isinstance(value, str) and value.strip():
        return [value.strip()]
    return fallback


def _build_coding_prompt(
    language: str,
    question: str,
    user_code: str,
    error_output: str,
) -> str:
    code_block = user_code.strip() or "(No code submitted yet — provide a clear beginner-friendly solution and optimal solution.)"
    error_block = error_output.strip() or "(No explicit error or failed test case pasted.)"

    return f"""
You are an expert Coding & Data Structures/Algorithms (DSA) mentor helping a developer solve a coding problem in {language}.

Problem / Question:
{question.strip()}

Developer's Current Code ({language}):
```{language.lower()}
{code_block}
```

Error Output or Failed Test Case (if any):
{error_block}

Your goals:
1. Carefully analyze the developer's current code and approach against the problem requirements and constraints.
2. Identify every bug, syntax error, logic flaw, off-by-one mistake, integer overflow, or missed edge case in their code (or TLE/MLE bottlenecks).
3. Fix THEIR approach (preserve their algorithm/variable names/structure as much as possible) so that all test cases and edge cases pass.
   - If their approach is fundamentally incapable of passing within time limits (for example, O(n^2) brute force when O(n) is required), fix their current logic for correctness first and clearly explain why an optimal algorithm is needed for large constraints.
   - If no code was provided, write a clean, readable solution in {language}.
4. Provide the most OPTIMAL solution in {language} (with clean, well-formatted, runnable code). If the developer's corrected code is already optimal, set "is_user_approach_optimal" to true and still include the clean optimal code.
5. Explain the exact Time Complexity and Space Complexity (Big-O notation and why) for BOTH the developer's approach and the optimal solution.
6. List critical edge cases and provide a short step-by-step dry run on a sample input.

Respond ONLY with a valid JSON object matching this exact schema:
{{
  "issues_in_your_code": ["Issue 1...", "Issue 2..."],
  "corrected_user_code": "complete corrected {language} code preserving the user's approach",
  "approach_explanation": "clear explanation of what was fixed in their approach and how it works now",
  "is_user_approach_optimal": false,
  "optimal_solution_code": "complete optimal {language} code",
  "optimal_explanation": "clear explanation of why the optimal approach works and how it improves on the user's approach",
  "complexity": {{
    "user_approach_time": "e.g. O(n^2) — nested loop checks every pair",
    "user_approach_space": "e.g. O(1) — constant extra memory",
    "optimal_time": "e.g. O(n) — single pass with hash map",
    "optimal_space": "e.g. O(n) — stores seen elements in hash map",
    "explanation": "plain-English comparison of time and space trade-offs"
  }},
  "edge_cases": ["Empty input / size 0", "Duplicates or negative values"],
  "dry_run": "Step-by-step trace of the optimal solution on a small example"
}}
"""


def _fallback_result(language: str, user_code: str, error_output: str) -> CodingAnalysisResult:
    issues = ["Could not reach the LLM service to analyze your code automatically."]
    if error_output.strip():
        issues.append(f"Reported error/output: {error_output.strip()[:250]}")

    return CodingAnalysisResult(
        language=language,
        issues_in_your_code=issues,
        corrected_user_code=user_code.strip() or f"// Please retry once the LLM service is reachable ({language}).",
        approach_explanation="Automated LLM analysis is currently unavailable. Verify your GROQ_API_KEY and retry.",
        is_user_approach_optimal=False,
        optimal_solution_code=user_code.strip() or f"// Optimal {language} solution unavailable offline.",
        optimal_explanation="Could not generate optimal solution without LLM access.",
        complexity=ComplexityBreakdown(
            user_approach_time="Unavailable (LLM offline)",
            user_approach_space="Unavailable (LLM offline)",
            optimal_time="Unavailable (LLM offline)",
            optimal_space="Unavailable (LLM offline)",
            explanation="Retry analysis once the Groq API connection is restored.",
        ),
        edge_cases=["Empty or minimum-size inputs", "Maximum constraint bounds and duplicates"],
        dry_run="Retry analysis to generate a step-by-step dry run.",
    )


def analyze_coding_doubt(
    language: str,
    question: str,
    user_code: str = "",
    error_output: str = "",
) -> CodingAnalysisResult:
    """
    Analyzes a coding / DSA question and the user's attempted code in `language`.
    Returns bugs in the user's code, a corrected version of their approach,
    the optimal solution, and time/space complexity analysis.
    """
    clean_lang = language.strip() or "Python"
    prompt = _build_coding_prompt(clean_lang, question, user_code, error_output)

    try:
        raw = ask_groq_json(prompt)
        parsed = json.loads(raw)
    except Exception:
        return _fallback_result(clean_lang, user_code, error_output)

    comp_raw = parsed.get("complexity") if isinstance(parsed.get("complexity"), dict) else {}
    complexity = ComplexityBreakdown(
        user_approach_time=str(comp_raw.get("user_approach_time") or "Not specified"),
        user_approach_space=str(comp_raw.get("user_approach_space") or "Not specified"),
        optimal_time=str(comp_raw.get("optimal_time") or "Not specified"),
        optimal_space=str(comp_raw.get("optimal_space") or "Not specified"),
        explanation=str(comp_raw.get("explanation") or ""),
    )

    return CodingAnalysisResult(
        language=clean_lang,
        issues_in_your_code=_ensure_str_list(
            parsed.get("issues_in_your_code"),
            ["Review edge cases and loop bounds in your code."],
        ),
        corrected_user_code=str(parsed.get("corrected_user_code") or user_code),
        approach_explanation=str(parsed.get("approach_explanation") or ""),
        is_user_approach_optimal=bool(parsed.get("is_user_approach_optimal", False)),
        optimal_solution_code=str(parsed.get("optimal_solution_code") or parsed.get("corrected_user_code") or user_code),
        optimal_explanation=str(parsed.get("optimal_explanation") or ""),
        complexity=complexity,
        edge_cases=_ensure_str_list(parsed.get("edge_cases"), ["Boundary / empty inputs"]),
        dry_run=str(parsed.get("dry_run") or ""),
    )


def answer_coding_followup(
    language: str,
    question: str,
    user_code: str,
    analysis_context: Dict[str, Any],
    follow_up_question: str,
) -> str:
    """
    Answers follow-up questions about the coding problem, the user's approach,
    edge cases, dry runs, or time/space complexity.
    """
    context_json = json.dumps(analysis_context, indent=2)
    prompt = f"""
You are a patient, expert Coding & DSA mentor helping a developer solve a problem in {language}.

Problem / Question:
{question.strip()}

Developer's Original Code ({language}):
```{language.lower()}
{user_code.strip() or "(none provided)"}
```

Previous Analysis & Solutions:
{context_json}

Follow-up Question from the Developer:
"{follow_up_question.strip()}"

Instructions:
- Answer clearly and practically, referencing the exact lines or logic from their code and the optimal solution above.
- If they ask for a dry run, walk through variables step by step on a concrete example.
- If they ask about time or space complexity, explain intuitively why each term arises.
- If they ask for a tweak or another test case, provide exact runnable {language} code.
"""
    return ask_groq(prompt)
