"""Kiểm tra prompt caching của agent nhúng bằng khoá API của bạn (tốn rất ít: 2 request nhỏ, không chạy tool nào).

    ANTHROPIC_API_KEY=... python evals/cache_probe.py [--model claude-opus-5-5]

Gửi cùng một request hai lần, đúng dạng agent nhúng gửi (system có breakpoint, cache tự động, cùng bộ tool), in bốn
chỉ số usage. Lần 2 phải có cache_read_input_tokens > 0; nếu bằng 0 thì có thứ gì đó làm hỏng cache (mã thoát 1).
"""
import argparse
import sys

import anthropic

from ai_autocad import agent_service
from ai_autocad.bridge import live_tools


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=agent_service.MODEL)
    a = ap.parse_args()
    client = anthropic.Anthropic()
    req = dict(model=a.model, max_tokens=300, system=agent_service.cached_system(), tools=live_tools.CLAUDE_TOOLS,
               messages=[{"role": "user", "content": "Chỉ trả lời đúng một chữ: OK. Không gọi tool."}],
               cache_control={"type": "ephemeral"}, output_config={"effort": "low"})
    rows = []
    for i in (1, 2):
        u = client.beta.messages.create(**req).usage
        rows.append(u)
        print(f"lần {i}: input={u.input_tokens} cache_write={u.cache_creation_input_tokens} "
              f"cache_read={u.cache_read_input_tokens} output={u.output_tokens}")
    ok = (rows[1].cache_read_input_tokens or 0) > 0
    print("CACHE HOẠT ĐỘNG" if ok else "KHÔNG ĐỌC ĐƯỢC CACHE: kiểm tra phần đầu request có thay đổi giữa hai lần không")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
