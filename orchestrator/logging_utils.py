"""Records which node ran, when, and whether it succeeded (OR-04)."""
import time


def log_entry(node: str, start: float, status: str = "ok") -> list[dict]:
    end = time.perf_counter()
    return [{"node": node, "start": start, "end": end, "ms": round((end - start) * 1000, 2), "status": status}]
