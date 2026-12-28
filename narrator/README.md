# Narrator

Turns the text of a story into a narrated MP3, with models that run at home, and keeps a podcast feed of what it told. The Bedtime Stories
integration plays that feed like any other show, so "tell me a story", "keep going" and "not one we heard" work for it too.

```shell
narrate story.txt /stories                                                  # one story
narrate /inbox /stories --address http://nas.local/stories --show "Our Own Stories" # all .txt files in a folder, and the feed
```

Then add `http://nas.local/stories/feed.xml` in Home Assistant under Settings > Devices & services > Bedtime Stories. Any web server can serve
the folder; the speakers have to reach it. Do not put it on the open internet: see the license below.

A story of eight minutes takes about twelve. So it is something for the night, not for "now".

## What goes in

A plain text file with an empty line between the paragraphs and `* * *` between scenes, or a book as it comes from Project Gutenberg (the title page, pictures
and license are left out, and it says what). A plain text may begin with the lines `Title: ...` and `Author: ...`; else its file name is the title. One story in a file, not a whole collection. Look at the beginning and end of a new book's `.script.txt`: every printer put other things there. What was left out stands at its end. A transcriber's note without brackets in the middle of a story may be taken for the end.

## What it does

1. A language model groups the sentences into passages and writes how each should feel. It gets numbered sentences and answers with numbers, so it
   cannot change the words. It may ask for a beat of silence after a cliffhanger.
2. Breeze TTS 2 reads each passage in the voice of one narrator.
3. A speech-to-text model listens to every passage. When words are wrong, missing or cut off, the voice is muffled, or the pauses between
   paragraphs are missing, the passage is recorded again, up to five times.
4. The passages are put together with the same level. The narrator's own pauses stay; one that is too short is made longer with its own sound.

What is still doubtful after that is shown at the end, and is in the `.json` file next to the MP3. It cannot hear whether it was read *well*.
`.script.txt` has the directions, and what was left out of a book. Two stories with the same title get their authors into the title, but the integration still takes two with the same title and part number for one.

The integration skips titles that do not look like a story, such as "The Surprise Interview", and takes "The Cat (Night)" for "The Cat".

## What it needs

`ffmpeg`, and three services:

| Variable | |
| --- | --- |
| `NARRATOR_DIRECTOR_URL`, `NARRATOR_DIRECTOR_MODEL` | A language model, OpenAI-compatible, `http://.../v1` |
| `NARRATOR_BREEZE_URL` | `breeze-server` of [Breeze-TTS-2.cpp](https://github.com/HoppouAI/Breeze-TTS-2.cpp), about 7 GB of video memory with the F16 model |
| `NARRATOR_LISTENER_URL`, `NARRATOR_LISTENER_MODEL` | Speech-to-text with the times of words, OpenAI-compatible, such as Parakeet |
| `NARRATOR_VOICE` | A WAV file of 10 to 20 seconds in the narrator's voice, with the exact words in a `.txt` file of the same name |

Breeze can invent a voice from a description: `breeze-cli MODEL --instruction "A warm, lively woman ..." --text "..." --output voice.wav`. Take several and keep a clear, lively one; everything the
narrator says will sound like it. Use the voice of a real person only with their permission.

## License of the voice

The code here is not the voice. The weights of Breeze TTS 2 **and what they say on your own hardware** are for
[research and non-commercial use only](https://huggingface.co/BreezeBlue/Breeze-TTS-2/blob/main/LICENSE). Tell people that the voice is
AI-generated; every story says "Narrated with Breeze TTS 2" after its title. The text has to be yours, or free of copyright.

## Development

```shell
uv sync
uv run pytest
uv run ruff check . && uv run ruff format --check .
```
