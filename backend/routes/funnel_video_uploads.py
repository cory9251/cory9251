"""Chunked photo/video uploads for the Junk Removal and Fresh Start funnels (shared with Same-Day/Whole House)."""
from fastapi import APIRouter

from routes.same_day import register_chunked_uploads

junk_video_router = APIRouter(prefix="/junk-removal", tags=["junk-removal-funnel"])
fresh_start_video_router = APIRouter(prefix="/fresh-start", tags=["fresh-start-funnel"])

register_chunked_uploads(junk_video_router, "junk_removal_requests", "junk_removal_events", "junk-removal", "junk_removal_id")
register_chunked_uploads(fresh_start_video_router, "fresh_start_requests", "fresh_start_events", "fresh-start", "fresh_start_id")
