import base64
import io
import json
import os
import sys
import zipfile
from unittest.mock import patch

os.environ.setdefault("GROQ_API_KEY", "test-groq-key")
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from fastapi.testclient import TestClient
from agents.coding_agent import (
    SUPPORTED_LANGUAGES,
    analyze_coding_doubt,
    answer_coding_followup,
    extract_question_from_input,
)
from main import app
from schemas import CodingAnalysisResult


def test_analyze_coding_doubt_returns_fix_optimal_and_complexity():
    sample_response = {
        "issues_in_your_code": [
            "Inner loop starts at j = 0 instead of i + 1, allowing an index to pair with itself."
        ],
        "corrected_user_code": "def two_sum(nums, target):\n    for i in range(len(nums)):\n        for j in range(i + 1, len(nums)):\n            if nums[i] + nums[j] == target:\n                return [i, j]\n    return []",
        "approach_explanation": "Starting j at i + 1 preserves your nested-loop idea while preventing duplicate index reuse.",
        "is_user_approach_optimal": False,
        "optimal_solution_code": "def two_sum(nums, target):\n    seen = {}\n    for i, x in enumerate(nums):\n        if target - x in seen:\n            return [seen[target - x], i]\n        seen[x] = i\n    return []",
        "optimal_explanation": "A hash map stores previously seen values so complements are found in O(1) average time.",
        "complexity": {
            "user_approach_time": "O(n^2)",
            "user_approach_space": "O(1)",
            "optimal_time": "O(n)",
            "optimal_space": "O(n)",
            "explanation": "Trading O(n) hash map space reduces runtime from quadratic to linear.",
        },
        "edge_cases": ["Negative numbers", "Duplicate values such as [3, 3] with target 6"],
        "dry_run": "For nums=[2,7,11], target=9: i=0 stores 2->0; i=1 finds 9-7=2 in seen and returns [0, 1].",
    }

    captured_prompts = []

    def fake_ask_groq_json(prompt: str) -> str:
        captured_prompts.append(prompt)
        return json.dumps(sample_response)

    with patch("agents.coding_agent.ask_groq_json", side_effect=fake_ask_groq_json):
        result = analyze_coding_doubt(
            language="Python",
            question="Find two indices whose values sum to target.",
            user_code="def two_sum(nums, target):\n  for i in range(len(nums)):\n    for j in range(len(nums)):\n      if nums[i]+nums[j]==target: return [i,j]",
            error_output="Wrong Answer on [3, 3], target=6: returned [0, 0]",
        )

    assert isinstance(result, CodingAnalysisResult)
    assert result.language == "Python"
    assert len(result.issues_in_your_code) == 1
    assert "i + 1" in result.corrected_user_code
    assert "seen" in result.optimal_solution_code
    assert result.is_user_approach_optimal is False
    assert result.complexity.user_approach_time == "O(n^2)"
    assert result.complexity.optimal_time == "O(n)"
    assert "Wrong Answer on [3, 3]" in captured_prompts[0]


def test_analyze_coding_doubt_fallback_on_llm_error():
    with patch("agents.coding_agent.ask_groq_json", side_effect=RuntimeError("API down")):
        result = analyze_coding_doubt(
            language="Java",
            question="Reverse a linked list",
            user_code="class Solution {}",
            error_output="NullPointerException at line 12",
        )

    assert result.language == "Java"
    assert any("NullPointerException" in issue for issue in result.issues_in_your_code)
    assert result.corrected_user_code == "class Solution {}"
    assert "Unavailable" in result.complexity.optimal_time


def test_answer_coding_followup_includes_context():
    captured = []

    def fake_ask_groq(prompt: str) -> str:
        captured.append(prompt)
        return "Because starting at i + 1 ensures index i is never paired with itself."

    with patch("agents.coding_agent.ask_groq", side_effect=fake_ask_groq):
        answer = answer_coding_followup(
            language="Python",
            question="Two Sum",
            user_code="for i in range(n): ...",
            analysis_context={"optimal_explanation": "Use hash map"},
            follow_up_question="Why did j = 0 fail on [3, 3]?",
        )

    assert "i + 1" in answer
    assert "Use hash map" in captured[0]
    assert "Why did j = 0 fail on [3, 3]?" in captured[0]


