from openjarvis.sarah.brain import SecondBrain, extract_tags, extract_wiki_links


def _brain(tmp_path):
    return SecondBrain(str(tmp_path / "brain.db"))


def test_extractors():
    assert extract_tags("Idee #Garten und #KI-Projekt") == ["garten", "ki-projekt"]
    assert extract_wiki_links("siehe [[Mama]] und [[Projekt X]]") == [
        "Mama",
        "Projekt X",
    ]


def test_capture_search_and_merge(tmp_path):
    b = _brain(tmp_path)
    n = b.capture("Hausbau", "Angebot vom Baumeister prüfen #haus")
    again = b.capture("hausbau", "Termin Bank am Freitag")
    assert again.id == n.id
    assert "Bank" in b.get(n.id).body
    hits = b.search("Baumeister")
    assert hits and hits[0]["id"] == n.id


def test_wiki_links_create_graph(tmp_path):
    b = _brain(tmp_path)
    n = b.capture("Geburtstag", "Geschenk für [[Lisa]] besorgen #familie")
    b.capture("Urlaub", "Mit [[Lisa]] nach Kroatien #familie")
    lisa = b.search("Lisa")[0]
    neighbors = {x["title"] for x in b.neighbors(lisa["id"])}
    assert {"Geburtstag", "Urlaub"} <= neighbors
    g = b.graph()
    assert len(g["nodes"]) == 3 and g["edges"]
    assert any(e["relation"] == "shares-tag" for e in g["edges"])
    assert "Geburtstag" in b.context_for("Lisa") or "Urlaub" in b.context_for("Lisa")
    assert b.delete(n.id)
    assert b.stats()["nodes"] == 2


def test_stub_adopts_kind(tmp_path):
    b = _brain(tmp_path)
    b.capture("Hausbau", "Angebot von [[Huber]]")
    huber = b.capture("Huber", "Baumeister", kind="person")
    assert b.get(huber.id).kind == "person"
