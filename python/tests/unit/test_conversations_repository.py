import pytest

from jarvis_ai.conversations.memory import InMemoryConversationsStore
from jarvis_ai.conversations.models import title_from


@pytest.mark.asyncio
async def test_create_and_list_messages() -> None:
    store = InMemoryConversationsStore()
    conv_id = await store.create_conversation("user-a")
    await store.append_message("user-a", conv_id, "user", "hello")
    await store.append_message("user-a", conv_id, "assistant", "hi there")

    msgs = await store.list_messages("user-a", conv_id)
    assert len(msgs) == 2
    assert msgs[0].role == "user"
    assert msgs[1].content == "hi there"


@pytest.mark.asyncio
async def test_user_b_cannot_access_user_a_conversation() -> None:
    store = InMemoryConversationsStore()
    conv_id = await store.create_conversation("user-a")
    assert await store.get_conversation("user-b", conv_id) is None
    assert await store.list_messages("user-b", conv_id) == []


@pytest.mark.asyncio
async def test_list_conversations_scoped_by_user() -> None:
    store = InMemoryConversationsStore()
    await store.create_conversation("user-a")
    await store.create_conversation("user-b")
    a_convs = await store.list_conversations("user-a")
    assert len(a_convs) == 1
    assert a_convs[0].user_id == "user-a"


@pytest.mark.asyncio
async def test_a_chat_is_named_after_its_first_message() -> None:
    store = InMemoryConversationsStore()
    conv_id = await store.create_conversation("user-a")
    await store.append_message("user-a", conv_id, "user", "  What’s on\nmy plate today? ")
    await store.append_message("user-a", conv_id, "assistant", "Nothing yet.")
    await store.append_message("user-a", conv_id, "user", "what?")
    assert (await store.list_conversations("user-a"))[0].title == "What’s on my plate today?"


def test_long_names_are_cut_at_a_word() -> None:
    title = title_from("Plan a three day trip to Goa for my parents, with a hotel near the beach")
    assert title == "Plan a three day trip to Goa for my parents, with a hotel…"
    assert title_from("x" * 90) == "x" * 60 + "…"
    assert title_from(" \n ") is None
