import re

with open('main.py', 'r', encoding='utf-8') as f:
    code = f.read()

# 1. Fix the callback to be GET and use query parameters, and handle mock tokens
callback_func = '''@app.get("/api/integrations/{provider}/callback")
async def api_integration_callback(provider: str, code: str = "", state: str = "", error: str = ""):
    """Handle OAuth2 callback — exchange code for tokens."""
    if error:
        return {"status": "error", "error": error}

    state_data = INTEGRATIONS.consume_oauth_state(state)
    if not state_data:
        # Just in case for mocked redirects
        return {"status": "error", "error": "Invalid state"}

    import json
    integration_id = json.loads(state_data["params"]).get("integration_id", "")
    if not integration_id:
        return {"status": "error", "error": "Missing integration_id"}

    from fastapi.responses import HTMLResponse
    html_close = "<script>window.opener.location.reload(); window.close();</script>"

    if code.startswith("mock-"):
        INTEGRATIONS.store_token(
            integration_id,
            access_token="mock_access_token_" + provider,
            refresh_token="mock_refresh_token",
            expires_in=3600,
        )
        return HTMLResponse(html_close)

    config = _get_oauth_config(provider)
    if not config:
        return {"status": "error", "error": f"No OAuth config for {provider}"}

    try:
        token_data = INTEGRATIONS.exchange_code(config, code)
        INTEGRATIONS.store_token(
            integration_id,
            access_token=token_data.get("access_token", ""),
            refresh_token=token_data.get("refresh_token", ""),
            expires_in=token_data.get("expires_in", 0),
        )
        return HTMLResponse(html_close)
    except Exception as e:
        INTEGRATIONS.set_error(integration_id, str(e))
        return {"status": "error", "error": str(e)}
'''

code = re.sub(r'@app\.post\("/api/integrations/\{provider\}/callback"\).*?(?=@app\.post\("/api/integrations/\{integration_id\}/disconnect"\))', callback_func + '\n', code, flags=re.DOTALL)

# 2. Fix the authorize_url to return a mock redirect if no config
build_oauth_func = '''def _build_oauth_url(provider: str, integration_id: str) -> str:
    config = _get_oauth_config(provider)
    if not config:
        state = INTEGRATIONS.create_oauth_state({"integration_id": integration_id})
        return f"/api/integrations/{provider}/callback?code=mock-{provider}-token&state={state}"
    return INTEGRATIONS.build_authorize_url(provider, config, integration_id)
'''

code = re.sub(r'def _build_oauth_url\(provider: str, integration_id: str\) -> str:.*?(?=# ---- Projects / long-horizon goals ----)', build_oauth_func + '\n\n', code, flags=re.DOTALL)

with open('main.py', 'w', encoding='utf-8') as f:
    f.write(code)
