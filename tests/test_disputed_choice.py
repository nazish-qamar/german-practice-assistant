"""After the report, the learner chooses which disputed entries to save."""
import pytest

from german_tutor import cli, db

DISPUTED = [
    {"wrong": "habe ich", "correct": "ich", "category": "wortstellung", "explanation": "verb last after obwohl",
     "model": "model-a", "sentence": "Obwohl habe ich keine Zeit, komme ich."},
    {"wrong": "war", "correct": "bin", "category": "perfekt_partizip", "explanation": "fahren takes sein",
     "model": "model-b", "sentence": "Ich war nach Amsterdam gefahren."},
    {"wrong": "viel", "correct": "sehr", "category": "wortwahl", "explanation": "mögen + sehr",
     "model": "model-a", "sentence": "Ich mag die Brücke viel."},
]


@pytest.fixture
def session(fake_glm):
    """run(answers, disputed) -> (logged (category, wrong, sentence), printed text)."""
    def run(answers, disputed=DISPUTED, capsys=None):
        conn = db.connect(":memory:")
        session_id = db.start_session(conn)
        notes = {"disputed": [dict(d) for d in disputed], "style_notes": [], "single_model": 0}
        answers = iter(answers + ["n"])           # the last answer: no exercises
        cli.after_session(conn, session_id, notes, ask=lambda prompt: next(answers))
        return [(m["category"], m["wrong"], m["sentence"]) for m in db.session_mistakes(conn, session_id)]
    return run


def test_numbers_save_those_entries_with_their_own_category(session, capsys):
    assert session(["1,3"]) == [("wortstellung", "habe ich", "Obwohl habe ich keine Zeit, komme ich."),
                                ("wortwahl", "viel", "Ich mag die Brücke viel.")]
    out = capsys.readouterr().out
    assert "1. You said: Obwohl habe ich keine Zeit, komme ich." in out   # numbered in the report
    assert "2 Einträge gespeichert." in out


def test_alle_saves_everything(session):
    assert [c for c, _, _ in session(["alle"])] == ["wortstellung", "perfekt_partizip", "wortwahl"]


def test_enter_saves_nothing(session):
    assert session([""]) == []


def test_invalid_input_asks_again(session, capsys):
    assert session(["x", "7", "0", "1,x", "2"]) == [("perfekt_partizip", "war", "Ich war nach Amsterdam gefahren.")]
    assert capsys.readouterr().out.count("Ungültig, bitte nochmal.") == 4
    assert session(["x", ""]) == []          # Enter always exits


def test_no_question_without_disputed_entries(session):
    assert session([], disputed=[]) == []    # only the exercise question is asked


def test_parse_choice():
    assert cli.parse_choice("1, 3", 3) == [1, 3]
    assert cli.parse_choice("3 1 1", 3) == [1, 3]
    assert cli.parse_choice("ALLE", 2) == [1, 2]
    assert cli.parse_choice("", 2) == []
    assert cli.parse_choice("4", 3) is None
