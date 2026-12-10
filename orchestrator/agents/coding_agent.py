import base64
import io
import json
import re
import xml.etree.ElementTree as ET
import zipfile
from typing import Any, Dict, List, Optional
from llm_client import ask_groq, ask_groq_json, ask_groq_vision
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


def _decode_data_url_bytes(content: str) -> bytes:
    """Decodes a base64 data URL (e.g. data:application/pdf;base64,...) into raw bytes."""
    if "," in content and content.startswith("data:"):
        _, b64_part = content.split(",", 1)
    else:
        b64_part = content
    return base64.b64decode(b64_part)


def _extract_text_from_docx_bytes(raw_bytes: bytes) -> str:
    """Extracts paragraph text from a .docx archive using Python's standard library."""
    with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
        if "word/document.xml" not in zf.namelist():
            return ""
        xml_bytes = zf.read("word/document.xml")
    root = ET.fromstring(xml_bytes)
    paragraphs: List[str] = []
    for p in root.iter():
        if p.tag.endswith("}p") or p.tag == "p":
            texts = [t.text for t in p.iter() if (t.tag.endswith("}t") or t.tag == "t") and t.text]
            if texts:
                paragraphs.append("".join(texts))
    return "\n".join(paragraphs).strip()


def _extract_text_from_pdf_bytes(raw_bytes: bytes) -> str:
    """Extracts text from PDF bytes via pypdf if installed, with a lightweight fallback."""
    try:
        import pypdf  # type: ignore

        reader = pypdf.PdfReader(io.BytesIO(raw_bytes))
        pages = [page.extract_text() or "" for page in reader.pages]
        joined = "\n".join(p.strip() for p in pages if p.strip()).strip()
        if joined:
            return joined
    except ImportError:
        pass
    except Exception:
        pass

    # Lightweight fallback for uncompressed PDF text operators
    raw_text = raw_bytes.decode("latin-1", errors="ignore")
    chunks = re.findall(r"\(([^()]{2,200})\)\s*Tj", raw_text)
    cleaned = " ".join(c.replace("\\n", "\n") for c in chunks).strip()
    if cleaned:
        return cleaned

    raise ValueError(
        "Could not extract text from this PDF automatically. Install 'pypdf' on the backend or paste a screenshot/text of the question."
    )


