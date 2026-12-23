"""ASGI entry point: uvicorn reachpilot.main:app"""

from reachpilot.app import create_app

app = create_app()
