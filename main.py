"""Runs the orchestrator on sample payloads (in-process, no servers needed) and prints the results."""
from orchestrator.graph import graph

PAYLOADS = {
    "TC-01 Text only": {"text": "Government has announced free laptops for all university students.", "image": None},
    "TC-02 Image only": {"text": "", "image": "uploads/protest_lahore.jpg"},
    "TC-03 Hybrid": {"text": "This incident happened in Lahore yesterday.", "image": "uploads/protest_lahore.jpg"},
    "TC-04 Empty": {"text": "", "image": None},
    "TC-05 AI image + caption": {"text": "Minister seen at the protest last night.", "image": "uploads/ai_minister.png"},
    "TC-06 text=None + image": {"text": None, "image": "uploads/flood_edited.jpg"},
}
ALL = ["image_forensics", "claim_verification", "provenance_tracing"]

if __name__ == "__main__":
    for name, payload in PAYLOADS.items():
        result = graph.invoke(payload)
        log = result.get("execution_log", [])
        ran = [e["node"] for e in log]
        t0 = log[0]["start"] if log else 0
        print(f"\n=== {name} -> {result['modality']} ===")
        for e in log:
            print(f"  {e['node']:<20} start {1000*(e['start']-t0):7.1f} ms   end {1000*(e['end']-t0):7.1f} ms")
        print(f"  skipped: {', '.join(s for s in ALL if s not in ran) or 'none'}")
        if "final" in result:
            f = result["final"]
            print(f"  verdict: {f['overall_verdict']} ({f['overall_confidence']:.0%}){'  -> needs review' if f['needs_review'] else ''}")

    with open("graph.mmd", "w") as f:
        f.write(graph.get_graph().draw_mermaid())
    print("\nGraph diagram written to graph.mmd")
