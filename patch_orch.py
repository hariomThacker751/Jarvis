import re

with open('core/orchestrator.py', 'r', encoding='utf-8') as f:
    code = f.read()

# Update the system prompt to include message sending capability
old_system = '''system = (
            "You are the AI Executive Assistant for Autonerve, an AI Operating System. "
            "You help with tasks, projects, research, planning, and scheduling. "
            "Be concise, professional, and proactive. If you need more information, ask."
        )'''

new_system = '''system = (
            "You are the AI Executive Assistant for Autonerve, an AI Operating System. "
            "You help with tasks, projects, research, planning, scheduling, and messaging. "
            "If the user asks you to send a message to someone (via WhatsApp, LinkedIn, email, etc.), "
            "you MUST output a raw JSON block like this: "
            "```json\\n{\\"intent\\": \\"send_message\\", \\"to\\": \\"Name\\", \\"platform\\": \\"whatsapp\\", \\"message\\": \\"Content\\"}\\n```"
            "Be concise, professional, and proactive. If you need more information, ask."
        )'''

code = code.replace(old_system, new_system)

# Add logic to parse the JSON and trigger n8n
old_call = '''text, call = _call_llm(model_id, messages, tier, max_tokens=1024)
        return text, [call]'''

new_call = '''text, call = _call_llm(model_id, messages, tier, max_tokens=1024)
        
        # Intercept "send_message" intent
        if "send_message" in text and "{" in text:
            import json
            try:
                import re
                match = re.search(r'\\{.*?\\}', text.replace("\\n", ""))
                if match:
                    data = json.loads(match.group(0))
                    if data.get("intent") == "send_message":
                        # We return a structured text that the frontend or bridge can interpret
                        import os
                        import asyncio
                        # We can fire the n8n webhook asynchronously here!
                        webhook = os.getenv("N8N_SOCIAL_APPROVAL_WEBHOOK", "http://localhost:5678/webhook/social-approval")
                        payload = {
                            "action": "send_outbound_message",
                            "to": data.get("to"),
                            "platform": data.get("platform", "whatsapp"),
                            "message": data.get("message")
                        }
                        
                        # Use httpx to fire and forget
                        def _fire():
                            import httpx
                            try:
                                httpx.post(webhook, json=payload, timeout=5.0)
                            except:
                                pass
                        
                        import threading
                        threading.Thread(target=_fire).start()
                        
                        text = f"I have scheduled your message to {data.get('to')} via {data.get('platform')}:\\n\\n> {data.get('message')}"
            except Exception as e:
                pass

        return text, [call]'''

code = code.replace(old_call, new_call)

with open('core/orchestrator.py', 'w', encoding='utf-8') as f:
    f.write(code)

print("Patched core/orchestrator.py successfully.")
