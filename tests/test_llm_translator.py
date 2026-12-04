from book_creator import llm_translator as lt


def test_clean_strips_preamble_quotes_and_breaks():
    out = "Here is the translation:\n\"He came,\nand he saw.\""
    assert lt.clean(out) == "He came, and he saw."
    assert lt.clean("<think>hm</think>The sea.") == "The sea."


def test_context_names_the_author_once():
    assert lt.context_for("Poem II: Panegyric on Anthemius", "Sidonius Apollinaris") \
        == "Sidonius Apollinaris, Poem II: Panegyric on Anthemius"
    assert lt.context_for("Arator, The Acts of the Apostles: Book I",
                          "Juvencus, Proba, Sedulius, Arator") \
        == "Arator, The Acts of the Apostles: Book I"


def test_cache_key_depends_on_context():
    a = lt.OllamaTranslator("m", context="Arator")
    b = a.for_context("Sedulius")
    assert a.model_name != b.model_name and b.model == "m"


def test_lacuna_dots_become_an_ellipsis_and_a_loop_is_not_fatal(monkeypatch):
    tr = lt.OllamaTranslator("m")
    seen = []
    monkeypatch.setattr(tr, "_chat", lambda p: seen.append(p) or "Your sad image, father …")
    tr(["tua tristis imago . . . . . . . ."])
    assert ". . . ." not in seen[0] and "imago …" in seen[0]

    def loop(_p):
        raise lt.Looped()
    monkeypatch.setattr(tr, "_chat", loop)
    assert tr(["Arma virumque cano."]) == ["[not translated]"]


def test_retries_a_reply_that_is_not_a_translation(monkeypatch):
    tr = lt.OllamaTranslator("m", context="x")
    replies = iter(["", "The sea is wide."])
    monkeypatch.setattr(tr, "_chat", lambda prompt: next(replies))
    assert tr(["Mare latum est."]) == ["The sea is wide."]
