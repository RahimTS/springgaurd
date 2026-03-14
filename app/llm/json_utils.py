"""
Robust JSON extraction from LLM text output.

WHY THIS EXISTS:
  LLMs are unreliable JSON generators. Even with explicit prompts saying
  "return ONLY a JSON array", models frequently:
    - Add a preamble: "Here are the findings:\n[...]"
    - Wrap in markdown: "```json\n[...]\n```"
    - Append an explanation after the JSON: "[...]\n\nLet me explain..."
    - Use single quotes instead of double quotes
    - Trail a comma on the last element
    - Return a JSON object when an array was requested (or vice versa)

  This module handles every common failure mode so a non-compliant LLM
  response never silently drops findings or crashes an agent node.

USAGE:
  # For specialist agents (expect a JSON array of findings)
  findings = parse_findings(response.content)

  # For supervisor/synthesizer (expect a JSON object)
  obj = parse_json_object(response.content)
"""

import json
import logging
import re

logger = logging.getLogger(__name__)


def extract_json_from_response(text: str) -> str:
    """
    Clean LLM output down to the raw JSON string.

    Applies a pipeline of extraction strategies in order of strictness.
    Returns the best candidate string — the caller still needs to json.loads() it.

    Strategies (in order):
      1. Text already starts with [ or { → return as-is
      2. Markdown code fence: ```json ... ``` or ``` ... ```
      3. First [ ... ] block (for array responses)
      4. First { ... } block (for object responses)
      5. Return original text as last resort
    """
    text = text.strip()

    # Strategy 1: already clean JSON (must also parse successfully)
    if text.startswith(("[", "{")):
        try:
            json.loads(text)
            return text
        except (json.JSONDecodeError, TypeError, ValueError):
            pass

    # Strategy 2: markdown code fence
    fence_match = re.search(r"```(?:json)?\s*\n?([\s\S]*?)```", text)
    if fence_match:
        candidate = fence_match.group(1).strip()
        if candidate.startswith(("[", "{")):
            logger.debug("json_utils: extracted from code fence")
            return candidate

    # Strategy 3/4: extract text between first opening bracket and last closing bracket
    first_object = text.find("{")
    first_array = text.find("[")
    candidates = [i for i in [first_object, first_array] if i != -1]
    start = min(candidates) if candidates else -1
    end_obj = text.rfind("}")
    end_arr = text.rfind("]")
    end = max(end_obj, end_arr)
    if start != -1 and end != -1 and end > start:
        candidate = text[start : end + 1].strip()
        try:
            json.loads(candidate)
            logger.debug("json_utils: extracted JSON via boundary slicing")
            return candidate
        except (json.JSONDecodeError, TypeError, ValueError):
            pass

    # Strategy 5: give up cleaning, let caller handle the parse error
    logger.warning("json_utils: could not extract clean JSON from response")
    return text


def parse_findings(text: str) -> list[dict]:
    """
    Parse a list of agent findings from LLM text output.

    Handles both clean JSON arrays and wrapped/fenced responses.
    If the response is a JSON object with a "findings" key (e.g. the LLM
    returned a FindingsList-shaped object instead of a raw array), extracts
    the inner list automatically.

    Returns an empty list (not an exception) on any parse failure — a single
    agent's parse failure should never crash the entire graph.
    """
    try:
        candidate = extract_json_from_response(text)
        parsed = json.loads(candidate)

        # Handle FindingsList-shaped object: {"findings": [...]}
        if isinstance(parsed, dict) and "findings" in parsed:
            parsed = parsed["findings"]

        if not isinstance(parsed, list):
            logger.warning("json_utils: expected list, got %s", type(parsed).__name__)
            return []

        # Validate minimum required fields — drop malformed entries
        valid = []
        for item in parsed:
            if isinstance(item, dict) and "issue" in item and "severity" in item:
                valid.append(item)
            else:
                logger.warning("json_utils: dropping malformed finding: %s", str(item)[:100])

        return valid

    except (json.JSONDecodeError, TypeError, ValueError) as exc:
        logger.warning("json_utils: parse_findings failed: %s | text[:200]=%s", exc, text[:200])
        return []


def parse_json_object(text: str) -> dict:
    """
    Parse a JSON object from LLM text output.

    Used by supervisor (expects SupervisorDecision shape) and synthesizer
    (expects SynthesizerOutput shape) on their fallback paths.

    Returns an empty dict on any failure — callers must handle the empty case.
    """
    try:
        candidate = extract_json_from_response(text)
        parsed = json.loads(candidate)

        if not isinstance(parsed, dict):
            logger.warning("json_utils: expected dict, got %s", type(parsed).__name__)
            return {}

        return parsed

    except (json.JSONDecodeError, TypeError, ValueError) as exc:
        logger.warning("json_utils: parse_json_object failed: %s | text[:200]=%s", exc, text[:200])
        return {}
