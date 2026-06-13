import logging
from typing import List, Optional
from datetime import datetime
from fastapi import FastAPI, Depends, Query, HTTPException, BackgroundTasks
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.orm import Session

from app.config import settings
from app.client import TikTokScraperClient
from app.database import get_db, init_db, EngagementMetric
from app.tasks import scrape_tiktok_profile_task

logging.basicConfig(
    level=logging.INFO if settings.ENV == "production" else logging.DEBUG,
    format="[%(asctime)s] %(levelname)s in %(module)s: %(message)s"
)
logger = logging.getLogger("tiktok_fastapi")

app = FastAPI(
    title="TikTok Engagement Metrics Tracker",
    description="Live public profile metrics monitoring service with Celery, Redis, and PostgreSQL.",
    version="1.0.0"
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.on_event("startup")
def startup_event():
    logger.info("Initializing relational schema tables...")
    try:
        init_db()
        logger.info("PostgreSQL database schemas verified successfully.")
    except Exception as e:
        logger.error(f"Critical schema setup error: {e}")

@app.get("/api/health")
def health_check():
    return {"status": "healthy", "environment": settings.ENV, "timestamp": datetime.utcnow()}

@app.get("/api/tracker/scrape")
async def trigger_live_scrape(
    username: str = Query(..., description="The TikTok username to scrape (e.g. charlidamelio)"),
    db: Session = Depends(get_db)
):
    clean_user = username.strip().replace("@", "").lower()
    if not clean_user:
        raise HTTPException(status_code=400, detail="Invalid username supplied.")
        
    scraper = TikTokScraperClient()
    try:
        data = await scraper.scrape_profile(clean_user)
        
        metric_entry = EngagementMetric(
            username=data["username"],
            nickname=data["nickname"],
            followers=data["follower_count"],
            likes=data["heart_count"],
            videos=data["video_count"],
            following=data["following_count"],
            signature=data["signature"],
            avatar_url=data["avatar_url"],
            recorded_at=datetime.utcnow()
        )
        db.add(metric_entry)
        db.commit()
        db.refresh(metric_entry)
        
        return {
            "success": True,
            "data": {
                "id": metric_entry.id,
                "username": metric_entry.username,
                "nickname": metric_entry.nickname,
                "followers": metric_entry.followers,
                "likes": metric_entry.likes,
                "videos": metric_entry.videos,
                "following": metric_entry.following,
                "signature": metric_entry.signature,
                "avatar_url": metric_entry.avatar_url,
                "recorded_at": metric_entry.recorded_at.isoformat()
            },
            "scrap_method": data["scrap_method"]
        }
    except ValueError as ve:
        raise HTTPException(status_code=404, detail=str(ve))
    except Exception as e:
        logger.error(f"Failed parsing/scraping for {clean_user}: {e}")
        raise HTTPException(
            status_code=502,
            detail=f"Failed to scrape from TikTok due to rate limits or captcha verification: {str(e)}"
        )

@app.post("/api/tracker/queue-harvest")
def queue_background_harvest(
    username: str = Query(..., description="TikTok username to queue for monitoring"),
):
    clean_user = username.strip().replace("@", "").lower()
    if not clean_user:
        raise HTTPException(status_code=400, detail="Invalid username supplied.")
        
    task = scrape_tiktok_profile_task.delay(clean_user)
    return {
        "status": "enqueued",
        "task_id": task.id,
        "username": clean_user,
        "message": "Scaping job successfully queued in Redis. Task running asynchronously."
    }

@app.get("/api/tracker/history")
def get_historical_metrics(
    username: str = Query(..., description="The TikTok username to get index charts for"),
    limit: int = Query(30, ge=1, le=100, description="Retrieve up to limit list entries"),
    db: Session = Depends(get_db)
):
    clean_user = username.strip().replace("@", "").lower()
    records = db.query(EngagementMetric)\
                .filter(EngagementMetric.username == clean_user)\
                .order_by(EngagementMetric.recorded_at.desc())\
                .limit(limit)\
                .all()
                
    records.reverse()
    
    return [
        {
            "id": r.id,
            "username": r.username,
            "nickname": r.nickname,
            "followers": r.followers,
            "likes": r.likes,
            "videos": r.videos,
            "following": r.following,
            "recorded_at": r.recorded_at.isoformat()
        }
        for r in records
    ]

@app.get("/api/tracker/monitored-channels")
def list_monitored_channels(db: Session = Depends(get_db)):
    results = db.query(EngagementMetric.username, EngagementMetric.nickname)\
                .distinct(EngagementMetric.username)\
                .order_by(EngagementMetric.username)\
                .all()
    return [{"username": r[0], "nickname": r[1]} for r in results]
