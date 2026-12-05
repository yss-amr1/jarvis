from jarvis.speech_text import SentenceSplitter, sanitize_for_speech


def test_code_block_removed():
    assert sanitize_for_speech("Here's code:\n```py\nx=1\n```\nDone.") == "Here's code: Done."


def test_markdown_stripped():
    text = "# Title\n**Bold** and *italic* with `code` and [a link](http://x.y).\n- item one\n- item two"
    assert sanitize_for_speech(text) == "Title Bold and italic with code and a link. item one item two"


def test_underscores_in_words_kept():
    assert sanitize_for_speech("open my_file.txt please") == "open my_file.txt please"


def test_splitter_streams_sentences():
    s = SentenceSplitter()
    assert s.feed("Hello there. Th") == ["Hello there."]
    assert s.feed("is is e.g. fine. ") == ["This is e.g. fine."]
    assert s.feed("Ok") == []
    assert s.flush() == ["Ok"]


def test_splitter_does_not_split_numbers_or_abbreviations():
    s = SentenceSplitter()
    out = s.feed("Version 3.5 is out. Mr. Smith agrees with the U.S. plan. Next")
    assert out == ["Version 3.5 is out.", "Mr. Smith agrees with the U.S. plan."]


def test_splitter_merges_tiny_sentences():
    s = SentenceSplitter()
    assert s.feed("Yes. That works fine. ") == ["Yes. That works fine."]


def test_splitter_breaks_on_blank_line_and_question():
    s = SentenceSplitter()
    assert s.feed("Is it ready? Almost there\n\nNext part") == ["Is it ready?", "Almost there"]
    assert s.flush() == ["Next part"]


def test_code_fence_filter_drops_streamed_code():
    from jarvis.speech_text import CodeFenceFilter
    f = CodeFenceFilter()
    out = "".join(f.feed(d) for d in ["Here it is. `", "``python\nprint(1)\n`", "``\nAll done. Use `x` now."])
    assert out == "Here it is. \nAll done. Use `x` now."


def test_splitter_flush_empty():
    assert SentenceSplitter().flush() == []
