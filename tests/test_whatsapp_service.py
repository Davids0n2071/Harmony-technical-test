import pytest

from whatsapp_integration.models import Message, MessageStatus
from whatsapp_integration.exceptions import (AuthenticationError,ContactNotFoundError,MessageSendError,RateLimitError,InvalidPayloadError,MessageNotFoundError,)
from unittest.mock import patch, AsyncMock 

async def test_send_message_success(service, mock_client, real_storage, sample_message):
    mock_client.post_message.return_value = {"messages": [{"id": "wamid.xyz"}]}

  
    result = await service.send_message(sample_message)

    assert result == MessageStatus.SENT
    assert mock_client.post_message.call_count == 1

    saved_message = real_storage.get_messages_by_contact(sample_message.to)
    assert len(saved_message) == 1
    assert saved_message[0].status == MessageStatus.SENT

async def test_send_message_authentication_error_does_not_retry(service, mock_client, real_storage, sample_message):
   
    mock_client.post_message.side_effect= AuthenticationError("API token is invalid or expired")


    with pytest.raises(AuthenticationError):
        await service.send_message(sample_message)

    assert mock_client.post_message.call_count == 1

    saved_message = real_storage.get_messages_by_contact(sample_message.to)
    assert len(saved_message) == 0


async def test_send_message_recovers_after_retry(service, mock_client, real_storage, sample_message):

    mock_client.post_message.side_effect = [MessageSendError("API error 500: internal error"),{"messages": [{"id": "wamid.abc123"}]}] # 2da llamada: éxito]

    result = await service.send_message(sample_message)

    assert result == MessageStatus.SENT
    assert mock_client.post_message.call_count == 2

    saved_message = real_storage.get_messages_by_contact(sample_message.to)
    assert len(saved_message) == 1
    assert saved_message[0].status == MessageStatus.SENT

async def test_send_message_fails_after_all_retries(service, mock_client, real_storage, sample_message):
   
    mock_client.post_message.side_effect= [MessageSendError("API error 500: internal error"),MessageSendError("API error 500: internal error"),MessageSendError("API error 500: internal error")]


    with pytest.raises(MessageSendError):
        await service.send_message(sample_message)

    assert mock_client.post_message.call_count == 3

    saved_message = real_storage.get_messages_by_contact(sample_message.to)
    assert len(saved_message) == 1
    assert saved_message[0].status == MessageStatus.FAILED

@patch("whatsapp_integration.whatsapp_service_v2.asyncio.sleep", new_callable=AsyncMock)
async def test_send_message_rate_limit_retries_and_eventually_fails(
    mock_sleep, service, mock_client, real_storage, sample_message
):
    mock_client.post_message.side_effect = [
        RateLimitError("..."),
        RateLimitError("..."),
        RateLimitError("..."),
    ]

    with pytest.raises(RateLimitError):
        await service.send_message(sample_message)

    assert mock_client.post_message.call_count == 3
    assert mock_sleep.call_count == 2
    saved_message = real_storage.get_messages_by_contact(sample_message.to)
    assert len(saved_message) == 1
    assert saved_message[0].status == MessageStatus.FAILED

def test_receive_message_valid_payload(service, real_storage):
    phone_number_id = 1 
    payload = {
        "entry": [{"changes": [{"value": {
            "metadata": {"phone_number_id": phone_number_id},
            "messages": [{"id": "1", "type": "text", "text": {"body": "mensaje"}}],
        }}]}]
    }

    message = service.receive_message(payload)

    assert message.body == "mensaje"
    saved_message = real_storage.get_messages_by_contact(phone_number_id)
    assert len(saved_message) == 1
    assert saved_message[0].id == "1"
   

def test_receive_message_invalid_payload_raises_error(service, real_storage):
    payload = { }

    with pytest.raises(InvalidPayloadError):
        service.receive_message(payload)


def test_handle_status_update_valid_payload(service, real_storage, sample_message):

    real_storage.save_message(sample_message)

    payload = {
        "entry": [{"changes": [{"value": {
            "statuses": [{"id": sample_message.id, "status": "delivered"}],
        }}]}]
    }

    new_status = service.handle_status_update(payload)

    assert new_status == MessageStatus.DELIVERED
    assert sample_message.status == MessageStatus.DELIVERED


def test_handle_status_update_invalid_payload_raises_error(service, real_storage):
    payload = {}

    with pytest.raises(InvalidPayloadError):
        service.handle_status_update(payload)


def test_handle_status_update_unknown_message_id_raises_error(service, real_storage):
    payload = {
        "entry": [{"changes": [{"value": {
            "statuses": [{"id": "id-que-no-existe", "status": "delivered"}],
        }}]}]
    }

    with pytest.raises(MessageNotFoundError):
        service.handle_status_update(payload)


# --- update_message_status directo sobre storage, sin pasar por service ---

def test_update_message_status_raises_when_not_found(real_storage):
    with pytest.raises(MessageNotFoundError):
        real_storage.update_message_status("id-inexistente", MessageStatus.SENT)


# --- send_bulk: resultados mixtos (éxito + fallo) en un mismo chunk ---

@patch("whatsapp_integration.whatsapp_service_v2.asyncio.sleep", new_callable=AsyncMock)
async def test_send_bulk_mixed_results(mock_sleep, service, mock_client, real_storage):
    msg1 = Message(id="m1", to="+571111111", body="hola 1")
    msg2 = Message(id="m2", to="+572222222", body="hola 2")

    mock_client.post_message.side_effect = [
        {"messages": [{"id": "wamid.1"}]},              # msg1: éxito
        MessageSendError("API error 500"),                # msg2: intento 1
        MessageSendError("API error 500"),                # msg2: intento 2
        MessageSendError("API error 500"),                # msg2: intento 3
    ]

    statuses = await service.send_bulk([msg1, msg2])

    assert statuses == [MessageStatus.SENT, MessageStatus.FAILED]
    assert msg2.error is not None 

    saved_msg1 = real_storage.get_messages_by_contact(msg1.to)
    assert saved_msg1[0].status == MessageStatus.SENT

    saved_msg2 = real_storage.get_messages_by_contact(msg2.to)
    assert saved_msg2[0].status == MessageStatus.FAILED