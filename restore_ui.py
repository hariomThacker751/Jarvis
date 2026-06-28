import re

with open('web/app.html', 'r', encoding='utf-8') as f:
    html = f.read()

new_main_content = '''
      <header class="topbar">
        <div class="topbar-head">
          <h1 id="view-title">Chat</h1>
          <p class="topbar-sub" id="view-sub">Live operations across your autonomous agent.</p>
        </div>
        <div class="topbar-actions">
          <button class="btn ghost" id="refresh-btn">
            <svg viewBox="0 0 24 24" class="ic sm"><path d="M17.65 6.35A8 8 0 1 0 19.73 14h-2.08A6 6 0 1 1 12 6c1.66 0 3.14.69 4.22 1.78L13 11h7V4l-2.35 2.35z"/></svg>
            Refresh
          </button>
        </div>
      </header>

      <!-- ===== ASSISTANT (Chat) ===== -->
      <section class="view active" id="view-assistant">
        <div class="card glass" style="display:flex; flex-direction:column; height: calc(100vh - 120px); padding:0; overflow:hidden;">
          <div class="card-head" style="padding: 16px 20px; border-bottom: 1px solid var(--stroke); margin:0;">
            <h3>Jarvis / Chief of Staff</h3>
            <span class="chip" id="assistant-chip" style="background:rgba(52,224,161,.16); color:var(--green)">ready</span>
          </div>
          
          <div id="assistant-messages" style="flex:1; overflow-y:auto; padding: 20px; display:flex; flex-direction:column; gap:16px;">
            <div class="assistant-msg assistant-msg-bot">
              <div class="msg-avatar"><svg viewBox="0 0 24 24"><path d="M20 2H4c-1.1 0-2 .9-2 2v18l4-4h14c1.1 0 2-.9 2-2V4c0-1.1-.9-2-2 2zm0 14H6l-2 2V4h16v12z"/></svg></div>
              <div class="msg-content">
                <strong>Autonerve</strong>
                <p>I am online. You can ask me to draft social posts, apply to jobs, or manage tasks.</p>
              </div>
            </div>
          </div>
          
          <div style="padding: 16px; border-top: 1px solid var(--stroke); background:rgba(0,0,0,0.2);">
            <form id="assistant-form" style="display:flex; gap:12px; position:relative;">
              <input type="text" id="assistant-input" placeholder="Message Jarvis..." style="flex:1; background:rgba(255,255,255,0.05); border:1px solid var(--stroke); padding:14px 16px; border-radius:12px; color:var(--ink); outline:none;" autocomplete="off" />
              <button type="button" id="voice-btn" class="btn ghost" style="position:absolute; right:110px; top:4px; height:38px; width:38px; padding:0; display:grid; place-items:center; border-radius:8px;">
                <svg viewBox="0 0 24 24" width="18" height="18" fill="currentColor"><path d="M12 14c1.66 0 3-1.34 3-3V5c0-1.66-1.34-3-3-3S9 3.34 9 5v6c0 1.66 1.34 3 3 3z"/><path d="M17 11c0 2.76-2.24 5-5 5s-5-2.24-5-5H5c0 3.53 2.61 6.43 6 6.92V21h2v-3.08c3.39-.49 6-3.39 6-6.92h-2z"/></svg>
              </button>
              <button type="submit" id="assistant-send-btn" class="btn primary" style="border-radius:12px; padding:0 24px;">Send</button>
            </form>
            <div id="assistant-hint" class="hint" style="text-align:center; margin-top:8px;">Ask me anything — I'll figure out the tools needed.</div>
          </div>
        </div>
      </section>

      <!-- ===== DASHBOARD ===== -->
      <section class="view" id="view-dashboard">
        <div class="hero glass">
          <div class="hero-orb-wrap">
            <div class="orb3d">
              <div class="orb-sphere"></div>
              <div class="orb-ring or1"></div>
              <div class="orb-ring or2"></div>
              <div class="orb-ring or3"></div>
              <div class="orb-glow"></div>
            </div>
          </div>
          <div class="hero-copy">
            <span class="eyebrow">System Status</span>
            <h2>All systems nominal</h2>
            <p>You have 3 high-priority tasks due today, 1 HITL request pending, and your automated job pipeline applied to 12 roles overnight.</p>
            <div class="hero-tags">
              <span class="tag">System Load: 12%</span>
              <span class="tag">AI Agents: 2 Active</span>
            </div>
          </div>
        </div>

        <div class="grid-2">
          <div class="card glass">
            <div class="card-head">
              <h3>Today's Focus</h3>
              <span class="chip">3 Due</span>
            </div>
            <div class="list" id="dashboard-tasks">
              <div class="item">
                <div class="item-top"><span class="item-title">Review Model Architecture</span><span class="item-sub" style="color:var(--amber)">In Progress</span></div>
                <div class="item-body">Review the recent changes to the ResNet implementation in the backend.</div>
                <div class="item-actions"><button class="btn ghost sm">Complete</button></div>
              </div>
              <div class="item">
                <div class="item-top"><span class="item-title">Draft Investor Update</span><span class="item-sub">To Do</span></div>
                <div class="item-actions"><button class="btn ghost sm">Complete</button></div>
              </div>
            </div>
          </div>
          <div style="display:flex; flex-direction:column; gap:16px;">
            <div class="card glass">
              <div class="card-head">
                <h3>Schedule</h3><span class="chip">Next: 2:00 PM</span>
              </div>
              <div class="list">
                <div class="item" style="padding:10px 14px"><div class="item-top"><span class="item-title">Product sync with design</span></div><div class="item-sub">2:00 PM - 3:00 PM</div></div>
              </div>
            </div>
            <div class="card glass">
              <div class="card-head">
                <h3>Active Background Agents</h3>
                <span class="chip" style="color:var(--green)">2 Running</span>
              </div>
              <div class="list">
                <div class="item" style="padding:10px 14px">
                  <div class="item-top">
                    <span class="item-title">Job Applier Agent</span>
                    <span class="item-sub">Applying to "Lead Engineer"</span>
                  </div>
                  <div class="progress-bar-wrap" style="height:4px; background:rgba(255,255,255,0.1); border-radius:2px; margin-top:6px;">
                    <div class="progress-bar-fill" style="width:65%; height:100%; background:var(--grad);"></div>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </div>
      </section>

      <!-- ===== BRAIN ===== -->
      <section class="view" id="view-brain">
        <div class="card glass">
          <div class="card-head">
            <h3>Knowledge Graph & My Tone</h3>
            <span class="chip">Active</span>
          </div>
          <div class="list" id="brain-list">
            <div class="item">
              <div class="item-top"><span class="item-title">Tone Profile: Professional/Technical</span></div>
              <div class="item-body">You prefer concise, technical communication without fluff.</div>
            </div>
            <div class="item">
              <div class="item-top"><span class="item-title">Idea: V2 Architecture</span></div>
              <div class="item-body">Migrate the backend to use full async generators for lower latency.</div>
            </div>
          </div>
        </div>
      </section>

      <!-- ===== SYSTEM ===== -->
      <section class="view" id="view-system">
        <div class="grid-2">
          <div class="card glass">
            <div class="card-head">
              <h3>Human-in-the-Loop Requests</h3>
              <span class="chip" id="hitl-chip">0 Pending</span>
            </div>
            <div class="list" id="hitl-list">
              <div class="empty">No pending requests. AI is operating autonomously.</div>
            </div>
          </div>
          <div class="card glass">
            <div class="card-head">
              <h3>Live Console</h3>
            </div>
            <div class="console" id="logs-container" style="background:#000; padding:12px; border-radius:8px; font-family:var(--font-mono); font-size:12px; color:#aaa; height:300px; overflow-y:auto;">
              <div>[SYSTEM] Autonerve kernel booted successfully.</div>
            </div>
          </div>
        </div>
      </section>
'''

# Safe replacement
pattern = re.compile(r'<main class=\"main\">.*?</main>', re.DOTALL)
html = pattern.sub(f'<main class="main">\n{new_main_content}\n    </main>', html)

with open('web/app.html', 'w', encoding='utf-8') as f:
    f.write(html)

print("Main content restored successfully.")
