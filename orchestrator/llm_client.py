import json
import os
import re
import time
from typing import Any, Dict, List, Optional
from dotenv import load_dotenv
from groq import Groq

load_dotenv()

_api_key = os.getenv("GROQ_API_KEY")
client = Groq(api_key=_api_key) if _api_key else None

# llama-3.3-70b-versatile was shut down by Groq on 16 Aug 2026.
# Groq's recommended replacement is openai/gpt-oss-120b. You can override the
# model without touching code by adding GROQ_MODEL=<model id> to your .env.
MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")
VISION_MODEL = os.getenv("GROQ_VISION_MODEL", "meta-llama/llama-4-scout-17b-16e-instruct")


def _get_client() -> Groq:
    """Returns a configured Groq client, reading GROQ_API_KEY lazily if needed."""
    global client
    if client is not None:
        return client
    api_key = os.getenv("GROQ_API_KEY")
    if not api_key:
        raise RuntimeError("GROQ_API_KEY is not configured in environment variables or .env.")
    client = Groq(api_key=api_key)
    return client


def parse_json_response(raw_text: str) -> Dict[str, Any]:
    """Parses JSON from LLM output, resiliently stripping markdown fences or surrounding text."""
    cleaned = (raw_text or "").strip()
    fence_match = re.search(r"```(?:json)?\s*\n([\s\S]*?)\n```", cleaned, re.IGNORECASE)
    if fence_match:
        cleaned = fence_match.group(1).strip()

    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start != -1 and end > start:
            return json.loads(cleaned[start : end + 1])
        raise


def ask_groq(prompt: str) -> str:
    response = _get_client().chat.completions.create(
        model=MODEL,
        # gpt-oss is a reasoning model: reasoning tokens count toward this
        # limit, so keep it generous or the answer can get cut off.
        max_tokens=4000,
        extra_body={"reasoning_effort": "low"},
        messages=[{"role": "user", "content": prompt}],
    )
    return response.choices[0].message.content


def ask_groq_json(prompt: str) -> str:
    """Same as ask_groq but forces the model to return a JSON object,
    so the reasoning step can be parsed programmatically instead of
    scraping free-form text."""
    response = _get_client().chat.completions.create(
        model=MODEL,
        max_tokens=6000,
        extra_body={"reasoning_effort": "low"},
        response_format={"type": "json_object"},
        messages=[{"role": "user", "content": prompt}],
    )
    return response.choices[0].message.content


def ask_groq_messages(
    messages: List[Dict[str, Any]],
    json_mode: bool = False,
    max_tokens: int = 2048,
    reasoning_effort: str = "low",
) -> str:
    """Multi-turn Groq completion supporting system, user, assistant, and tool messages."""
    kwargs: Dict[str, Any] = {
        "model": MODEL,
        "max_tokens": max_tokens,
        "messages": messages,
    }
    if "gpt-oss" in MODEL.lower() or "deepseek" in MODEL.lower() or "qwen" in MODEL.lower():
        kwargs["extra_body"] = {"reasoning_effort": reasoning_effort}
    if json_mode:
        kwargs["response_format"] = {"type": "json_object"}

    for attempt in range(3):
        try:
            response = _get_client().chat.completions.create(**kwargs)
            return response.choices[0].message.content or ""
        except Exception as exc:
            msg = str(exc)
            is_tpm = "429" in msg or "rate_limit_exceeded" in msg.lower()
            if attempt < 2 and is_tpm:
                wait_match = re.search(r"try again in\s+(\d+(?:\.\d+)?)s", msg, re.IGNORECASE)
                delay = min(25.0, float(wait_match.group(1)) + 0.4) if wait_match else 4.0
                time.sleep(delay)
                continue
            raise


def ask_groq_tools(
    messages: List[Dict[str, Any]],
    tools: List[Dict[str, Any]],
    max_tokens: int = 1800,
    tool_choice: str = "auto",
) -> Dict[str, Any]:
    """Executes one tool-calling turn against Groq with TPM retry and returns normalized tool calls."""
    kwargs: Dict[str, Any] = {
        "model": MODEL,
        "max_tokens": max_tokens,
        "messages": messages,
        "tools": tools,
        "tool_choice": tool_choice,
    }
    if "gpt-oss" in MODEL.lower() or "deepseek" in MODEL.lower() or "qwen" in MODEL.lower():
        kwargs["extra_body"] = {"reasoning_effort": "low"}

    response = None
    for attempt in range(3):
        try:
            response = _get_client().chat.completions.create(**kwargs)
            break
        except Exception as exc:
            msg = str(exc)
            is_tpm = "429" in msg or "rate_limit_exceeded" in msg.lower()
            if attempt < 2 and is_tpm:
                wait_match = re.search(r"try again in\s+(\d+(?:\.\d+)?)s", msg, re.IGNORECASE)
                delay = min(25.0, float(wait_match.group(1)) + 0.4) if wait_match else 4.0
                time.sleep(delay)
                continue
            raise

    message = response.choices[0].message
    tool_calls = []
    for tc in getattr(message, "tool_calls", None) or []:
        raw_args = tc.function.arguments if tc.function else "{}"
        try:
            parsed_args = json.loads(raw_args) if isinstance(raw_args, str) else (raw_args or {})
        except json.JSONDecodeError:
            parsed_args = {}
        tool_calls.append({
            "id": tc.id,
            "name": tc.function.name if tc.function else "",
            "arguments": parsed_args,
            "raw_arguments": raw_args,
        })
    return {
        "content": message.content or "",
        "tool_calls": tool_calls,
    }


def ask_groq_vision(prompt: str, image_data_url: str) -> str:
    """Calls a multimodal Groq vision model to read text/diagrams from an image data URL."""
    response = _get_client().chat.completions.create(
        model=VISION_MODEL,
        max_tokens=3000,
        messages=[
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {"type": "image_url", "image_url": {"url": image_data_url}},
                ],
            }
        ],
    )
    return response.choices[0].message.content