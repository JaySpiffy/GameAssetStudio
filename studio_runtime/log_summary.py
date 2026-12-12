"""Bounded, credential-redacted logs shared by MCP and runtime diagnostics."""
import re

def _redact_log_line(line: str) -> str:
    keys = r'(?:authorization|api[_-]?key|access[_-]?token|refresh[_-]?token|password|passwd|client[_-]?secret)'
    for quote in ('"', "'"):
        pattern = rf'(?i)({keys}["\']?\s*[:=]\s*){quote}(?:\\.|[^{quote}\\])*{quote}'
        line = re.sub(pattern, lambda match: match[1] + quote + '[REDACTED]' + quote, line)
    line = re.sub(r"(?i)((?:bearer|basic)\s+)[^\s\"',}]+", r"\1[REDACTED]", line)
    line = re.sub(r"(?i)((?:authorization|api[_-]?key|access[_-]?token|refresh[_-]?token|password|passwd|client[_-]?secret)[\"']?\s*[:=]\s*[\"']?)[^\s\"',}&]+",
                  r"\1[REDACTED]", line)
    return re.sub(r"\b(?:sk-|hf_)[A-Za-z0-9_-]{12,}", "[REDACTED]", line)


def error_summary(lines: list[str]) -> list[str]:
    pattern = re.compile(r"(?:\b\w*(?:Error|Exception)\b\s*:|Exception during processing|Error occurred when executing|exception_message|\[.*Error\])", re.I)
    result = []
    for line in lines:
        if pattern.search(line) and line.strip() not in result:
            # Tensor dumps and credentials must not dominate a status response.
            clean = re.split(r"(?:current_inputs|tensor\()", _redact_log_line(line), maxsplit=1)[0][:600]
            if clean and clean not in result:
                result.append(clean)
    return result[-5:]


def readable_log_tail(lines: list[str], limit: int = 30) -> list[str]:
    limit = max(0, min(200, int(limit)))
    if not limit:
        return []
    lines = [_redact_log_line(str(line))[:1000] for line in lines]
    summary = error_summary(lines)
    tail = [line for line in lines[-limit:] if line not in summary]
    summary = summary[-limit:]
    remaining = limit - len(summary)
    return summary + (tail[-remaining:] if remaining else [])
