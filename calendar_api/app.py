"""
Fastapi application for calendar service.
"""
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
import uvicorn
from .routes import router
from .database import Calendardatabase

app = FastAPI(
    title = "Research Assistant Calendar API",
    description = "Calendar API for research paper reading schedule (simplified)",
    version = "2.0.0",
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=['*'],
    allow_credentials=True,
    allow_methods=['*'],
    allow_headers=['*'],
)
app.include_router(router, prefix="/api/v1")

@app.get("/health")
async def health_check():
    return {'status': 'healthy', 'database': 'connected', 'service': 'calendar-api'}
@app.on_event('startup')
async def startup():
    Calendardatabase()
    print("Calendar database initialized")
def run_server(host: str= "0.0.0.0", port: int = 8000):
    uvicorn.run(app, host=host, port=port)
if __name__ == "__main__":
    run_server()
    