"""Constants for the Södra Hallands Kraft integration."""

from datetime import timedelta

DOMAIN = "sodra_hallands_kraft"
BASE_URL = "https://portalshk.sodrahallandskraft.se"
TIME_ZONE = "Europe/Stockholm"

# The portal publishes yesterday's hours during the next day.
UPDATE_INTERVAL = timedelta(hours=4)
# Hours fetched again on every update, so late corrections are picked up.
REFETCH_DAYS = 7
# How much history the first import may cover.
MAX_HISTORY_DAYS = 730
