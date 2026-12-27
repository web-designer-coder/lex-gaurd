from pathlib import Path

from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.main import create_app


def create_web():
    app = create_app()
    static = Path(__file__).parent / "static"

    async def index():
        return FileResponse(static / "index.html", headers={"Cache-Control": "no-cache"})

    for path in ("/", "/login", "/register", "/join", "/workspace"):
        app.add_api_route(path, index, methods=["GET"], include_in_schema=False)

    app.mount("/", StaticFiles(directory=static), name="frontend")
    return app
