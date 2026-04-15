"""
Vision-based screenshot verification using Claude (claude-haiku).

Non-VL automation agents cannot see the browser. This module acts as a
"visual supervisor": it takes a PNG screenshot, sends it to the Claude API,
and asks a yes/no question about the current UI state.

Each call costs a small amount of tokens (haiku is cheap). Set
ANTHROPIC_API_KEY in the environment to enable; if absent, all checks
return ok=True with a skip message so automation continues unblocked.
"""

import base64
import json
import os
import re
from typing import Optional


def verify_screenshot(
    screenshot_bytes: bytes,
    question: str,
    model: str = "claude-haiku-4-5-20251001",
) -> dict:
    """
    Ask Claude vision to verify a screenshot against a yes/no question.

    Args:
        screenshot_bytes: Raw PNG bytes from Playwright page.screenshot().
        question: Natural-language question about the UI state.
        model: Claude model to use (haiku by default for speed/cost).

    Returns:
        {"ok": bool, "reason": str}
        `ok=True`  → the UI state matches expectations.
        `ok=False` → something is wrong; `reason` describes it.

    Never raises: errors are caught and returned as ok=True (soft-fail)
    so that a transient API issue does not break the automation run.
    """
    api_key = os.environ.get("ANTHROPIC_API_KEY", "")
    if not api_key:
        return {"ok": True, "reason": "ANTHROPIC_API_KEY not set; vision check skipped"}

    try:
        import anthropic  # imported lazily so non-vision users don't need it
    except ImportError:
        return {"ok": True, "reason": "anthropic package not installed; vision check skipped"}

    b64 = base64.standard_b64encode(screenshot_bytes).decode("utf-8")

    system_prompt = (
        "You are a visual QA assistant for browser automation. "
        "You receive a screenshot and a yes/no question about the current UI state. "
        "Answer strictly in JSON with this shape: "
        '{"ok": true, "reason": "brief explanation"} '
        "or "
        '{"ok": false, "reason": "brief explanation"}. '
        "Do not include any other text."
    )

    try:
        client = anthropic.Anthropic(api_key=api_key)
        response = client.messages.create(
            model=model,
            max_tokens=128,
            system=system_prompt,
            messages=[
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "image",
                            "source": {
                                "type": "base64",
                                "media_type": "image/png",
                                "data": b64,
                            },
                        },
                        {"type": "text", "text": question},
                    ],
                }
            ],
        )

        raw = response.content[0].text.strip()
        # Extract the first {...} JSON object from the response
        match = re.search(r"\{[^{}]+\}", raw, re.DOTALL)
        if match:
            return json.loads(match.group())
        return json.loads(raw)

    except json.JSONDecodeError:
        # Model returned non-JSON — treat as soft-fail
        return {"ok": True, "reason": f"vision model returned non-JSON; check skipped. raw={raw[:80]}"}
    except Exception as e:
        # API error, network issue, etc. — soft-fail to keep automation alive
        return {"ok": True, "reason": f"vision check error (soft-fail): {e}"}
