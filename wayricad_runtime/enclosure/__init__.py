"""Shared local enclosure screening for board and winding studies."""


def check(condition, message):
    if not condition:
        raise ValueError(message)
