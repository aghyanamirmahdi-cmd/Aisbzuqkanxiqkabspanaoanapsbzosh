import io
from tests.test_anki_logic import make_apkg

B = "/api/m/anki"


def _deck(c, name="D"):
    return c.post(f"{B}/decks", json={"name": name}).json()["id"]


def test_requires_login(new_client):
    assert new_client().get(f"{B}/decks").status_code == 401


def test_import_txt_review_flow(user_a):
    r = user_a.post(f"{B}/import", files={"file": ("w.txt", "a\tb\nc\td\n".encode())}, data={"deck": "Words"})
    assert r.status_code == 200 and r.json()["total"] == 2
    d = user_a.get(f"{B}/decks?tz=-210").json()[0]
    assert (d["name"], d["total"], d["new_today"]) == ("Words", 2, 2)
    q = user_a.get(f"{B}/decks/{d['id']}/queue?tz=-210").json()
    assert len(q["new"]) == 2 and len(q["new"][0]["next"]) == 4
    c = user_a.post(f"{B}/cards/{q['new'][0]['id']}/review", json={"rating": 4}).json()
    assert c["state"] == 2 and c["ivl"] == 4
    assert user_a.get(f"{B}/decks?tz=-210").json()[0]["new_today"] == 1
    assert user_a.get(f"{B}/stats?tz=-210").json()["today"] == 1


def test_import_apkg_and_errors(user_a):
    r = user_a.post(f"{B}/import", files={"file": ("x.apkg", make_apkg())})
    assert r.status_code == 200 and r.json()["total"] == 5
    assert user_a.post(f"{B}/import", files={"file": ("x.apkg", b"PKjunk")}).status_code == 422
    assert user_a.post(f"{B}/import", files={"file": ("x.txt", b"onlyone")}).status_code == 422


def test_cloze_card_creation_and_export(user_a):
    did = _deck(user_a)
    r = user_a.post(f"{B}/cards", json={"deck_id": did, "front": "{{c1::A}} b {{c2::C}}", "back": ""})
    assert r.status_code == 201 and r.json()["created"] == 2
    assert user_a.post(f"{B}/cards", json={"deck_id": did, "front": "q", "back": ""}).status_code == 422
    assert user_a.get(f"{B}/decks/{did}/export?fmt=json").json()["cards"][0]["front"] == "{{c1::A}} b {{c2::C}}"
    assert len(user_a.get(f"{B}/decks/{did}/export?fmt=json").json()["cards"]) == 1


def test_isolation_between_users(user_a, user_b):
    did = _deck(user_a)
    cid = user_a.post(f"{B}/cards", json={"deck_id": did, "front": "q", "back": "a"}).json()["cards"][0]["id"]
    assert user_b.get(f"{B}/decks").json() == [] and user_b.get(f"{B}/cards").json()["total"] == 0
    assert user_b.post(f"{B}/cards/{cid}/review", json={"rating": 3}).status_code == 404
    assert user_b.delete(f"{B}/cards/{cid}").status_code == 404
    assert user_b.get(f"{B}/decks/{did}/queue").status_code == 404
    assert user_b.delete(f"{B}/decks/{did}").status_code == 404
    assert user_b.post(f"{B}/cards", json={"deck_id": did, "front": "x", "back": "y"}).status_code == 404


def test_delete_deck_removes_cards(user_a):
    did = _deck(user_a)
    cid = user_a.post(f"{B}/cards", json={"deck_id": did, "front": "q", "back": "a"}).json()["cards"][0]["id"]
    user_a.post(f"{B}/cards/{cid}/review", json={"rating": 3})
    assert user_a.delete(f"{B}/decks/{did}").status_code == 204
    assert user_a.get(f"{B}/cards").json()["total"] == 0


def test_duplicate_deck_name_and_bad_rating(user_a):
    did = _deck(user_a)
    assert user_a.post(f"{B}/decks", json={"name": "D"}).status_code == 409
    cid = user_a.post(f"{B}/cards", json={"deck_id": did, "front": "q", "back": "a"}).json()["cards"][0]["id"]
    assert user_a.post(f"{B}/cards/{cid}/review", json={"rating": 5}).status_code == 422
