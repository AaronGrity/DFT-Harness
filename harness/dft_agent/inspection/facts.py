"""Append one traceable engineering fact, assigning its stable position in this view."""


def add_fact(
    scene,
    title,
    detail,
    routes,
    ref,
    priority=10,
    severity="observation",
    origin=None,
    *,
    stage=None,
    instances=(),
    hint=None,
):
    scene["facts"].append(
        dict(
            id="E" + str(len(scene["facts"]) + 1),
            title=title,
            detail=detail,
            routes=routes,
            ref=ref,
            priority=priority,
            severity=severity,
            origin=origin or scene["origin"],
            **({"stage": stage} if stage else {}),
            **({"instances": list(instances)} if instances else {}),
            **({"hint": hint} if hint else {}),
        )
    )