def extract_question_from_input(
    image_data: Optional[str] = None,
    file_name: Optional[str] = None,
    file_content: Optional[str] = None,
) -> str:
    """
    Extracts a coding/DSA question from an uploaded/pasted image screenshot
    (via Groq Vision) or from an uploaded text, code, markdown, .docx, or .pdf file.
    """
    extracted_parts: List[str] = []

    if image_data and image_data.strip():
        vision_prompt = (
            "Read this image carefully. It contains a coding or Data Structures & Algorithms problem.\n"
            "Transcribe the complete problem statement, input/output format, examples, constraints, "
            "and any starter code shown in the image as clean, accurate plain text. "
            "Do not solve the problem yet—only extract what is written in the image."
        )
        text_from_image = ask_groq_vision(vision_prompt, image_data.strip())
        if text_from_image and text_from_image.strip():
            extracted_parts.append(text_from_image.strip())

    if file_content and file_content.strip():
        fname = (file_name or "").lower()
        content_str = file_content.strip()

        if fname.endswith(".docx") or content_str.startswith(
            "data:application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        ):
            raw_bytes = _decode_data_url_bytes(content_str)
            doc_text = _extract_text_from_docx_bytes(raw_bytes)
            if doc_text:
                extracted_parts.append(doc_text)
        elif fname.endswith(".pdf") or content_str.startswith("data:application/pdf"):
            raw_bytes = _decode_data_url_bytes(content_str)
            pdf_text = _extract_text_from_pdf_bytes(raw_bytes)
            if pdf_text:
                extracted_parts.append(pdf_text)
        elif content_str.startswith("data:") and ";base64," in content_str:
            raw_bytes = _decode_data_url_bytes(content_str)
            extracted_parts.append(raw_bytes.decode("utf-8", errors="replace").strip())
        else:
            extracted_parts.append(content_str)

    return "\n\n".join(part for part in extracted_parts if part).strip()


def _build_coding_prompt(
    language: str,
    question: str,
    user_code: str,
    error_output: str,
) -> str:
    code_block = user_code.strip() or "(No code submitted yet — provide a clear beginner-friendly solution and optimal solution.)"
    error_block = error_output.strip() or "(No explicit error or failed test case pasted.)"

    return f"""
You are an expert, beginner-friendly Coding & Data Structures/Algorithms (DSA) mentor helping a developer solve a coding problem in {language}.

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
5. Keep code clean and beginner-friendly with ONLY essential comments:
   - Do NOT add Javadoc/docstring blocks or comments explaining obvious lines (e.g. never write `// increment length` or `// empty check`).
   - Add at most 1-3 short comments ONLY on tricky/non-obvious steps or where a bug was fixed. Put detailed explanations in `approach_explanation` and `optimal_explanation` instead of inside the code.
6. Explain the exact Time Complexity and Space Complexity (Big-O notation and why) for BOTH the developer's approach and the optimal solution in simple, clear English.
7. List critical edge cases and provide a short step-by-step dry run on a sample input.

Respond ONLY with a valid JSON object matching this exact schema:
{{
  "issues_in_your_code": ["Issue 1...", "Issue 2..."],
  "corrected_user_code": "complete corrected {language} code preserving the user's approach",
  "approach_explanation": "clear, easy-to-read explanation of what was fixed in their approach and how it works now",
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


def _fallback_result(
    language: str,
    user_code: str,
    error_output: str,
    extracted_question: str = "",
) -> CodingAnalysisResult:
    issues = ["Could not reach the LLM service to analyze your code automatically."]
    if error_output.strip():
        issues.append(f"Reported error/output: {error_output.strip()[:250]}")

    return CodingAnalysisResult(
        language=language,
        extracted_question=extracted_question,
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
    question: str = "",
    user_code: str = "",
    error_output: str = "",
    question_image_data: Optional[str] = None,
    question_file_name: Optional[str] = None,
    question_file_content: Optional[str] = None,
) -> CodingAnalysisResult:
    """
    Analyzes a coding / DSA question (text, uploaded file, or screenshot image)
    and the user's attempted code in `language`.
    """
    clean_lang = language.strip() or "Python"
    extracted_text = ""

    if question_image_data or question_file_content:
        extracted_text = extract_question_from_input(
            image_data=question_image_data,
            file_name=question_file_name,
            file_content=question_file_content,
        )

    combined_parts = [p for p in [question.strip(), extracted_text] if p]
    effective_question = "\n\n".join(combined_parts).strip()

    if not effective_question:
        raise ValueError("Please provide a coding question, upload a file, or attach a screenshot.")

    prompt = _build_coding_prompt(clean_lang, effective_question, user_code, error_output)

    try:
        raw = ask_groq_json(prompt)
        parsed = json.loads(raw)
    except Exception:
        return _fallback_result(clean_lang, user_code, error_output, extracted_question=effective_question)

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
        extracted_question=effective_question,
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
    effective_question = question.strip() or str(analysis_context.get("extracted_question") or "").strip()
    context_json = json.dumps(analysis_context, indent=2)
    prompt = f"""
You are a patient, expert Coding & DSA mentor helping a developer solve a problem in {language}.

Problem / Question:
{effective_question}

Developer's Original Code ({language}):
```{language.lower()}
{user_code.strip() or "(none provided)"}
```

Previous Analysis & Solutions:
{context_json}

Follow-up Question from the Developer:
"{follow_up_question.strip()}"

Instructions:
- Answer clearly and practically in plain English, referencing the exact lines or logic from their code and the optimal solution above.
- If they ask for a dry run, walk through variables step by step on a concrete example.
- If they ask about time or space complexity, explain intuitively why each term arises.
- If they ask for a tweak or another test case, provide exact runnable {language} code inside a fenced code block (```{language.lower()}). Keep code clean with only 1-3 essential comments on non-obvious lines—never add Javadoc blocks or line-by-line obvious comments.
- If you show a dry-run table, use clean Markdown table syntax (`| col1 | col2 |`).
"""
    return ask_groq(prompt)
