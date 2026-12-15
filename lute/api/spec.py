"""
App for writing the OpenAPI document without a database or config:

    flask --app lute.api.spec openapi write openapi.json

The committed openapi.json must match the code; CI checks it.
"""

from flask import Flask
from lute.api import init_api


def create_app():
    "Flask app with only the api routes registered."
    app = Flask("lute")
    init_api(app)
    return app
