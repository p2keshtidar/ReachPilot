"""Generate the invented, labeled demo data set used by scripts/evaluate.py (no real companies or people)."""

import json
import random
from pathlib import Path

rng = random.Random(42)
ROLES = {
    "Backend-Entwicklung (Python)": ("backend", "Python, FastAPI, PostgreSQL, REST-APIs"),
    "Backend-Entwicklung (Java/Spring)": ("backend", "Java, Spring Boot, Microservices"),
    "KI & Automatisierung": ("ki", "LLMs, Python, Agenten, Prozessautomatisierung"),
    "Data Engineering": ("data", "SQL, Python, ETL-Pipelines, Data Warehouse"),
    "Data Analytics / BI": ("data", "Power BI, SQL, Excel, Reporting"),
    "DevOps & Cloud": ("devops", "Docker, Kubernetes, CI/CD, Linux"),
    "IT-Support (Python-Skripte)": ("support", "Helpdesk, Tickets, Windows, etwas Python-Scripting"),
    "IT-Vertrieb / Inside Sales Software": ("sales", "Kundengewinnung, CRM, Software-Lösungen, Python-Grundkenntnisse von Vorteil"),
    "SAP-Beratung": ("sap", "SAP S/4HANA, Customizing, Beratung"),
    "Frontend (React)": ("frontend", "React, TypeScript, CSS"),
    "Marketing Analytics": ("marketing", "Google Analytics, Kampagnen, Excel"),
}
NEAR = ["Frankfurt am Main", "Eschborn", "Offenbach", "Darmstadt", "Bad Homburg", "Remote"]
FAR = ["Hamburg", "München", "Berlin", "Köln", "Leipzig"]
PREFIX = ["Nord", "Blau", "Rhein", "Main", "Alpha", "Kern", "Licht", "Stern", "Wald", "Fluss", "Kraft", "Neo"]
SUFFIX = ["Data", "Soft", "Tech", "Systems", "Digital", "Labs", "Werk", "Logic"]
LIKED = {"backend", "ki", "data", "devops"}


def main() -> None:
    rows = []
    for i in range(110):
        role = rng.choice(list(ROLES))
        kind, desc = ROLES[role]
        city = rng.choice(NEAR) if rng.random() < 0.7 else rng.choice(FAR)
        company = f"{rng.choice(PREFIX)}{rng.choice(SUFFIX)} GmbH"
        label = int(kind in LIKED and city in NEAR)
        if rng.random() < 0.06:
            label = 1 - label
        rows.append({"id": i, "company": company, "city": city, "title": f"Werkstudent {role} (m/w/d)", "description": desc, "label": label})
    out = Path(__file__).resolve().parents[1] / "data" / "demo" / "labeled_jobs.jsonl"
    out.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
    print(f"{len(rows)} rows, {sum(r['label'] for r in rows)} positive -> {out}")


if __name__ == "__main__":
    main()
