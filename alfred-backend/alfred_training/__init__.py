"""Personal trainer: calorie bruciate (Compendium 2024) e commento sulle sessioni con il coach."""
from .compendium import COMPENDIUM_2024, Activity, choose_activity
from .energy import estimate
from .feedback import rule_feedback
from .ws import handle_workout_session

__all__ = ["COMPENDIUM_2024", "Activity", "choose_activity", "estimate", "rule_feedback", "handle_workout_session"]
