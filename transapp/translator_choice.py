# SPDX-License-Identifier: AGPL-3.0-only
"""Which model translates a project: this app's own model ("gemma"), always. Every translation of a project reads it
(the first run, a page's and a line's re-translation, an added box, "Finish the rest"); a request for another model is
refused. Lines a person's own AI agent or the person writes are not this app's (who.py)."""

CHOICES = ("gemma",)
DEFAULT = "gemma"


def offered(cfg):
    """The choices this app offers: ("gemma",)."""
    return (DEFAULT,)


def on(cfg):
    return False


def resolve(o, form, cfg):
    """Jobs.resolve_options' part: options.translator -> {} (this app's own model). Another name is refused (ValueError)."""
    o = o if isinstance(o, dict) else {}
    v = o.get("translator")
    if v not in (None, "", DEFAULT):
        raise ValueError("translator: this app translates with its own model only (gemma)")
    return {}


def of(job):
    """A project's translator: "gemma"."""
    return DEFAULT
