import pytest

from narrator.text import read

BOOK = """The Project Gutenberg eBook of A Cat
Title: The Tale of a Cat
Author: Ann Writer

*** START OF THE PROJECT GUTENBERG EBOOK A CAT ***

Produced by Some People and the Proofreading Team (https://www.example.org).

[Illustration]

    THE TALE OF
    A CAT

THE TALE OF

_Author of "The Tale of a Dog," etc_

FREDERICK PRINTER & CO.

First published 1902

Printed and bound in Great Britain by William Printer Limited, Town

Once there were two cats, and their names were--

[Illustration: two cats]

Tom, and _Mrs._ Tabby.

“Who's there?” said Mrs. Tabby. "It's me!" said Tom.

       *       *       *       *       *

They went to sleep....

THE END

End of Project Gutenberg's A Cat, by Ann Writer

*** END OF THE PROJECT GUTENBERG EBOOK A CAT ***
Licence text.
"""


def test_a_book_from_gutenberg():
    story = read(BOOK)
    assert (story.title, story.author) == ("The Tale of a Cat", "Ann Writer")
    assert [(s.text, s.paragraph, s.scene) for s in story.sentences] == [
        ("The Tale of a Cat, by Ann Writer.", True, False),
        ("Narrated with Breeze TTS 2.", True, False),
        ("Once there were two cats, and their names were — Tom, and Mrs. Tabby.", True, True),
        ('"Who\'s there?" said Mrs. Tabby.', True, False),
        ('"It\'s me!" said Tom.', False, False),
        ("They went to sleep...", True, True),
        ("The end.", True, False),
    ]


def book(text):
    line = "PROJECT GUTENBERG EBOOK T ***"
    return read(f"Title: T\n*** START OF THE {line}\n{text}\n*** END OF THE {line}")


@pytest.mark.parametrize(
    "text",
    [
        "Once a cat lived in the house.\n\n1000 mice came to the house that very night.\n\nThey ate all.",
        "Once a cat lived in the house.\n\nPrinted on the door were the words: go away.\n\nIt went.",
        'It was raining.\n\n"Help!" cried Tom.\n\nOnce there was a cat who liked rain.',
        "    It was raining all day long.\n\n    The cat slept.",
        "Rain. Cat. Sun.",
    ],
)
def test_no_word_of_a_book_is_lost(text):
    story = book("THE TALE\n\nCopyright, 1904\n\n" + text)
    assert " ".join(s.text for s in story.sentences[2:]) == " ".join(text.split())
    assert story.left_out == ["THE TALE", "Copyright, 1904"]


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("E-text prepared by A\n\nNote: there is also an HTML version (http://x).\n\nTranscriber's note:", ""),
        ("[Transcriber's Note: spelling kept.]", ""),
        ("[Transcriber's Note: The word [illegible] on the first page was left out.]", ""),
        ("", "[Transcriber's Note: page 7 is missing.]\n\nThe cat found a mouse."),
        ("", "Transcriber's Note: page 7 is missing.\n\nThe cat found a mouse. It ran and ran, and the cat ran too."),
    ],
)
def test_a_note_does_not_end_the_story(before, after):
    story = book(f"{before}\n\nOnce there was a cat in a big house.\n\nIt slept.\n\n{after}")
    said = [s.text for s in story.sentences[2:]]
    assert said[:2] == ["Once there was a cat in a big house.", "It slept."]
    assert ("The cat found a mouse." in said) is bool(after)


def test_a_picture_in_the_first_sentence():
    text = "THE TALE\n\nOnce there was a mouse, and her name was\n\n[Illustration]\n\nMrs. Tittlemouse.\n\nShe ran."
    assert book(text).sentences[2].text == "Once there was a mouse, and her name was Mrs. Tittlemouse."


def test_a_book_that_is_not_understood_is_refused():
    with pytest.raises(ValueError, match=r"Only .* words"):
        book("COPYRIGHT PAGE\n\n" * 200 + "Once there was a cat in a big house.")


def test_the_printer_before_and_after():
    story = book(
        "LONDON\nFREDERICK PRINTER AND CO.\n1904\n[All rights reserved]\n\nOnce a cat came to the house.\n\n"
        "THE END\n\nPRINTED BY E. PRINTER,\nTHE PRESS, LONDON, S.E.\n\nFREDERICK PRINTER & Co."
    )
    assert [s.text for s in story.sentences[2:]] == ["Once a cat came to the house.", "The end."]
    assert len(story.left_out) == 3


def test_headings_stand_alone():
    said = [
        s.text for s in book("Once a cat came to the house.\n\nCHAPTER II\n\nTHE DOG\n\nThen a dog came.").sentences
    ]
    assert said[3:] == ["CHAPTER II", "THE DOG", "Then a dog came."]


def test_spaces_after_the_marker():
    text = "x\n*** START OF THE PROJECT GUTENBERG EBOOK T ***  \nOnce a cat came home.\n *** END OF THE PROJECT ***"
    assert [s.text for s in read(text).sentences[1:]] == ["Once a cat came home."]


@pytest.mark.parametrize("line", ["---", "* * *", "#", "~ ~ ~"])
def test_scene_breaks(line):
    story = read(f"It rained.\n\n{line}\n\nThe sun came.")
    assert [(s.text, s.scene) for s in story.sentences[1:]] == [("It rained.", True), ("The sun came.", True)]


def test_pictures_and_notes_in_a_book():
    text = "Once a cat went to the sea.\n\n[Illustration: a cat\n\nand a dog]\nThen it swam all the way home again."
    story = book(text + "\n\nTranscriber's Note: old spelling.\n\nMore.")
    assert [s.text for s in story.sentences[2:]] == [
        "Once a cat went to the sea.",
        "Then it swam all the way home again.",
    ]
    assert story.left_out == ["Transcriber's Note: old spelling.", "More."]


def test_a_plain_text_is_kept_whole():
    story = read("Rain\n\nIt rained:\n\nall day\n")
    assert [s.text for s in story.sentences] == ["Narrated with Breeze TTS 2.", "Rain", "It rained:", "all day"]


def test_a_title_in_the_text_or_given():
    text = "Title: Rain\nAuthor: Bo\n\nIt rained."
    assert read(text).sentences[0].text == "Rain, by Bo."
    assert read(text, title="Snow").sentences[0].text == "Snow, by Bo."
    assert read("It rained.", title="Rain").sentences[0].text == "Rain."


@pytest.mark.parametrize("head", ["Title: Rain\nAuthor: Bo\n", "Title: Rain\n\nAuthor: Bo\n\n"])
def test_the_empty_line_after_the_title_is_not_needed(head):
    assert [s.text for s in read(head + "It rained.").sentences][::2] == ["Rain, by Bo.", "It rained."]


def test_characters_that_are_no_text():
    assert read("It\x02 rained.\x0cThen\ufffe sun.", title="Ra\x01in").sentences[2].text == "It rained."


def test_no_story():
    with pytest.raises(ValueError, match="no story"):
        read("Title: Rain\n\n   \n")
