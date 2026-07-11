"""
WhatsApp Business API integration service.

This module provides a concrete implementation of the MessageSender,
MessageReceiver, and MessageStorage interfaces for the WhatsApp Business API.
"""


import uuid
from typing import Dict, List, Optional
import asyncio   
import httpx   

from .exceptions import AuthenticationError, ContactNotFoundError, MessageSendError, RateLimitError, InvalidPayloadError,MessageNotFoundError
from .interfaces import MessageReceiver, MessageSender, MessageStorage
from .models import Contact, Conversation, Message, MessageStatus, MessageType
from datetime import datetime, timezone


# ---------------------------------------------------------------------------
# In-memory storage implementation
# ---------------------------------------------------------------------------

class InMemoryMessageStorage(MessageStorage):
    """Simple in-memory storage for messages and conversations."""

    def __init__(self):
        self._messages_by_id: Dict[str, Message] = {}
        self._message_ids_by_phone: Dict[str, List[str]] = {}
        self._conversations: Dict[str, Conversation] = {}

    def save_message(self, message: Message) -> None:
        self._messages_by_id[message.id] = message
        self._message_ids_by_phone.setdefault(message.to, []).append(message.id)

        conversation = self._conversations.get(message.to)
        if conversation is None:
            conversation = Conversation(
                id=message.to,
                contact=Contact(phone_number=message.to, name=message.to),
            )
            self._conversations[message.to] = conversation
        conversation.messages.append(message)
        conversation.last_activity = message.created_at

    def get_conversation(self, conversation_id: str) -> Optional[Conversation]:
        return self._conversations.get(conversation_id)

    def get_messages_by_contact(self, phone_number: str) -> List[Message]:
        ids = self._message_ids_by_phone.get(phone_number, [])
        return [self._messages_by_id[mid] for mid in ids]

    def update_message_status(self, message_id: str, status: MessageStatus) -> None:
        try:
            self._messages_by_id[message_id].status = status
        except KeyError as e:
            raise MessageNotFoundError(f"No message found with id: {message_id}") from e
        
            
            


# ---------------------------------------------------------------------------
# WhatsApp HTTP client
# ---------------------------------------------------------------------------

class WhatsAppHttpClient:
    """Low-level HTTP client that wraps the WhatsApp Business API."""

    BASE_URL = "https://api.whatsapp-business.pseudo/v1"
    TIMEOUT = 30

    def __init__(self, api_token: str, phone_number_id: str):
        self._api_token = api_token
        self._phone_number_id = phone_number_id
        self._client = httpx.AsyncClient(
            base_url=self.BASE_URL,
            timeout=self.TIMEOUT
        )

    def _get_headers(self) -> dict:
        return {
            "Authorization": f"Bearer {self._api_token}",
            "Content-Type": "application/json",
        }

    async def post_message(self, payload: dict) -> dict:
        # Reused across all requests via a single AsyncClient instance.
        response = await self._client.post(
            f"/{self._phone_number_id}/messages",
            json=payload,
            headers=self._get_headers()
        )

        if response.status_code == 401:
            raise AuthenticationError("Invalid or expired API token.")
        if response.status_code == 429:
            raise RateLimitError("WhatsApp API rate limit exceeded.")
        if response.status_code == 404:
            raise ContactNotFoundError("Phone number not found on WhatsApp.")
        if not response.is_success:
            raise MessageSendError(f"API error {response.status_code}: {response.text}")

        return response.json()
    
    async def close(self):
        await self._client.aclose()

    async def __aenter__(self):
        return self


    async def __aexit__(self, exc_type, exc_val, exc_tb):
        await self.close()

# ---------------------------------------------------------------------------
# Main service
# ---------------------------------------------------------------------------

