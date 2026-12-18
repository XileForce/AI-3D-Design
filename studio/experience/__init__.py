"""Track 8A physical print experience. Advisory records only."""

from studio.experience.service import (
    compare_attempts,
    default_experience_root,
    diagnose_attempt,
    ingest_photo,
    open_store,
    record_correction,
    record_feedback,
    relevant_experience,
)

__all__ = [
    "compare_attempts",
    "default_experience_root",
    "diagnose_attempt",
    "ingest_photo",
    "open_store",
    "record_correction",
    "record_feedback",
    "relevant_experience",
]
