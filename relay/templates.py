def templates():
    examples = [
        ("Internship email analyzer", "Filter sample messages for internships and surface their requirements.",
         "gmail", {"query": "is:unread internship"}, "internships"),
        ("GitHub issue analyzer", "Summarize sample issues by category.",
         "github", {"repository": "example/sample"}, "issues"),
        ("Research text summarizer", "Summarize a sample research abstract locally.",
         "summarize", {"text": "The study compared urban tree coverage across four districts. "
          "Areas with denser canopies had lower afternoon surface temperatures. "
          "The authors recommend prioritizing shade around schools and transit stops."}, None),
        ("API response analyzer", "Read a fixture response and extract its payload.",
         "http", {"url": "https://example.com/api/status"}, None),
        ("Daily AI briefing generator", "Combine the current date with a local sample briefing.",
         "datetime", {}, "briefing"),
    ]
    workflows = []
    for name, description, tool, args, operation in examples:
        nodes = [
            {"id": "start", "kind": "manual", "label": "Manual trigger", "x": 0, "y": 40},
            {"id": "collect", "kind": "tool", "label": {"gmail": "Read sample emails",
             "github": "Fetch sample issues", "summarize": "Summarize text",
             "http": "Read sample response", "datetime": "Get current date"}[tool],
             "x": 260, "y": 40, "config": {"tool": tool, "args": args}},
        ]
        if operation:
            nodes.append({"id": "analyze", "kind": "agent", "label": "Analyze sample data",
                          "x": 520, "y": 40, "config": {"operation": operation, "prompt": description}})
        nodes.append({"id": "output", "kind": "output", "label": "Workflow output",
                      "x": 260 * len(nodes), "y": 40,
                      "config": {"path": "body"} if tool == "http" else {}})
        workflows.append({"name": name, "description": description, "demo": True, "nodes": nodes,
                          "edges": [{"source": a["id"], "target": b["id"]} for a, b in zip(nodes, nodes[1:])]})
    return workflows


def sample_analysis(operation, data):
    if operation == "internships":
        return {"source": "demo fixtures", "opportunities": [
            {"opportunity": item["subject"], "requirements": item["snippet"]}
            for item in data["items"] if "internship" in item["subject"].lower()]}
    if operation == "issues":
        counts = {}
        for item in data["items"]:
            for label in item["labels"]:
                counts[label] = counts.get(label, 0) + 1
        return {"source": "demo fixtures", "issue_count": len(data["items"]), "categories": counts}
    if operation == "briefing":
        return {"source": "sample editorial content", "generated_at": data["iso"],
                "briefing": ["Review workflow failures.", "Check dataset freshness.", "Review pending approvals."]}
    return {"source": "local demo analysis", "input": data}
