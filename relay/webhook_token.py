"""Read a workflow's webhook credential from the local Relay host."""
import argparse
from .db import Session, WorkflowRow


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workflow_id")
    args = parser.parse_args()
    with Session() as db:
        row = db.get(WorkflowRow, args.workflow_id)
        if not row or not any(node["kind"] == "webhook" for node in row.definition["nodes"]):
            parser.error("No workflow with a webhook trigger matches this ID")
        print(row.webhook)


if __name__ == "__main__":
    main()
