"""Ideas, tasks and collections: CRUD behaviour against real MongoDB."""

from bson import ObjectId

from tests.integration.conftest import create_collection, create_idea, create_task


# ── Ideas ───────────────────────────────────────────────────────────────────
async def test_created_idea_is_owned_and_embedded_server_side(alice, mongo):
    idea = await create_idea(alice, title="Fitness coach", tags=["health"])
    doc = await mongo.ideas.find_one({"_id": ObjectId(idea["id"])})
    assert doc["userId"] == alice.id  # set from the token, never from the client
    assert len(doc["embedding"]) == 384  # background embedding ran (fake provider)
    assert "embedding" not in idea  # vectors are never sent to the browser


async def test_client_cannot_choose_the_owner(alice, bob, mongo):
    r = await alice.post("/api/ideas/create", json={"title": "t", "summary": "s", "userId": bob.id})
    assert r.status_code == 201
    doc = await mongo.ideas.find_one({"title": "t"})
    assert doc["userId"] == alice.id


async def test_get_update_delete_round_trip(alice, mongo):
    idea = await create_idea(alice)
    before = (await mongo.ideas.find_one({"_id": ObjectId(idea["id"])}))["embedding"]

    r = await alice.put(f"/api/ideas/update/{idea['id']}", json={"title": "Budget coach", "status": "exploring"})
    assert r.status_code == 200, r.text
    got = await alice.get(f"/api/ideas/get/{idea['id']}")
    assert (got.json()["title"], got.json()["status"]) == ("Budget coach", "exploring")
    after = (await mongo.ideas.find_one({"_id": ObjectId(idea["id"])}))["embedding"]
    assert after != before  # title change triggered a re-embed

    assert (await alice.delete(f"/api/ideas/delete/{idea['id']}")).status_code == 204
    assert (await alice.get(f"/api/ideas/get/{idea['id']}")).status_code == 404


async def test_malformed_ids_are_404_not_500(alice):
    for url in ["/api/ideas/get/not-an-id", "/api/ideas/update/xyz", "/api/ideas/delete/123"]:
        method = "GET" if "get" in url else ("PUT" if "update" in url else "DELETE")
        r = await alice.client.request(
            method, url, headers=alice.headers, json={"title": "x"} if method == "PUT" else None
        )
        assert r.status_code == 404, f"{method} {url} -> {r.status_code}"


async def test_list_is_paginated(alice):
    for n in range(3):
        await create_idea(alice, title=f"Idea {n}")
    page1 = (await alice.get("/api/ideas/list", params={"page": 1, "limit": 2})).json()
    page2 = (await alice.get("/api/ideas/list", params={"page": 2, "limit": 2})).json()
    assert (page1["total"], len(page1["items"]), len(page2["items"])) == (3, 2, 1)


async def test_search_is_case_insensitive_and_safe_with_regex_characters(alice):
    await create_idea(alice, title="Meal Prep Planner")
    assert (await alice.get("/api/ideas/search", params={"q": "meal prep"})).json()["total"] == 1
    for nasty in ["(", "a+*", ".*", "[z-a]"]:
        r = await alice.get("/api/ideas/search", params={"q": nasty})
        assert r.status_code == 200, f"{nasty!r} -> {r.status_code}"


# ── Tasks ───────────────────────────────────────────────────────────────────
async def test_task_lifecycle(alice):
    idea = await create_idea(alice)
    task = await create_task(alice, idea["id"], "Write spec")
    r = await alice.patch(f"/api/ideas/{idea['id']}/tasks/{task['id']}", json={"status": "done"})
    assert r.status_code == 200 and r.json()["status"] == "done"
    tasks = (await alice.get(f"/api/ideas/{idea['id']}/tasks")).json()
    assert [t["title"] for t in tasks] == ["Write spec"]
    assert (await alice.delete(f"/api/ideas/{idea['id']}/tasks/{task['id']}")).status_code == 204
    assert (await alice.get(f"/api/ideas/{idea['id']}/tasks")).json() == []


async def test_invalid_task_payload_is_rejected(alice):
    idea = await create_idea(alice)
    for body in [{"title": ""}, {"title": "x", "status": "finished"}, {"title": "x" * 201}]:
        assert (await alice.post(f"/api/ideas/{idea['id']}/tasks", json=body)).status_code == 422


# ── Collections ─────────────────────────────────────────────────────────────
async def test_duplicate_collection_name_is_rejected(alice):
    await create_collection(alice, "Work")
    assert (await alice.post("/api/collections", json={"name": "Work"})).status_code == 409


async def test_deleting_a_collection_uncategorises_its_ideas(alice, mongo):
    collection = await create_collection(alice, "Temp")
    idea = await create_idea(alice, collectionId=collection["id"])
    assert (await alice.delete(f"/api/collections/{collection['id']}")).status_code == 204
    doc = await mongo.ideas.find_one({"_id": ObjectId(idea["id"])})
    assert doc is not None and doc["collectionId"] is None  # idea kept, just uncategorised


async def test_rename_collection(alice):
    collection = await create_collection(alice, "Old")
    r = await alice.put(f"/api/collections/{collection['id']}", json={"name": "New"})
    assert r.status_code == 200 and r.json()["name"] == "New"
