import re

with open('web/app.js', 'r', encoding='utf-8') as f:
    js = f.read()

widget_functions = '''
/* =========================================================================
 * Generative UI Widgets (Phase 2)
 * ========================================================================= */
function renderJobWidget(data) {
  const pct = data.total > 0 ? Math.round((data.progress / data.total) * 100) : 0;
  return `
    <div class="widget-card glass">
      <div class="widget-head">
        <div class="widget-title">
          <svg viewBox="0 0 24 24" class="ic sm" style="fill:var(--cyan); margin-right:6px;"><path d="M20 6h-4V4c0-1.1-.9-2-2-2h-4c-1.1 0-2 .9-2 2v2H4c-1.1 0-2 .9-2 2v11c0 1.1.9 2 2 2h16c1.1 0 2-.9 2-2V8c0-1.1-.9-2-2-2zM10 4h4v2h-4V4z"/></svg>
          Automated Job Pipeline
        </div>
        <span class="chip">${esc(data.status)}</span>
      </div>
      <div class="widget-body">
        <div style="color:var(--ink-dim); font-size:13px; margin-bottom:8px;">Targeting: <b>${esc(data.role)}</b></div>
        <div class="progress-row" style="margin:0; padding:0; justify-content:space-between; display:flex;">
          <span style="font-size:12px; color:var(--ink-mute)">Applications sent: ${data.progress}/${data.total}</span>
          <span style="font-size:12px; color:var(--cyan); font-weight:bold">${pct}%</span>
        </div>
        <div class="progress-bar-wrap" style="height:6px; background:rgba(255,255,255,0.1); border-radius:4px; margin-top:6px; overflow:hidden;">
          <div class="progress-bar-fill" style="width:${pct}%; height:100%; background:var(--grad); transition:width .4s var(--ease)"></div>
        </div>
      </div>
    </div>
  `;
}

function renderSocialWidget(data) {
  return `
    <div class="widget-card glass" style="border-color:var(--violet)">
      <div class="widget-head">
        <div class="widget-title">
          <svg viewBox="0 0 24 24" class="ic sm" style="fill:var(--violet); margin-right:6px;"><path d="M20 2H4c-1.1 0-2 .9-2 2v18l4-4h14c1.1 0 2-.9 2-2V4c0-1.1-.9-2-2 2zm0 14H6l-2 2V4h16v12z"/></svg>
          Social Draft: ${esc(data.platform)}
        </div>
        <button class="btn ghost sm" style="padding:2px 6px">Edit</button>
      </div>
      <div class="widget-body">
        <textarea class="item-edit" style="width:100%; background:rgba(0,0,0,0.3); border:1px solid var(--stroke); color:var(--ink); padding:10px; border-radius:8px; font-family:var(--font); font-size:13px; resize:vertical; min-height:120px;" readonly>${esc(data.draft)}</textarea>
        <div style="display:flex; gap:8px; margin-top:12px;">
          <button class="btn ghost sm" onclick="toast('Regenerating...', 'info')">Regenerate</button>
          <button class="btn primary sm" onclick="toast('Post published successfully!')">Post to ${esc(data.platform)}</button>
        </div>
      </div>
    </div>
  `;
}

function appendAssistantMessage(role, content) {
  const container = document.getElementById("assistant-messages");
  const isUser = role === "user";
  const div = document.createElement("div");
  div.className = \`assistant-msg \${isUser ? "assistant-msg-user" : "assistant-msg-bot"}\`;
  
  if (isUser) {
    div.innerHTML = \`<div class="msg-avatar user-avatar"><svg viewBox="0 0 24 24"><path d="M12 12c2.21 0 4-1.79 4-4s-1.79-4-4-4-4 1.79-4 4 1.79 4 4 4zm0 2c-2.67 0-8 1.34-8 4v2h16v-2c0-2.66-5.33-4-8-4z"/></svg></div><div class="msg-content"><strong>You</strong><p>\${esc(content)}</p></div>\`;
  } else {
    let widgetHtml = "";
    try {
      let parseStr = content;
      if (parseStr.includes("\`\`\`json")) {
        parseStr = parseStr.split("\`\`\`json")[1].split("\`\`\`")[0].trim();
      }
      const obj = JSON.parse(parseStr);
      if (obj.widget === "job_applier") {
        widgetHtml = renderJobWidget(obj.data);
      } else if (obj.widget === "social_draft") {
        widgetHtml = renderSocialWidget(obj.data);
      } else {
        throw new Error("Unknown widget");
      }
    } catch(e) {
      widgetHtml = \`<p>\${esc(content)}</p>\`;
    }
    
    div.innerHTML = \`<div class="msg-avatar"><svg viewBox="0 0 24 24"><path d="M20 2H4c-1.1 0-2 .9-2 2v18l4-4h14c1.1 0 2-.9 2-2V4c0-1.1-.9-2-2 2zm0 14H6l-2 2V4h16v12z"/></svg></div><div class="msg-content"><strong>Autonerve</strong>\${widgetHtml}</div>\`;
  }
  container.appendChild(div);
  container.scrollTop = container.scrollHeight;
}
'''

# Find the existing function and replace it
pattern = re.compile(r'function appendAssistantMessage\(role, content\) \{.*?container\.scrollTop = container\.scrollHeight;\s*\}', re.DOTALL)
js = pattern.sub(widget_functions.strip(), js)

with open('web/app.js', 'w', encoding='utf-8') as f:
    f.write(js)

print("Widgets injected successfully.")
