"""What the app reads from its own folder is read when it starts. A table opened later would belong to the next version if the app has been updated
in the meantime, and the one that is running would answer with errors."""

from reachpilot import audience, choices, employers, facts, geo, intent, meaning, named, projects, replies, spelling, spots, talk, told, ways, where
from reachpilot.ui import templates
from reachpilot.web import site

TABLES = (
    where.table,
    told._groups,
    told._unlike,
    choices._english,
    choices._labels,
    named._called,
    named._heads,
    facts.facts,
    spelling.known,
    spelling.targets,
    geo._codes,
    employers._corporations,
    audience.audiences,
    ways.ways,
    projects.kinds,
    spots.learned,
    site.shared,
    meaning.weights,
    talk.model,
    replies.model,
    intent.model,  # learns for half a second, so that the first sentence somebody types is answered at once
)


def read_everything() -> None:
    templates.env.auto_reload = False
    for name in templates.env.list_templates():
        templates.env.get_template(name)
    for table in TABLES:
        table()
