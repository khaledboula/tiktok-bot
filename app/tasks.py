import os
import logging
from celery import Celery
from datetime import datetime
from app.config import settings
from app.client import TikTokScraperClient
from app.database import SessionLocal, EngagementMetric

logger = logging.getLogger("celery_tasks")

celery_app = Celery("tasks", broker=settings.REDIS_URL, backend=settings.REDIS_URL)

celery_app.conf.beat_schedule = {
    "scrape-monitored-profiles-every-hour": {
        "task": "app.tasks.scrape_monitored_profiles",
        "schedule": 3600.0,
    }
}
celery_app.conf.timezone = "UTC"

@celery_app.task(name="app.tasks.scrape_tiktok_profile_task")
def scrape_tiktok_profile_task(username: str):
    logger.info(f"Task triggered: Scraping user @{username}...")
    
    import asyncio
    scraper = TikTokScraperClient()
    
    try:
        data = asyncio.run(scraper.scrape_profile(username))
        
        db = SessionLocal()
        try:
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
            logger.info(f"Successfully recorded ({data['follower_count']} followers) for @{username}.")
            return {"status": "success", "username": username, "followers": data["follower_count"]}
        except Exception as db_err:
            db.rollback()
            logger.error(f"Database error while saving metrics for @{username}: {db_err}")
            raise db_err
        finally:
            db.close()
            
    except Exception as scrape_err:
        logger.error(f"Failed Celery task scraper processing for @{username}: {scrape_err}")
        return {"status": "failed", "username": username, "error": str(scrape_err)}

@celery_app.task(name="app.tasks.scrape_monitored_profiles")
def scrape_monitored_profiles():
    logger.info("Triggering scheduled recurrent metric collection sweep...")
    db = SessionLocal()
    try:
        distinct_users = db.query(EngagementMetric.username).distinct().all()
        user_list = [u[0] for u in distinct_users]
        
        logger.info(f"Found {len(user_list)} active profile streams: {user_list}")
        for username in user_list:
            scrape_tiktok_profile_task.delay(username)
            
        return {"status": "scheduled", "total_profiles": len(user_list)}
    except Exception as e:
        logger.error(f"Failed recurrent schedule scan sweep: {e}")
        return {"status": "failed", "error": str(e)}
    finally:
        db.close()
