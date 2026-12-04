"""Run from the Surf website repo with uvicorn surf_chat.asgi:app."""

from flask import Flask
from app import create_app as create_website_app

from .integration import attach_chat

website = create_website_app()
if not isinstance(website, Flask):
    raise RuntimeError("Run surf_chat.asgi from the Surf website repository, alongside its app/ Flask package. Use app:app for the standalone chat preview.")
app = attach_chat(website)
