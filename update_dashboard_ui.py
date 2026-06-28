import re
with open('web/app.html', 'r', encoding='utf-8') as f:
    html = f.read()

new_dashboard = '''
      <!-- ===== DASHBOARD ===== -->
      <section class="view" id="view-dashboard">
        <!-- Hero -->
        <div class="hero glass animate-fade-up">
          <div class="hero-orb-wrap">
            <div class="orb3d">
              <div class="orb-sphere"></div><div class="orb-ring or1"></div><div class="orb-ring or2"></div><div class="orb-ring or3"></div><div class="orb-glow"></div>
            </div>
          </div>
          <div class="hero-copy">
            <span class="eyebrow">System Status</span>
            <h2>All systems nominal</h2>
            <p>Autonerve OS is running. You have 3 high-priority tasks due today, and your job pipeline applied to 12 roles overnight.</p>
          </div>
        </div>

        <div class="grid-2">
          <!-- Connections -->
          <div class="card glass animate-fade-up delay-1">
            <div class="card-head">
              <h3>Connections & Configuration</h3>
              <span class="chip">System</span>
            </div>
            <div style="display:flex; flex-direction:column; gap:12px;">
              <div class="integ-card">
                <div class="integ-left">
                  <div class="integ-icon" style="color:#10a37f"><svg viewBox="0 0 24 24"><path d="M12 2C6.48 2 2 6.48 2 12s4.48 10 10 10 10-4.48 10-10S17.52 2 12 2zm0 18c-4.41 0-8-3.59-8-8s3.59-8 8-8 8 3.59 8 8-3.59 8-8 8z"/></svg></div>
                  <div class="integ-info"><span class="integ-name">OpenAI API</span><span class="integ-status" style="color:var(--green)">Connected • GPT-4o</span></div>
                </div>
                <label class="switch"><input type="checkbox" checked><span class="slider"></span></label>
              </div>
              <div class="integ-card">
                <div class="integ-left">
                  <div class="integ-icon" style="color:#0a66c2"><svg viewBox="0 0 24 24"><path d="M19 3a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h14m-.5 15.5v-5.3a3.26 3.26 0 0 0-3.16-3.8c-1.09 0-1.98.55-2.33 1.35v-1.1h-2.79v8.85h2.79v-4.93c0-.77.62-1.4 1.39-1.4a1.4 1.4 0 0 1 1.4 1.4v4.93h2.7zM5.34 8.18h2.82v8.83H5.34V8.18M6.86 6.1c.96 0 1.59-.64 1.59-1.44 0-.81-.62-1.43-1.57-1.43-.95 0-1.59.61-1.59 1.43 0 .8.62 1.44 1.57 1.44z"/></svg></div>
                  <div class="integ-info"><span class="integ-name">LinkedIn Automation</span><span class="integ-status" style="color:var(--green)">Session Active</span></div>
                </div>
                <label class="switch"><input type="checkbox" checked><span class="slider"></span></label>
              </div>
              <div class="integ-card">
                <div class="integ-left">
                  <div class="integ-icon" style="color:#ff6b81"><svg viewBox="0 0 24 24"><path d="M16 11c1.66 0 2.99-1.34 2.99-3S17.66 5 16 5c-1.66 0-3 1.34-3 3s1.34 3 3 3zm-8 0c1.66 0 2.99-1.34 2.99-3S9.66 5 8 5C6.34 5 5 6.34 5 8s1.34 3 3 3zm0 2c-2.33 0-7 1.17-7 3.5V19h14v-2.5c0-2.33-4.67-3.5-7-3.5zm8 0c-.29 0-.62.02-.97.05 1.16.84 1.97 1.97 1.97 3.45V19h6v-2.5c0-2.33-4.67-3.5-7-3.5z"/></svg></div>
                  <div class="integ-info"><span class="integ-name">n8n Webhook</span><span class="integ-status" style="color:var(--amber)">Awaiting HITL Trigger</span></div>
                </div>
                <label class="switch"><input type="checkbox" checked><span class="slider"></span></label>
              </div>
            </div>
          </div>

          <!-- Deadlines -->
          <div class="card glass animate-fade-up delay-2">
            <div class="card-head">
              <h3>Deadlines & Planner</h3>
              <span class="chip" style="color:var(--red)">1 Urgent</span>
            </div>
            <div class="timeline">
              <div class="tl-item">
                <div class="tl-dot urgent"></div>
                <div class="item-title" style="color:var(--red)">Today, 2:00 PM</div>
                <div class="item-sub">Submit YC Application draft</div>
              </div>
              <div class="tl-item">
                <div class="tl-dot"></div>
                <div class="item-title">Tomorrow, 10:00 AM</div>
                <div class="item-sub">Review AI Web Scraper logs</div>
              </div>
              <div class="tl-item">
                <div class="tl-dot done"></div>
                <div class="item-title" style="color:var(--ink-mute); text-decoration:line-through;">Yesterday</div>
                <div class="item-sub" style="color:var(--ink-mute);">Server deployment</div>
              </div>
            </div>
          </div>
        </div>

        <!-- Today's Focus -->
        <div class="card glass animate-fade-up delay-3" style="margin-top:16px;">
          <div class="card-head">
            <h3>Today's Focus (Kanban)</h3>
            <span class="chip">3 Active</span>
          </div>
          <div class="grid-2">
            <div class="list" style="background:rgba(0,0,0,0.2); padding:16px; border-radius:12px; border:1px solid var(--stroke);">
              <h4 style="margin:0 0 12px; font-size:13px; color:var(--ink-mute); text-transform:uppercase; letter-spacing:1px;">In Progress</h4>
              <div class="item">
                <div class="item-top"><span class="item-title">Review Model Architecture</span></div>
                <div class="item-body">Review the recent changes to the ResNet implementation.</div>
                <div class="item-actions"><button class="btn ghost sm">Complete</button></div>
              </div>
            </div>
            <div class="list" style="background:rgba(0,0,0,0.2); padding:16px; border-radius:12px; border:1px solid var(--stroke);">
              <h4 style="margin:0 0 12px; font-size:13px; color:var(--ink-mute); text-transform:uppercase; letter-spacing:1px;">To Do</h4>
              <div class="item">
                <div class="item-top"><span class="item-title">Draft Investor Update</span></div>
                <div class="item-actions"><button class="btn ghost sm">Delegate to AI</button></div>
              </div>
            </div>
          </div>
        </div>
      </section>
'''
pattern = re.compile(r'<section class=\"view\" id=\"view-dashboard\">.*?</section>', re.DOTALL)
html = pattern.sub(new_dashboard.strip(), html)

with open('web/app.html', 'w', encoding='utf-8') as f:
    f.write(html)
