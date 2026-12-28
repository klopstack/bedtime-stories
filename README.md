# Bedtime Stories for Home Assistant

Say "tell me a story" to a voice assistant, and it plays a real one, told by a narrator: an episode of a children's story podcast.
Never one that a language model makes up.

- **"Tell me a story."** One that was not told yet, not too long, and no Christmas in June.
- **"Tell me a story about dragons."** It names up to three and asks which one. Answer with the number or a word of the title, or say "you pick",
  "something else" for others, or "no". When there is only one, or you name a title, it starts at once. Stories of the usual length come first; if there
  are none it takes a longer one and says how long it takes.
- **"Stop."** Next time it asks: "Do you want a new story, or do you want to keep going with The Runaway Dog?"
- **"The next part."** Serials play in order, from one evening to the next.
- After the story it is quiet, also when the player's autoplay would go on with something else.

It understands English only.

## What it needs

- Home Assistant 2026.12 or newer, with a voice satellite that works. One that cannot start a conversation, such as a Wyoming satellite, does not
  ask about unfinished stories: say "keep going with the story".
- A media player for each satellite. With [Music Assistant](https://www.home-assistant.io/integrations/music_assistant/) everything
  works. A player that cannot go to a place in the middle starts a stopped story from the beginning.
- Optional: the [Assist Speaker ID](https://github.com/witold-gren/home-assistant-assist-speaker-id) integration (a version with the action
  `speaker_id.get_speaker`). Then everybody in the family has their own place. Without it, or when a voice is not recognized, the
  place belongs to the speaker.

## Install

In Home Assistant open the Marketplace, add `https://github.com/klopstack/bedtime-stories` as a custom repository of the type integration,
and install it. Or copy `custom_components/bedtime_stories` to the same folder in your configuration, and restart.

Then add "Bedtime Stories" under Settings > Devices & services. Choose the shows and how long a story may be. More shows can be added there with
the address of their RSS feed.

## Shows for an age

Without these settings everybody hears every show. To change that:

1. Give a show an age under "From age". Leave it empty for a show that everybody may hear.
2. Add a listener for each person, with their age. They hear the shows for that age or younger. Single shows can be switched on or off for
   them with "Also these shows" and "Never these shows".

A listener is recognized by their voice, which needs Speaker ID (see above). A voice that is not recognized, and a person who is not a
listener, hears only shows without an age. "Age for everybody else" in the settings changes that.

- The voice that asks decides, not who else is in the room.
- "Resume" goes on with what was stopped on that speaker, whoever says it: the player does that itself.
- Voices can be mistaken for each other. Do not add a show that would do harm then.
- An unfinished story of a show that somebody may not hear is not offered to them. It is there again when they may, unless they
  heard another one since.
- A show that is removed and added again is a new one: choose it again in the lists of the listeners.
- A person whose entity gets another ID has to be chosen again.
- The rating is yours: podcast feeds do not tell an age.

## Which speaker plays

The media player with the same name as the satellite's device, Music Assistant's first. The name from before it was renamed counts, too: after moving a satellite to
another room, give it the label below if a player still has its old name. To use another one, give the satellite's device a
label "Plays on: NAME", with the name of the media player.

## Silence after the story

Music Assistant's Autoplay is switched off on the speaker when a story starts. It is on again when the story is over, a minute after something
else was started, or 13 hours after a story was stopped. Until then "resume" can go on with it. If Autoplay was off already, it stays off.

On other players the integration has to guess. It stops the player just before the end, and stops what starts by itself then. For that the
player has to tell how long the episode is, and the episode has to be that long. Music that a person starts in the last five seconds of a story or
fifteen seconds after it is stopped too, and so it can be when Home Assistant was restarted while the story ended.

## Automations

`bedtime_stories.tell_story` does the same as asking, for example at the press of a button:

```yaml
action: bedtime_stories.tell_story
data:
  satellite: assist_satellite.bedroom
  topic: dragons # optional
  how: continue # optional: new, next or continue
  person: person.anna # optional
```

Without `person` it plays only what everybody may hear.

`bedtime_stories.refresh` looks for new episodes now instead of once a day, and returns how many stories each show has.

An AI assistant that may control Home Assistant gets a tool for it, for requests in other words.

## How it chooses

- Trailers, news, repeats and episodes marked explicit are left out. Every show has the same chance.
- A topic also finds what belongs to it: "farm animals" finds a story about a cow. The words are in
  [topics.yaml](custom_components/bedtime_stories/topics.yaml), more are welcome.
- Nothing is repeated until everything was told.
- A story counts as heard in its last minute. One that was stopped goes on half a minute earlier. Stopped in the first minute, it is not offered
  again, unless it has several parts.
- It offers to go on for 30 days, and no more after three times "a new one". "The next part" still works then.

## Development

```shell
uv sync
uv run pytest -n auto
uv run ruff check . && uv run ruff format --check .
```
