import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

STATS_PATH = Path("docs/stats.json")

def main():
    if STATS_PATH.exists():
        data = json.loads(STATS_PATH.read_text(encoding="utf-8"))
    else:
        data = {"actresses": [], "codes": []}

    actresses = data.get("actresses", [])
    codes = data.get("codes", [])

    actress_tags = Counter()
    for a in actresses:
        for t in str(a.get("tags", "")).split(","):
            t = t.strip()
            if t:
                actress_tags[t] += 1

    code_tags = Counter()
    for c in codes:
        for t in str(c.get("category", "")).split(","):
            t = t.strip()
            if t:
                code_tags[t] += 1

    payload = {
        "updatedAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "actressTotal": len(actresses),
        "amateurTotal": sum(1 for a in actresses if a.get("isAmateur")),
        "codeTotal": len(codes),
        "actressTagCounts": dict(actress_tags.most_common()),
        "codeTagCounts": dict(code_tags.most_common()),
        "actresses": actresses,
        "codes": codes,
    }

    STATS_PATH.parent.mkdir(parents=True, exist_ok=True)
    STATS_PATH.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

if __name__ == "__main__":
    main()
