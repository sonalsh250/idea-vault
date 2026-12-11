"""Proves the integration setup itself: real app, real databases, real auth flow."""

from tests.integration.conftest import create_collection, create_idea, create_task


async def test_user_can_register_verify_login_and_create_data(alice, mongo):
    me = await alice.get("/api/auth/me")
    assert me.status_code == 200
    assert me.json()["email"] == "alice@example.com"

    idea = await create_idea(alice)
    task = await create_task(alice, idea["id"])
    collection = await create_collection(alice)

    assert await mongo.ideas.count_documents({}) == 1
    assert task["title"] == "Sketch UI"
    assert collection["name"] == "Side projects"
