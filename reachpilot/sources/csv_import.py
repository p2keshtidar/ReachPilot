"""Organisations from the user's own CSV (e.g. existing customers with consent)."""

import csv
import io
from pathlib import Path

from reachpilot.models import LEGAL_BASES
from reachpilot.profile import TargetProfile
from reachpilot.sources.base import Candidate


class CSVSource:
    name = "csv"

    def __init__(self, path: Path | None = None, text: str | None = None) -> None:
        self.text = text if text is not None else Path(path).read_text(encoding="utf-8-sig")
        self.label = str(path) if path else "upload.csv"

    def search(self, profile: TargetProfile, limit: int) -> list[Candidate]:
        out = []
        for i, row in enumerate(csv.DictReader(io.StringIO(self.text))):
            row = {k.strip().lower(): (v or "").strip() for k, v in row.items() if k}
            if not row.get("name"):
                continue
            basis = row.get("legal_basis") or "none"
            out.append(
                Candidate(
                    name=row["name"],
                    city=row.get("city", ""),
                    website=row.get("website") or None,
                    email=row.get("email") or None,
                    phone=row.get("phone") or None,
                    legal_basis=basis if basis in LEGAL_BASES else "none",
                    source=self.name,
                    source_url=f"{self.label}#row{i + 2}",
                    raw=row,
                )
            )
            if len(out) >= limit:
                break
        return out
