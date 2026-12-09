"""Call a route's handler the way the API calls it for the ids in its path.

A route does not read a UUID-keyed id from its path as text: it declares the id as a dependency
(`Depends(path_id(...))` in app/item_ids.py) and is handed the id in its standard spelling. A unit
test that calls the handler function directly would skip that step, so tests go through
`through_door`, which runs each such dependency on what the test "typed" and then calls the handler.
If a handler stopped declaring the dependency, the typed id would reach it unchanged and the tests
that type an id oddly would fail.
"""
import inspect


async def through_door(handler, /, **given):
    """`await handler(...)` with every id it takes through a door put through that door first.
    `given` holds the handler's arguments by name; a path id is given as it was typed. An argument
    only the door reads (the kind of item, on a route whose path names it) may be given too."""
    wanted = inspect.signature(handler).parameters
    args = dict(given)
    for name, parameter in wanted.items():
        door = getattr(parameter.default, "dependency", None)
        if getattr(door, "path_id_params", None) and name in given:
            reads = inspect.signature(door).parameters
            args[name] = await door(**{n: given[n] for n in reads})
    return await handler(**{k: v for k, v in args.items() if k in wanted})
