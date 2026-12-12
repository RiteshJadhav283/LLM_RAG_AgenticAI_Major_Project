from pathlib import Path
from streamlit.testing.v1 import AppTest


def test_streamlit_review_workflow(tmp_path,monkeypatch):
    monkeypatch.setenv("SHIFTCARE_DB",str(tmp_path/"app.db"))
    app = AppTest.from_file(str(Path(__file__).resolve().parents[1]/"app.py"), default_timeout=45).run()
    def click(label):
        next(b for b in app.button if b.label==label).click().run()
        assert not app.exception
    app.radio[0].set_value("Demo template").run()
    click("Create handoff")
    assert app.text_area
    app.text_input[0].set_value("Student reviewer").run()
    for box in app.checkbox:
        if box.label != "I reviewed this saved handoff and its source records.":
            box.check()
    click("Save item acknowledgments")
    next(b for b in app.checkbox if b.label.startswith("I reviewed")).check().run()
    assert not next(b for b in app.button if b.label=="Finalize handoff").disabled
    click("Finalize handoff")
    assert any("Finalized by Student reviewer" in message.value for message in app.success)
