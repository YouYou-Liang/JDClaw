import json
from pathlib import Path
from typing import Dict, Optional, Set


class CrawlState:
    def __init__(self, path: str) -> None:
        self.path = Path(path)
        self.seen: Set[str] = set()
        self._load()

    def has_seen(self, company: str, job_id: str) -> bool:
        return self._key(company, job_id) in self.seen

    def mark_seen(self, company: str, job_id: str) -> None:
        self.seen.add(self._key(company, job_id))

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload: Dict[str, object] = {"seen": sorted(self.seen)}
        self.path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    def _load(self) -> None:
        if not self.path.exists():
            return
        payload = json.loads(self.path.read_text(encoding="utf-8"))
        self.seen = set(payload.get("seen", []))

    @staticmethod
    def _key(company: str, job_id: str) -> str:
        return f"{company}:{job_id}"