def test_coding_api_endpoints():
    client = TestClient(app)

    lang_resp = client.get("/coding/languages")
    assert lang_resp.status_code == 200
    assert lang_resp.json()["languages"] == SUPPORTED_LANGUAGES

    bad_resp = client.post(
        "/coding/analyze",
        json={"language": "Python", "question": "   ", "user_code": "pass"},
    )
    assert bad_resp.status_code == 400

    mock_result = CodingAnalysisResult(
        language="C++",
        issues_in_your_code=["Missing return statement on empty vector"],
        corrected_user_code="int solve(vector<int>& a) { if (a.empty()) return 0; return a[0]; }",
        approach_explanation="Added empty check.",
        is_user_approach_optimal=True,
        optimal_solution_code="int solve(vector<int>& a) { if (a.empty()) return 0; return a[0]; }",
        optimal_explanation="Already O(1) time and space.",
        complexity={
            "user_approach_time": "O(1)",
            "user_approach_space": "O(1)",
            "optimal_time": "O(1)",
            "optimal_space": "O(1)",
            "explanation": "Constant time lookup.",
        },
        edge_cases=["Empty vector"],
        dry_run="Returns 0 when empty.",
    )

    with patch("main.analyze_coding_doubt", return_value=mock_result):
        ok_resp = client.post(
            "/coding/analyze",
            json={
                "language": "C++",
                "question": "Return first element or 0",
                "user_code": "int solve(vector<int>& a) { return a[0]; }",
            },
        )
    assert ok_resp.status_code == 200
    data = ok_resp.json()
    assert data["language"] == "C++"
    assert data["is_user_approach_optimal"] is True

    with patch("main.answer_coding_followup", return_value="Guard with a.empty()."):
        chat_resp = client.post(
            "/coding/chat",
            json={
                "language": "C++",
                "question": "Return first element or 0",
                "user_code": "int solve(vector<int>& a) { return a[0]; }",
                "analysis_context": data,
                "follow_up_question": "How do I prevent out-of-bounds?",
            },
        )
    assert chat_resp.status_code == 200
    assert chat_resp.json()["answer"] == "Guard with a.empty()."


def test_extract_question_from_image_and_docx():
    with patch("agents.coding_agent.ask_groq_vision", return_value="Given an array nums, return max subarray sum.") as mock_vis:
        extracted_img = extract_question_from_input(image_data="data:image/png;base64,AAAA")
    assert "max subarray sum" in extracted_img
    mock_vis.assert_called_once()

    # Build a valid in-memory .docx file
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(
            "word/document.xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            "<w:body><w:p><w:r><w:t>Find the longest palindromic substring.</w:t></w:r></w:p></w:body>"
            "</w:document>",
        )
    b64_docx = base64.b64encode(buf.getvalue()).decode("ascii")
    data_url = f"data:application/vnd.openxmlformats-officedocument.wordprocessingml.document;base64,{b64_docx}"

    extracted_doc = extract_question_from_input(file_name="problem.docx", file_content=data_url)
    assert extracted_doc == "Find the longest palindromic substring."


def test_coding_extract_and_image_analyze_endpoints():
    client = TestClient(app)

    empty_extract = client.post("/coding/extract-question", json={})
    assert empty_extract.status_code == 400

    with patch("agents.coding_agent.ask_groq_vision", return_value="Check if string is a valid palindrome."):
        ext_resp = client.post(
            "/coding/extract-question",
            json={"image_data": "data:image/png;base64,AAAA"},
        )
    assert ext_resp.status_code == 200
    assert "valid palindrome" in ext_resp.json()["extracted_question"]

    sample_json = json.dumps({
        "issues_in_your_code": ["Only checks first and last characters"],
        "corrected_user_code": "def is_pal(s): return s == s[::-1]",
        "approach_explanation": "Compare entire reversed string or use two pointers.",
        "is_user_approach_optimal": True,
        "optimal_solution_code": "def is_pal(s): return s == s[::-1]",
        "optimal_explanation": "Linear scan.",
        "complexity": {
            "user_approach_time": "O(n)",
            "user_approach_space": "O(n)",
            "optimal_time": "O(n)",
            "optimal_space": "O(1)",
            "explanation": "Two pointers uses O(1) extra space.",
        },
        "edge_cases": ["Empty string"],
        "dry_run": "'aba' -> True",
    })

    with patch("agents.coding_agent.ask_groq_vision", return_value="Check if string is a valid palindrome."), \
         patch("agents.coding_agent.ask_groq_json", return_value=sample_json):
        analyze_resp = client.post(
            "/coding/analyze",
            json={
                "language": "Python",
                "question": "",
                "user_code": "def is_pal(s): return s[0] == s[-1]",
                "question_image_data": "data:image/png;base64,AAAA",
            },
        )
    assert analyze_resp.status_code == 200
    body = analyze_resp.json()
    assert "valid palindrome" in body["extracted_question"]
    assert "is_pal" in body["corrected_user_code"]
