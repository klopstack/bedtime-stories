"""Constants for Bedtime Stories."""

DOMAIN = "bedtime_stories"
SUBENTRY_SHOW = "show"

CONF_FEED = "feed"
CONF_SHOWS = "shows"
CONF_SHORTEST = "shortest_minutes"
CONF_LONGEST = "longest_minutes"
DEFAULT_SHORTEST = 4
DEFAULT_LONGEST = 26

# Offered when the integration is added. Any other podcast can be added after that.
SUGGESTED_SHOWS = {
    "Sleep Tight Stories": "https://feeds.megaphone.fm/STM6807571366",
    "Circle Round": "https://rss.wbur.org/circleround/podcast",
    "Storynory": "https://www.storynory.com/feeds/stories",
    "Little Stories for Tiny People": "https://www.littlestoriestinypeople.com/podcast.xml",
}
