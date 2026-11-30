"""Tests for contact names on senders.

Chat results carried only the raw `last_sender` JID, so callers saw phone
numbers or opaque LIDs. `last_sender_name` and the message `sender_name` resolve
the JID through whatsmeow_contacts (a LID goes through whatsmeow_lid_map first)
and fall back to the bare number when no name is known.
"""

import sqlite3

import pytest

import whatsapp

GROUP = "120363000000000009@g.us"
PHONE_SENDER = "31600000001@s.whatsapp.net"
LID_SENDER = "111111111111111@lid"
UNKNOWN_SENDER = "31699999999@s.whatsapp.net"
UNMAPPED_LID = "222222222222222@lid"
DM_PHONE = "31600000001@s.whatsapp.net"
DM_LID = "31600000003@s.whatsapp.net"
DM_UNKNOWN = "31699999999@s.whatsapp.net"


def _make_messages_db(path):
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE TABLE chats (
            jid TEXT PRIMARY KEY, name TEXT, last_message_time TIMESTAMP, last_read_time TIMESTAMP
        );
        CREATE TABLE messages (
            id TEXT, chat_jid TEXT, sender TEXT, content TEXT, timestamp TIMESTAMP, is_from_me BOOLEAN,
            media_type TEXT, filename TEXT, url TEXT, media_key BLOB, file_sha256 BLOB,
            file_enc_sha256 BLOB, file_length INTEGER, quoted_message_id TEXT, PRIMARY KEY (id, chat_jid)
        );
        """
    )
    conn.executemany(
        "INSERT INTO chats (jid, name, last_message_time) VALUES (?, ?, ?)",
        [
            (GROUP, "Project Group", "2024-01-15 10:00:00+00:00"),
            (DM_PHONE, "31600000001", "2024-01-15 09:00:00+00:00"),
            (DM_LID, "31600000003", "2024-01-15 08:00:00+00:00"),
            (DM_UNKNOWN, "31699999999", "2024-01-15 07:00:00+00:00"),
        ],
    )
    msgs = [
        ("g1", GROUP, PHONE_SENDER, "a", "2024-01-15 09:56:00+00:00", 0),
        ("g2", GROUP, LID_SENDER, "b", "2024-01-15 09:57:00+00:00", 0),
        ("g3", GROUP, UNKNOWN_SENDER, "c", "2024-01-15 09:58:00+00:00", 0),
        ("g4", GROUP, UNMAPPED_LID, "d", "2024-01-15 09:59:00+00:00", 0),
        ("g5", GROUP, "31617774984", "e", "2024-01-15 10:00:00+00:00", 1),
        # Last sender of each direct chat: phone JID, LID JID, unknown number.
        ("d1", DM_PHONE, "31600000001", "x", "2024-01-15 09:00:00+00:00", 0),
        ("d2", DM_LID, LID_SENDER, "y", "2024-01-15 08:00:00+00:00", 0),
        ("d3", DM_UNKNOWN, "31699999999", "z", "2024-01-15 07:00:00+00:00", 0),
    ]
    conn.executemany(
        "INSERT INTO messages (id, chat_jid, sender, content, timestamp, is_from_me) VALUES (?, ?, ?, ?, ?, ?)",
        msgs,
    )
    conn.commit()
    conn.close()


def _make_whatsmeow_db(path):
    conn = sqlite3.connect(path)
    conn.executescript(
        """
        CREATE TABLE whatsmeow_contacts (
            our_jid TEXT, their_jid TEXT, first_name TEXT, full_name TEXT, push_name TEXT,
            business_name TEXT, PRIMARY KEY (our_jid, their_jid)
        );
        CREATE TABLE whatsmeow_lid_map (lid TEXT PRIMARY KEY, pn TEXT UNIQUE NOT NULL);
        """
    )
    conn.executemany(
        "INSERT INTO whatsmeow_contacts VALUES (?, ?, ?, ?, ?, ?)",
        [
            ("me@s.whatsapp.net", PHONE_SENDER, "", "Ada Lovelace", "Ada", ""),
            ("me@s.whatsapp.net", "31600000003@s.whatsapp.net", "", "", "Grace", ""),
        ],
    )
    conn.execute("INSERT INTO whatsmeow_lid_map VALUES (?, ?)", ("111111111111111", "31600000003"))
    conn.commit()
    conn.close()


@pytest.fixture
def dbs(tmp_path, monkeypatch):
    messages = tmp_path / "messages.db"
    whatsmeow = tmp_path / "whatsapp.db"
    _make_messages_db(str(messages))
    _make_whatsmeow_db(str(whatsmeow))
    monkeypatch.setattr(whatsapp, "MESSAGES_DB_PATH", str(messages))
    monkeypatch.setattr(whatsapp, "WHATSMEOW_DB_PATH", str(whatsmeow))
    return messages, whatsmeow


def _chats(**kwargs):
    return {chat["jid"]: chat for chat in whatsapp.list_chats(limit=50, **kwargs)}


def test_last_sender_name_for_phone_jid(dbs):
    chat = _chats()[DM_PHONE]
    assert chat["name"] == "Ada Lovelace"
    assert chat["last_sender"] == "31600000001"
    assert chat["last_sender_name"] == "Ada Lovelace"


def test_last_sender_name_for_lid_jid(dbs):
    chat = _chats()[DM_LID]
    assert chat["last_sender"] == LID_SENDER
    assert chat["last_sender_name"] == "Grace"


def test_last_sender_name_falls_back_to_number(dbs):
    chat = _chats()[DM_UNKNOWN]
    assert chat["name"] == "31699999999"
    assert chat["last_sender_name"] == "31699999999"


def test_last_sender_name_for_own_message_and_group_name_unchanged(dbs):
    chat = _chats()[GROUP]
    assert chat["name"] == "Project Group"
    assert chat["last_sender_name"] == "Me"


def test_last_sender_name_absent_without_last_message(dbs):
    chat = _chats(include_last_message=False)[DM_PHONE]
    assert chat["last_sender"] is None
    assert chat["last_sender_name"] is None


def test_get_chat_has_last_sender_name(dbs):
    chat = whatsapp.get_chat(DM_LID)
    assert chat["last_sender_name"] == "Grace"


def test_group_message_sender_names(dbs):
    messages = {m["id"]: m for m in whatsapp.list_messages(chat_jid=GROUP, limit=20, include_context=False)}
    assert messages["g1"]["sender_name"] == "Ada Lovelace"
    assert messages["g2"]["sender_name"] == "Grace"
    assert messages["g3"]["sender_name"] == "31699999999"
    assert messages["g4"]["sender_name"] == "222222222222222"
    assert messages["g5"]["sender_name"] == "Me"
    # Raw JID fields stay as stored.
    assert messages["g2"]["sender_jid"] == LID_SENDER


def test_whatsmeow_db_is_opened_read_only(dbs, tmp_path, monkeypatch):
    missing = tmp_path / "missing" / "whatsapp.db"
    missing.parent.mkdir()
    monkeypatch.setattr(whatsapp, "WHATSMEOW_DB_PATH", str(missing))
    with pytest.raises(sqlite3.OperationalError):
        whatsapp._connect_whatsmeow_db()
    assert not missing.exists()
    _, whatsmeow = dbs
    monkeypatch.setattr(whatsapp, "WHATSMEOW_DB_PATH", str(whatsmeow))
    conn = whatsapp._connect_whatsmeow_db()
    try:
        with pytest.raises(sqlite3.OperationalError):
            conn.execute("DELETE FROM whatsmeow_contacts")
    finally:
        conn.close()
