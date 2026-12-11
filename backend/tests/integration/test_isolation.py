"""User isolation (IDOR) — the highest-impact bug class for this app.

Bob knows the IDs of Alice's idea, task and collection and tries every route
with them. Every attempt must be refused, AND Alice's data must be byte-for-byte
unchanged afterwards (a refused request that still wrote something is a bug too).

Adding a new idea/task/collection/agent route? Add one row to ATTACKS.
"""

import uuid

import pytest

from tests.integration.conftest import create_collection, create_idea, create_task

REFUSED = {403, 404}


@pytest.fixture
async def alices_data(alice):
    collection = await create_collection(alice, "Alice private")
    idea = await create_idea(alice, title="Alice secret plan", collectionId=collection["id"])
    task = await create_task(alice, idea["id"], "Alice task")
    return {"idea": idea["id"], "task": task["id"], "collection": collection["id"]}


async def _snapshot(mongo, user_id: str) -> dict:
    ideas = await mongo.ideas.find({"userId": user_id}).sort("_id").to_list(None)
    collections = await mongo.collections.find({"userId": user_id}).sort("_id").to_list(None)
    return {"ideas": ideas, "collections": collections}


ATTACKS = [
    ("GET", "/api/ideas/get/{idea}", None),
    ("PUT", "/api/ideas/update/{idea}", {"title": "pwned"}),
    ("DELETE", "/api/ideas/delete/{idea}", None),
    ("DELETE", "/api/ideas/{idea}/image", None),
    ("POST", "/api/ideas/{idea}/tasks", {"title": "pwned"}),
    ("GET", "/api/ideas/{idea}/tasks", None),
    ("PATCH", "/api/ideas/{idea}/tasks/{task}", {"title": "pwned"}),
    ("DELETE", "/api/ideas/{idea}/tasks/{task}", None),
    ("GET", "/api/collections/get/{collection}", None),
    ("PUT", "/api/collections/{collection}", {"name": "pwned"}),
    ("DELETE", "/api/collections/{collection}", None),
]


@pytest.mark.parametrize(("method", "path", "body"), ATTACKS, ids=[f"{m} {p}" for m, p, _ in ATTACKS])
async def test_bob_cannot_touch_alices_data(alice, bob, alices_data, mongo, method, path, body):
    before = await _snapshot(mongo, alice.id)
    url = path.format(**alices_data)
    r = await bob.client.request(method, url, headers=bob.headers, json=body)
    assert r.status_code in REFUSED, f"{method} {url} -> {r.status_code}: {r.text}"
    assert "Alice secret plan" not in r.text and "Alice task" not in r.text
    assert await _snapshot(mongo, alice.id) == before


async def test_listing_and_search_only_show_own_ideas(alice, bob, alices_data):
    for url, params in [("/api/ideas/list", None), ("/api/ideas", None), ("/api/ideas/search", {"q": "secret"})]:
        r = await bob.get(url, params=params)
        assert r.status_code == 200, r.text
        assert r.json()["total"] == 0
    collections = await bob.get("/api/collections")
    assert collections.json() == []


async def test_bob_cannot_file_his_idea_under_alices_collection(bob, alices_data, mongo):
    r = await bob.post(
        "/api/ideas/create", json={"title": "x", "summary": "y", "collectionId": alices_data["collection"]}
    )
    assert r.status_code == 400
    own = await create_idea(bob)
    r = await bob.put(f"/api/ideas/update/{own['id']}", json={"collectionId": alices_data["collection"]})
    assert r.status_code == 400
    assert await mongo.ideas.count_documents({"collectionId": alices_data["collection"], "userId": bob.id}) == 0


async def test_agent_cannot_apply_proposals_to_alices_idea(alice, bob, alices_data, mongo):
    before = await _snapshot(mongo, alice.id)
    update = {
        "proposal_type": "idea_update",
        "proposal_id": str(uuid.uuid4()),
        "idea_id": alices_data["idea"],
        "current_title": "Alice secret plan",
        "new_title": "pwned",
        "reasoning": "x",
    }
    add_task = {
        "proposal_type": "task_creation",
        "proposal_id": str(uuid.uuid4()),
        "idea_id": alices_data["idea"],
        "idea_title": "Alice secret plan",
        "task_title": "pwned",
        "reasoning": "x",
    }
    for proposal in (update, add_task):
        r = await bob.post(
            "/api/agent/decide",
            json={"proposal_id": proposal["proposal_id"], "decision": "accept", "proposal": proposal},
        )
        assert r.status_code == 200, r.text
        assert r.json()["success"] is False
    assert await _snapshot(mongo, alice.id) == before


async def test_every_request_without_a_token_is_refused(new_client, alices_data):
    client = new_client()
    for method, path, body in ATTACKS:
        r = await client.request(method, path.format(**alices_data), json=body)
        assert r.status_code in (401, 403), f"{method} {path} -> {r.status_code}"
