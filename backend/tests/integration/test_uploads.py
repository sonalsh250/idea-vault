"""Image uploads: the file's real bytes decide the type, never its name or header."""

from bson import ObjectId

from tests.integration.conftest import create_idea

# Smallest valid PNG (1x1 transparent pixel).
TINY_PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
    "0000000d49444154789c6360000002000154a24f5d0000000049454e44ae426082"
)


async def _upload(user, name, content, content_type="image/png"):
    return await user.post("/api/ideas/image", files={"file": (name, content, content_type)})


async def test_real_image_is_uploaded_into_the_users_folder(alice, cloudinary_calls):
    r = await _upload(alice, "pic.png", TINY_PNG)
    assert r.status_code == 200, r.text
    assert r.json()["url"].startswith("https://res.cloudinary.com/")
    assert cloudinary_calls.uploads[0]["folder"] == f"idea-vault/{alice.id}"


async def test_non_image_disguised_as_png_is_rejected(alice, cloudinary_calls):
    r = await _upload(alice, "evil.png", b"#!/bin/sh\necho pwned\n")
    assert r.status_code == 400
    assert cloudinary_calls.uploads == []


async def test_oversized_file_is_rejected_before_upload(alice, cloudinary_calls):
    r = await _upload(alice, "big.png", TINY_PNG + b"\0" * (5 * 1024 * 1024))
    assert r.status_code == 400
    assert "5 MB" in r.json()["detail"]
    assert cloudinary_calls.uploads == []


async def test_removing_an_image_clears_it_and_deletes_it_from_cloudinary(alice, mongo, cloudinary_calls):
    url = "https://res.cloudinary.com/test/image/upload/v1/idea-vault/abc/photo.png"
    idea = await create_idea(alice, imageUrl=url)
    r = await alice.delete(f"/api/ideas/{idea['id']}/image")
    assert r.status_code == 204
    assert cloudinary_calls.deletes == ["v1/idea-vault/abc/photo"]
    assert (await mongo.ideas.find_one({"_id": ObjectId(idea["id"])}))["imageUrl"] is None


async def test_removing_an_image_that_does_not_exist_is_400(alice):
    idea = await create_idea(alice)
    assert (await alice.delete(f"/api/ideas/{idea['id']}/image")).status_code == 400
