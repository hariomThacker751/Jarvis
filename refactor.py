import re

with open('web/app.html', 'r', encoding='utf-8') as f:
    html = f.read()

# 1. Update Navigation
nav_regex = re.compile(r'<button class=\"nav-item active\" data-view=\"dashboard\">.*?</nav>', re.DOTALL)
new_nav = '''<button class=\"nav-item active\" data-view=\"assistant\">
          <svg viewBox=\"0 0 24 24\" class=\"ic\"><path d=\"M20 2H4c-1.1 0-2 .9-2 2v18l4-4h14c1.1 0 2-.9 2-2V4c0-1.1-.9-2-2 2zm0 14H6l-2 2V4h16v12z\"/></svg>
          <span>Chat</span>
        </button>
        <button class=\"nav-item\" data-view=\"dashboard\">
          <svg viewBox=\"0 0 24 24\" class=\"ic\"><path d=\"M3 13h8V3H3v10zm0 8h8v-6H3v6zm10 0h8V11h-8v10zm0-18v6h8V3h-8z\"/></svg>
          <span>Dashboard</span>
        </button>
        <button class=\"nav-item\" data-view=\"brain\">
          <svg viewBox=\"0 0 24 24\" class=\"ic\"><path d=\"M12 3a9 9 0 0 0-9 9v7c0 1.1.9 2 2 2h4v-8H5v-1a7 7 0 0 1 14 0v1h-4v8h4c1.1 0 2-.9 2-2v-7a9 9 0 0 0-9-9z\"/></svg>
          <span>Brain</span>
        </button>
        <button class=\"nav-item\" data-view=\"system\">
          <svg viewBox=\"0 0 24 24\" class=\"ic\"><path d=\"M20 4H4a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2V6a2 2 0 0 0-2-2zM8 16l-4-4 4-4 1.4 1.4L6.8 12l2.6 2.6L8 16zm8 0-1.4-1.4 2.6-2.6-2.6-2.6L16 8l4 4-4 4z\"/></svg>
          <span>System</span>
          <span class=\"badge\" id=\"hitl-badge\" hidden>0</span>
        </button>
      </nav>'''
html = nav_regex.sub(new_nav, html)

# Function to extract section inner HTML
def get_section(view_id):
    pattern = f'<section class=\"view.*?\" id=\"{view_id}\">(.*?)</section>'
    match = re.search(pattern, html, re.DOTALL)
    if match: return match.group(1).strip()
    return ''

tone_html = get_section('view-tone')
ideas_html = get_section('view-ideas')
hitl_html = get_section('view-hitl')
logs_html = get_section('view-logs')

# Remove deleted sections completely
sections_to_delete = ['view-jobs', 'view-browser', 'view-socials', 'view-smartinput', 'view-tone', 'view-ideas', 'view-hitl', 'view-logs']
for s in sections_to_delete:
    html = re.sub(f'<section class=\"view.*?\" id=\"{s}\">.*?</section>', '', html, flags=re.DOTALL)

# Add Brain and System views
brain_view = f'''
      <!-- ===== BRAIN ===== -->
      <section class=\"view\" id=\"view-brain\">
        {tone_html}
        {ideas_html}
      </section>
'''
system_view = f'''
      <!-- ===== SYSTEM ===== -->
      <section class=\"view\" id=\"view-system\">
        {hitl_html}
        {logs_html}
      </section>
'''

# We also need to remove 'active' from view-dashboard
html = html.replace('<section class=\"view active\" id=\"view-dashboard\">', '<section class=\"view\" id=\"view-dashboard\">')

# Insert Brain and System before Assistant
html = html.replace('<section class=\"view\" id=\"view-assistant\">', brain_view + system_view + '\n      <!-- ===== ASSISTANT ===== -->\n      <section class=\"view active\" id=\"view-assistant\">')

with open('web/app.html', 'w', encoding='utf-8') as f:
    f.write(html)
print('Done!')
