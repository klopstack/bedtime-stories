"""Constants for Bedtime Stories."""

DOMAIN = "bedtime_stories"
SUBENTRY_SHOW = "show"
SUBENTRY_LISTENER = "listener"

CONF_FEED = "feed"
CONF_SHOWS = "shows"
CONF_SHORTEST = "shortest_minutes"
CONF_LONGEST = "longest_minutes"
CONF_RATING = "from_age"  # of a show; without it, it is for everybody
CONF_OTHERS_AGE = "others_age"  # for voices that were not recognized, and people who are no listener
CONF_PERSON = "person"
CONF_AGE = "age"
CONF_ALSO = "also_shows"  # ids of the shows' subentries, so that they can have another name
CONF_NEVER = "never_shows"
DEFAULT_SHORTEST = 4
DEFAULT_LONGEST = 26

# Offered when the integration is added. Any other podcast can be added after that.
SUGGESTED_SHOWS = {
    "Sleep Tight Stories": "https://feeds.megaphone.fm/STM6807571366",
    "Circle Round": "https://rss.wbur.org/circleround/podcast",
    "Storynory": "https://www.storynory.com/feeds/stories",
    "Little Stories for Tiny People": "https://www.littlestoriestinypeople.com/podcast.xml",
}
