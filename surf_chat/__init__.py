"""Copy this package into the Surf Robotics website repository."""

from .server import create_app


def attach_chat(website_app, **options):
    """Serve the Flask website and its member chat through one ASGI application."""
    from .integration import attach_chat as attach
    return attach(website_app, **options)


__all__ = ["create_app", "attach_chat"]
