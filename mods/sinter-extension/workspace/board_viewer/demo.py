"""Synthetic board for the terminal study. Never mixed with a real workspace."""

from .projection import project


def sample(*, links=False):
    review = dict(id="review", name="Review", state="idle",
                  status={"doing": "Compared the two routes. The west trail is easier before dawn."},
                  asks=[dict(id=4, run="", why="Show both routes on the overview?", blocks=38, now=True)])
    build = dict(id="build", name="Build", busy=True, status="Checking the route offline at three zoom levels.")
    design = dict(id="design", name="Design", busy=True,
                  status="Polishing the elevation profile for small displays.")
    export = dict(id="export", name="Export", busy=False,
                  status="The field guide is ready to print.")
    co = dict(id="lead", name="Coordinator", running=True, state="idle",
              asks=[dict(id=8, run="synthetic", atPc=True, blocks=42)])
    jobs = [(38, "Compare both routes to the summit", review, "review", False),
            (39, "Label the three water stops", design, "build", True),
            (40, "Check offline navigation", build, "gates", True),
            (41, "Add a short route for families", design, "plan", False),
            (42, "Publish the field guide", export, "review", False),
            (43, "Collect notes from the first hike", co, "intake", False)]
    return project(dict(projectName="Summit Trail", generatedAt="2026-12-12T17:20:00Z",
                        coordinator=co, sessions=[review], codexSessions=[build],
                        piSessions=[design], antigravity=[export], askSummary={"open": 2},
                        notRunning=[dict(id="archive", name="Research", doing="Trail survey complete.")],
                        jobs=[dict(id=n, title=title, owner=dict(id=owner["id"], name=owner["name"]),
                                   stage=stage, current=current, held=n == 42, closedAt=None)
                              for n, title, owner, stage, current in jobs]), links=links)