class WhatsAppService(MessageSender, MessageReceiver):
    """
    Concrete WhatsApp Business API integration.

    Implements MessageSender and MessageReceiver to send and receive
    WhatsApp messages through the official Business API.
    """

    RETRY_ATTEMPTS = 3
    RETRY_DELAY_SECONDS = 2

    def __init__(self,api_token: str,phone_number_id: str,client: Optional[WhatsAppHttpClient] = None,storage: Optional[MessageStorage] = None,):
        self._client = client or WhatsAppHttpClient(api_token, phone_number_id)
        self._storage = storage or InMemoryMessageStorage()

    # ------------------------------------------------------------------
    # MessageSender implementation
    # ------------------------------------------------------------------

    async def send_message(self, message: Message) -> MessageStatus:
        payload = self._build_payload(message)

        for attempt in range(self.RETRY_ATTEMPTS):
            try:
                response = await self._client.post_message(payload)
                message.status = MessageStatus.SENT
                message.sent_at = datetime.now(timezone.utc)
                self._storage.save_message(message)
                self._storage.update_message_status(message.id, MessageStatus.SENT)
                return MessageStatus.SENT

            except RateLimitError:
                # Block the entire thread while waiting for the rate limit window to reset.
                if attempt < self.RETRY_ATTEMPTS - 1:
                    await asyncio.sleep(60)
                else:
                    message.status = MessageStatus.FAILED
                    self._storage.save_message(message)
                    raise

            except (AuthenticationError, ContactNotFoundError):
                raise

            except MessageSendError:
                if attempt < self.RETRY_ATTEMPTS - 1:
                    await asyncio.sleep(self.RETRY_DELAY_SECONDS)
                else:
                    message.status = MessageStatus.FAILED
                    self._storage.save_message(message)
                    raise

    async def send_bulk(self, messages: List[Message]) -> List[MessageStatus]:
        """
        Send a list of messages to different contacts.
        """
        chunk_size = 10
        all_statuses = []
        for i in range(0, len(messages), chunk_size):
            chunk = messages[i:i + chunk_size]
            # Send this chunk in parallel
            chunk_statuses = await asyncio.gather(
                *[self.send_message(m) for m in chunk],
                return_exceptions=True 
            )
            for msg, result in zip(chunk, chunk_statuses):
                if isinstance(result, Exception):
                    #  The message failed - we saved the error
                    msg.error = str(result)  # We assign the error details
                    all_statuses.append(MessageStatus.FAILED)
                else:
                    # We use the actual status returned by send_message
                    # (which could be SENT, PENDING, DELIVERED, etc.)
                    all_statuses.append(result)
        return all_statuses

    async def send_notification_to_all_contacts(self, contacts: List[Contact], body: str) -> List[MessageStatus]:
        """
        Broadcast a notification message to every contact in the list.

        Builds a new Message object for each contact and sends them
        sequentially, one request at a time.
        """
        messages = []
        for contact in contacts:
            message = Message(
                id=str(uuid.uuid4()),
                to=contact.phone_number,
                body=body,
            )
            messages.append(message)

        return await self.send_bulk(messages)

    # ------------------------------------------------------------------
    # MessageReceiver implementation
    # ------------------------------------------------------------------

    def receive_message(self, raw_payload: dict) -> Message:
       
        try:
            entry = raw_payload["entry"][0]
            change = entry["changes"][0]["value"]
            raw_msg = change["messages"][0]
            message = Message(
                id=raw_msg["id"],
                to=change["metadata"]["phone_number_id"],
                body=raw_msg.get("text", {}).get("body", ""),
                message_type=MessageType(raw_msg.get("type", "text")),
                status=MessageStatus.DELIVERED,
            )
            self._storage.save_message(message)
            return message
        except (KeyError, IndexError, ValueError) as e:
             raise InvalidPayloadError(f"Malformed webhook payload: {e}") from e
            

    def handle_status_update(self, raw_payload: dict) -> MessageStatus:
        try:
            entry = raw_payload["entry"][0]
            change = entry["changes"][0]["value"]
            status_data = change["statuses"][0]

            message_id = status_data["id"]
            new_status = MessageStatus(status_data["status"])
            self._storage.update_message_status(message_id, new_status)
            return new_status
        except (KeyError, IndexError, ValueError) as e:
            raise InvalidPayloadError(f"Malformed webhook payload: {e}") from e
    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def get_conversation_history(self, phone_number: str) -> List[Message]:
        """Return all messages exchanged with a phone number, loaded from storage."""
        all_messages = self._storage.get_messages_by_contact(phone_number)
        history = []
        for msg in all_messages:
            history.append(msg)
        return history

    def _build_payload(self, message: Message) -> dict:
        return {
            "messaging_product": "whatsapp",
            "to": message.to,
            "type": message.message_type.value,
            "text": {"body": message.body},
        }
