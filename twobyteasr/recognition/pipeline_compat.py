"""Compatibility for callers of the historical, shared subtitle_core namespace.

The desktop still owns active glossaries and provider configuration. Loading a
text rule should never initialize the desktop to discover those services.
"""


def legacy_attribute(name):
    """Resolve old explicit imports from stage modules on demand."""
    if name.startswith("_"):
        raise AttributeError(name)
    import subtitle_core
    return getattr(subtitle_core, name)


def legacy_callback(name):
    """A stage can replace a service for a run without changing the facade."""
    def call(*args, **kwargs):
        return legacy_attribute(name)(*args, **kwargs)

    return call
