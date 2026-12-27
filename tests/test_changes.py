"""A change in the settings counts at once."""


async def test_longer_stories(hass, house):
    assert "whale" not in await house.say("tell me a story")
    hass.config_entries.async_update_entry(house.entry, options={"shortest_minutes": 20, "longest_minutes": 26})
    await hass.async_block_till_done(wait_background_tasks=True)
    assert await house.say("tell me a new story") == "Sorry, I can't get to the stories right now."
    assert await house.say("tell me a story about the fox") == "Playing The Fox, from B. It takes 15 minutes."
