import re

with open('web/app.js', 'r', encoding='utf-8') as f:
    js = f.read()

# 1. Protect forEach listeners
js = js.replace(
    '["#quick-job-form", "#job-form"].forEach((s) => $(s).addEventListener("submit", (e) => { e.preventDefault(); submitJob(e.target); }));',
    '["#quick-job-form", "#job-form"].forEach((s) => { const el=$(s); if(el) el.addEventListener("submit", (e) => { e.preventDefault(); submitJob(e.target); }); });'
)
js = js.replace(
    '["#quick-social-form", "#social-form"].forEach((s) => $(s).addEventListener("submit", (e) => { e.preventDefault(); submitSocial(e.target); }));',
    '["#quick-social-form", "#social-form"].forEach((s) => { const el=$(s); if(el) el.addEventListener("submit", (e) => { e.preventDefault(); submitSocial(e.target); }); });'
)

# 2. Protect specific direct $(...) event listeners
selectors = [
    '#refresh-btn', '#clear-logs', '#parse-form', '#tone-form', '#clear-tone', '#ghostwriter-form', 
    '#image-form', '#cal-prev', '#cal-next', '#task-cmd-form', '#replan-btn', '#idea-form', 
    '#browser-form', '#browser-clear-recents'
]

for s in selectors:
    # Use standard string replace because there is no complicated spacing (they all match exactly)
    js = js.replace(f'$("{s}").addEventListener', f'if ($("{s}")) $("{s}").addEventListener')

# 3. Handle list drag and drop events (list.addEventListener)
# Because "list" is queried right before:
# const list = $("#today-todo"); ...
js = js.replace('list.addEventListener', 'if (list) list.addEventListener')

with open('web/app.js', 'w', encoding='utf-8') as f:
    f.write(js)
