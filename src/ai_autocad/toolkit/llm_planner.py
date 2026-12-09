"""Tầng AI: yêu cầu ngôn ngữ tự nhiên -> DrawingSpec (JSON), có vòng tự sửa lỗi.

Luồng: prompt -> Claude (structured output theo JSON Schema) -> validator
       -> nếu có lỗi, gửi lỗi lại cho Claude sửa (tối đa N vòng).
Cần: pip install anthropic  và  ANTHROPIC_API_KEY (hoặc `ant auth login`).
"""
from __future__ import annotations

import json

from .spec_schema import DRAWING_SPEC_SCHEMA, SPEC_RULES
from .validator import validate

MODEL = "claude-opus-5-5"

SYSTEM = ("Bạn là kiến trúc sư triển khai bản vẽ CAD. Nhiệm vụ: chuyển yêu cầu của người dùng "
          "thành DrawingSpec JSON cho mặt bằng 1 tầng.\n" + SPEC_RULES)


def plan(request: str, max_rounds: int = 3, verbose: bool = True) -> dict:
    import anthropic

    client = anthropic.Anthropic()
    messages = [{"role": "user", "content": request}]
    spec: dict = {}
    for round_ in range(1, max_rounds + 1):
        resp = client.beta.messages.create(
            model=MODEL,
            max_tokens=16000,
            system=SYSTEM,
            messages=messages,
            output_config={"effort": "medium",
                           "format": {"type": "json_schema", "schema": DRAWING_SPEC_SCHEMA}},
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
        if resp.stop_reason == "refusal":
            raise RuntimeError("Model từ chối yêu cầu")
        text = next(b.text for b in resp.content if b.type == "text")
        spec = json.loads(text)
        errors = validate(spec)
        if verbose:
            print(f"[vòng {round_}] {len(spec['rooms'])} phòng, {len(errors)} lỗi")
        if not errors:
            return spec
        messages += [
            {"role": "assistant", "content": resp.content},
            {"role": "user", "content": "Bản vẽ có lỗi, hãy sửa và trả lại toàn bộ JSON:\n- " + "\n- ".join(errors)},
        ]
    raise ValueError("Không tạo được spec hợp lệ sau %d vòng. Lỗi cuối: %s" % (max_rounds, validate(spec)))
