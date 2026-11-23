"""Resource-limited subprocess entry point for untrusted PDF extraction."""

import json
import sys

try:
    import resource

    resource.setrlimit(resource.RLIMIT_CPU, (12, 12))
    memory_limit = 384 * 1024 * 1024
    resource.setrlimit(resource.RLIMIT_AS, (memory_limit, memory_limit))
except (ImportError, AttributeError, OSError, ValueError):
    # The API also enforces a wall-clock timeout and container resource limits.
    pass

from app.documents import DocumentProcessingError, extract_pdf_text


def main() -> int:
    max_upload_bytes = int(sys.argv[1])
    max_text_characters = int(sys.argv[2])
    data = sys.stdin.buffer.read(max_upload_bytes + 1)
    try:
        text = extract_pdf_text(data, max_upload_bytes, max_text_characters)
        result = {"text": text}
    except DocumentProcessingError as exc:
        result = {"error": type(exc).__name__, "detail": str(exc)}
    sys.stdout.buffer.write(json.dumps(result, ensure_ascii=False).encode("utf-8"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
