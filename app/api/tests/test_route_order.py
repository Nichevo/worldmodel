"""No call's address may be caught by a broader one added before it.

Routes match in the order they are added, and a path parameter's checks (a pattern, a fixed list of
names) are only applied after the match. So /calls/{call_id} caught /calls/you-vs and answered 422,
and /space/{name} did the same to /space/passes, and both pages failed every time."""

import re

from worldmodel_api.main import app


def _shape(path: str) -> re.Pattern:
    return re.compile("^" + re.sub(r"\{[^}]+\}", "[^/]+", path) + "$")


def test_no_address_hidden_behind_an_earlier_one():
    paths = list(app.openapi()["paths"].items())  # in the order the routes were added
    hidden = []
    for i, (path, ops) in enumerate(paths):
        for earlier, eops in paths[:i]:
            if "{" in earlier and set(ops) & set(eops) and _shape(earlier).match(path):
                hidden.append(f"{path} is caught by {earlier}")
                break
    assert not hidden, "; ".join(hidden)
