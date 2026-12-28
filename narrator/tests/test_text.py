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

Author of "The Tale of a Dog," etc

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


def test_a_plain_text_is_kept_whole():
    story = read("Rain\n\nIt rained:\n\nall day\n")
    assert [s.text for s in story.sentences] == ["Narrated with Breeze TTS 2.", "Rain", "It rained:", "all day"]


def test_a_title_in_the_text_or_given():
    text = "Title: Rain\nAuthor: Bo\n\nIt rained."
    assert read(text).sentences[0].text == "Rain, by Bo."
    assert read(text, title="Snow").sentences[0].text == "Snow, by Bo."
    assert read("It rained.", title="Rain").sentences[0].text == "Rain."


def test_no_story():
    with pytest.raises(ValueError, match="no story"):
        read("Title: Rain\n\n   \n")
