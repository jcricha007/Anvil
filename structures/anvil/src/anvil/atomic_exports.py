"""Publish a completed staged file without replacing an existing output."""
import os


def publish_exclusive(stage, target):
    """Atomically expose a same-filesystem stage, refusing racing writers.

    Windows rename refuses existing targets and works where hard-link creation
    is denied (including some managed folders). POSIX rename can overwrite, so
    retain exclusive hard-link creation there. Never fall back to a copy or an
    overwrite-capable replace. The caller owns the stage and its cleanup; it
    may no longer exist after successful Windows publication.
    """
    if os.name == 'nt':
        os.rename(stage, target)
    else:
        os.link(stage, target)
