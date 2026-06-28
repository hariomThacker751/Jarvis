import re

with open('web/app.html', 'r', encoding='utf-8') as f:
    html = f.read()

new_dashboard = '''
      <!-- ===== DASHBOARD ===== -->
      <section class="view active" id="view-dashboard">
        <!-- Hero: 3D Orb and AI Summary -->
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

        <!-- Split View: Kanban & Active Agents -->
        <div class="grid-2">
          <!-- Left: Today's Focus (Unified Kanban) -->
          <div class="card glass">
            <div class="card-head">
              <h3>Today's Focus</h3>
              <span class="chip">3 Due</span>
            </div>
            <div class="list" id="dashboard-tasks">
              <!-- Example Task -->
              <div class="item">
                <div class="item-top">
                  <span class="item-title">Review Model Architecture</span>
                  <span class="item-sub" style="color:var(--amber)">In Progress</span>
                </div>
                <div class="item-body">Review the recent changes to the ResNet implementation in the backend.</div>
                <div class="item-actions">
                  <button class="btn ghost sm">Complete</button>
                  <button class="btn ghost sm">Delegate</button>
                </div>
              </div>
              <!-- Example Task -->
              <div class="item">
                <div class="item-top">
                  <span class="item-title">Draft Investor Update</span>
                  <span class="item-sub">To Do</span>
                </div>
                <div class="item-actions">
                  <button class="btn ghost sm">Complete</button>
                  <button class="btn ghost sm">Delegate</button>
                </div>
              </div>
            </div>
          </div>

          <!-- Right: Active Agents & Calendar -->
          <div style="display:flex; flex-direction:column; gap:16px;">
            <!-- Calendar Preview -->
            <div class="card glass">
              <div class="card-head">
                <h3>Schedule</h3>
                <span class="chip">Next: 2:00 PM</span>
              </div>
              <div class="list">
                <div class="item" style="padding:10px 14px">
                  <div class="item-top">
                    <span class="item-title">Product sync with design</span>
                  </div>
                  <div class="item-sub">2:00 PM - 3:00 PM</div>
                </div>
              </div>
            </div>

            <!-- Active Agents -->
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
                <div class="item" style="padding:10px 14px">
                  <div class="item-top">
                    <span class="item-title">Web Scraper Agent</span>
                    <span class="item-sub">Scraping Crunchbase</span>
                  </div>
                  <div class="progress-bar-wrap" style="height:4px; background:rgba(255,255,255,0.1); border-radius:2px; margin-top:6px;">
                    <div class="progress-bar-fill" style="width:20%; height:100%; background:var(--cyan);"></div>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </div>
      </section>
'''

# We need to insert this into app.html, replacing the existing view-dashboard
pattern = re.compile(r'<!-- ===== OVERVIEW ===== -->.*?(?=<!-- =====)', re.DOTALL)

# Let's just find the `view-dashboard` section and replace it.
dashboard_regex = re.compile(r'<section class=\"view\" id=\"view-dashboard\">.*?</section>', re.DOTALL)
if dashboard_regex.search(html):
    html = dashboard_regex.sub(new_dashboard.strip(), html)
else:
    # If the regex doesn't match, we can just inject it before Brain
    html = html.replace('<!-- ===== BRAIN ===== -->', new_dashboard + '\n      <!-- ===== BRAIN ===== -->')

with open('web/app.html', 'w', encoding='utf-8') as f:
    f.write(html)
print("Dashboard rebuilt successfully.")
