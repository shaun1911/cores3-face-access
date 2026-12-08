"""FastAPI app module. ``uvicorn app.main:app`` or ``python run.py``."""
from .api import create_app

app = create_app()
