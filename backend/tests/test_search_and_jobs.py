import json
from datetime import datetime, timedelta, timezone

from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.document_index import claim_next_job, complete_job, record_job_failure
from app.models import (
    Base,
    Chatbot,
    Conversation,
    DocumentChunk,
    DocumentIndexJob,
    KnowledgeDocument,
    User,
)
from app.repositories.chunk_search import install_sqlite_search, search_chunk_candidates
from app.services.account_export import stream_account_export
from app.services.retention import cleanup_expired_conversations


def make_session_factory(tmp_path):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'index-test.sqlite'}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)
    install_sqlite_search(engine)
    return engine, sessionmaker(engine, expire_on_commit=False)


def add_document(db, owner_id, name, text):
    bot = db.scalar(select(Chatbot).where(Chatbot.owner_id == owner_id))
    document = KnowledgeDocument(bot_id=bot.id, name=name, content=text)
    db.add(document)
    db.flush()
    db.add(DocumentChunk(document_id=document.id, position=0, content=text, embedding="[1,0]"))
    db.flush()
    return document


def test_indexed_search_scopes_candidates_to_bot_and_caps_limit(tmp_path):
    engine, factory = make_session_factory(tmp_path)
    with factory.begin() as db:
        first = User(email="one@example.test", password_hash="x")
        second = User(email="two@example.test", password_hash="x")
        db.add_all([first, second])
        db.flush()
        first_bot = Chatbot(owner_id=first.id, name="one")
        second_bot = Chatbot(owner_id=second.id, name="two")
        db.add_all([first_bot, second_bot])
        db.flush()
        add_document(db, first.id, "first", "Horário de atendimento de segunda a sexta")
        add_document(db, second.id, "second", "Horário de atendimento de segunda a sexta")

    with factory() as db:
        result = search_chunk_candidates(db, first_bot.id, "horário atendimento", 10_000)
        assert len(result) == 1
        assert "Horário" in result[0][0]
        assert result[0][1] == [1.0, 0.0]
        assert search_chunk_candidates(db, first_bot.id, "zzzz no match") == []

    engine.dispose()


def test_database_queue_claim_completion_and_retry(tmp_path):
    engine, factory = make_session_factory(tmp_path)
    with factory.begin() as db:
        user = User(email="owner@example.test", password_hash="x")
        db.add(user)
        db.flush()
        bot = Chatbot(owner_id=user.id, name="bot")
        db.add(bot)
        db.flush()
        document = KnowledgeDocument(bot_id=bot.id, name="guide", content="content", indexing_status="pending")
        db.add(document)
        db.flush()
        db.add(DocumentChunk(document_id=document.id, position=0, content="content", embedding=""))
        db.add(DocumentIndexJob(document_id=document.id, status="pending", attempts=0))
        document_id = document.id

    claimed = claim_next_job(factory)
    assert claimed is not None
    job_id, claimed_document_id, attempt, worker_id = claimed
    assert claimed_document_id == document_id
    assert attempt == 1

    with factory() as db:
        chunk_id, content = db.execute(
            select(DocumentChunk.id, DocumentChunk.content)
        ).one()
    record_job_failure(job_id, document_id, worker_id, attempt, TimeoutError(), factory)
    with factory() as db:
        job = db.get(DocumentIndexJob, job_id)
        assert job.status == "pending"
        assert job.last_error == "TimeoutError"
        available_at = job.available_at.replace(tzinfo=timezone.utc)
        assert available_at > datetime.now(timezone.utc) - timedelta(seconds=1)
    complete_job(job_id, document_id, worker_id, [(chunk_id, content)], [[0.1, 0.9]], factory)
    with factory() as db:
        assert db.get(DocumentIndexJob, job_id) is None
        assert db.get(KnowledgeDocument, document_id).indexing_status == "ready"
        assert json.loads(db.get(DocumentChunk, chunk_id).embedding) == [0.1, 0.9]
    engine.dispose()


def test_streamed_export_preserves_json_shape_and_retention_is_owner_scoped(tmp_path):
    engine, factory = make_session_factory(tmp_path)
    with factory.begin() as db:
        first = User(email="first@example.test", password_hash="x")
        second = User(email="second@example.test", password_hash="x")
        db.add_all([first, second])
        db.flush()
        first_bot = Chatbot(owner_id=first.id, name="first", allowed_domains="https://example.test")
        second_bot = Chatbot(owner_id=second.id, name="second")
        db.add_all([first_bot, second_bot])
        db.flush()
        old = Conversation(bot_id=first_bot.id, visitor_id="old")
        other_old = Conversation(bot_id=second_bot.id, visitor_id="other")
        db.add_all([old, other_old])
        db.flush()
        from app.models import Message

        db.add(Message(conversation_id=old.id, role="user", content="hello"))
        first_id, old_id, other_old_id = first.id, old.id, other_old.id

    with factory() as db:
        export = json.loads("".join(stream_account_export(
            db,
            {"id": first_id, "email": "first@example.test", "created_at": "now"},
        )))
        assert export["bots"][0]["name"] == "first"
        assert export["bots"][0]["allowed_domains"] == ["https://example.test"]
        assert export["bots"][0]["conversations"][0]["messages"][0]["content"] == "hello"

        deleted = cleanup_expired_conversations(
            db,
            datetime.now(timezone.utc) + timedelta(days=1),
            owner_id=first_id,
        )
        assert deleted == 1
        assert db.get(Conversation, old_id) is None
        assert db.get(Conversation, other_old_id) is not None
    engine.dispose()

