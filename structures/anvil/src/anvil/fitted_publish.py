"""Publish a complete installed study or wall bundle after a short Windows sharing conflict."""
from time import sleep


def publish_new(operation, target, checkpoint=lambda: None):
    for delay in (0., .05, .15, .4):
        if delay:
            sleep(delay)
            checkpoint()
        if target.exists() or target.is_symlink():
            raise FileExistsError(f"Choose a fresh destination for {target.name}.")
        try:
            return operation()
        except PermissionError as exc:
            if (getattr(exc, "winerror", None) not in (5, 32, 33) or delay == .4
                    or target.exists() or target.is_symlink()):
                raise
