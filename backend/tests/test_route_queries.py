from fastapi import HTTPException
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app import main
from app.models import Base, Chatbot, Conversation, Message, User


def test_conversation_and_message_pagination_preserves_scope(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'pagination.sqlite'}")
    Base.metadata.create_all(engine)
    with Session(engine, expire_on_commit=False) as db:
        owner = User(email="owner@example.test", password_hash="x")
        other = User(email="other@example.test", password_hash="x")
        db.add_all([owner, other])
        db.flush()
        bot = Chatbot(owner_id=owner.id, name="owner bot")
        other_bot = Chatbot(owner_id=other.id, name="other bot")
        db.add_all([bot, other_bot])
        db.flush()
        conversation = Conversation(bot_id=bot.id, visitor_id="visitor")
        other_conversation = Conversation(bot_id=other_bot.id, visitor_id="other visitor")
        db.add_all([conversation, other_conversation])
        db.flush()
        db.add_all(
            Message(
                conversation_id=conversation.id,
                role="user",
                content=f"message-{index}",
            )
            for index in range(1, 6)
        )
        db.commit()

        result = main.list_conversations(
            bot.id,
            limit=10,
            before_id=None,
            message_limit=2,
            user=owner,
            db=db,
        )
        conversations = result.conversations
        assert [item.id for item in conversations] == [conversation.id]
        assert [item.content for item in conversations[0].messages] == [
            "message-4",
            "message-5",
        ]

        first_page = main.list_conversation_messages(
            bot.id,
            conversation.id,
            limit=2,
            before_id=None,
            user=owner,
            db=db,
        )
        assert [item.content for item in first_page.messages] == ["message-4", "message-5"]
        assert first_page.next_cursor == 4
        second_page = main.list_conversation_messages(
            bot.id,
            conversation.id,
            limit=2,
            before_id=first_page.next_cursor,
            user=owner,
            db=db,
        )
        assert [item.content for item in second_page.messages] == ["message-2", "message-3"]

        with pytest.raises(HTTPException) as denied:
            main.list_conversation_messages(
                other_bot.id,
                conversation.id,
                limit=2,
                before_id=None,
                user=other,
                db=db,
            )
        assert denied.value.status_code == 404
    engine.dispose()
