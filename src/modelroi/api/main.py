from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from modelroi.api.studio import router

app = FastAPI(title="ModelROI", version="0.1.0")


@app.get("/health")
def health():
    return {"status": "ok"}


app.include_router(router)
bundle = Path(__file__).resolve().parents[3] / "web" / "dist"
if bundle.is_dir():
    app.mount("/", StaticFiles(directory=bundle, html=True), name="studio")
