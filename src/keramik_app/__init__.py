def main() -> None:
    """Entry point for ``uv run keramik-app``."""
    import uvicorn

    from .config import get_settings

    s = get_settings()
    uvicorn.run("keramik_app.main:app", host=s.host, port=s.port, reload=s.reload)
