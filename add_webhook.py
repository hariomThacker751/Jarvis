import re

with open('main.py', 'r', encoding='utf-8') as f:
    code = f.read()

omnichannel_webhook = '''
# ---- Omnichannel Webhook (WhatsApp / Facebook / LinkedIn via n8n) ---------
class OmnichannelRequest(BaseModel):
    platform: str  # e.g., "whatsapp", "facebook", "linkedin"
    sender_id: str
    message: str
    conversation_id: Optional[str] = None

@app.post("/api/webhook/omnichannel")
async def api_omnichannel_webhook(body: OmnichannelRequest):
    """
    Ingest messages from external platforms (WhatsApp, etc.) routed via n8n.
    Responds with the AI's reply, which n8n can then send back to the user.
    """
    if not body.message.strip():
        return {"status": "error", "error": "Empty message"}

    # Use the sender_id to maintain a consistent conversation memory per user
    conv_id = body.conversation_id or f"{body.platform}_{body.sender_id}"
    
    # Process the message through the AI Bridge
    # This runs the same autonomous logic as the web UI chat
    reply_text = await asyncio.to_thread(
        CHAT_BRIDGE.process, body.message.strip(), conv_id
    )
    
    # Return the reply synchronously back to the caller (e.g., n8n)
    return {
        "status": "success",
        "reply": reply_text,
        "platform": body.platform,
        "conversation_id": conv_id
    }
'''

# Insert the webhook route before the Assistant Chat section
if '# Assistant Chat' in code:
    code = code.replace('# Assistant Chat', omnichannel_webhook + '\n\n# Assistant Chat')

with open('main.py', 'w', encoding='utf-8') as f:
    f.write(code)
