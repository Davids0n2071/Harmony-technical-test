"""
Shared pytest fixtures for the WhatsApp integration test suite.
"""

from unittest.mock import AsyncMock

import pytest

from whatsapp_integration.models import Message, MessageType
from whatsapp_integration.whatsapp_service_v2 import InMemoryMessageStorage, WhatsAppService


@pytest.fixture
def mock_client() -> AsyncMock:
    return AsyncMock()


@pytest.fixture
def sample_message() -> Message:
    return Message(
        id="msg-001",
        to="+573001234567",
        body="Hello from Harmony",
        message_type=MessageType.TEXT,
    )


@pytest.fixture
def real_storage() -> InMemoryMessageStorage:
    return InMemoryMessageStorage()


@pytest.fixture
def service(mock_client, real_storage) -> WhatsAppService:
    return WhatsAppService(
        api_token="fake-token",
        phone_number_id="fake-phone-id",
        client=mock_client,
        storage=real_storage,
    )