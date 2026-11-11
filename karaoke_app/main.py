from fastapi import FastAPI

from api import router as api_router
from shared.utils.endpoints import DefaultEndpoints

app = FastAPI(title="Karaoke API")

DefaultEndpoints(service_name="karaoke-app").register_endpoints(app)
app.include_router(api_router)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("main:app", host="0.0.0.0", port=5000)  # noqa: S104
