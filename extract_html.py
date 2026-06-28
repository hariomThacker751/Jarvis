import json

log_path = r'C:\Users\divya\.gemini\antigravity-cli\brain\88514108-f22b-47ad-9eb4-23c66ef294aa\.system_generated\logs\transcript_full.jsonl'
lines = []
with open(log_path, 'r', encoding='utf-8') as f:
    for line in f:
        try:
            obj = json.loads(line)
            if obj.get('type') == 'PLANNER_RESPONSE':
                for tc in obj.get('tool_calls', []):
                    if tc.get('name') == 'default_api:view_file' and 'app.html' in str(tc.get('arguments', {})):
                        print(f'Called view_file on app.html with args: {tc.get("arguments")}')
            elif obj.get('type') == 'TOOL_RESPONSE':
                for res in obj.get('tool_responses', []):
                    text = res.get('response', '')
                    if 'app.html' in text and '<section class=\"view' in text:
                        lines.append(text)
        except:
            pass

if lines:
    print(f'Found {len(lines)} responses with HTML content')
    with open('restored.txt', 'w', encoding='utf-8') as f:
        for t in lines: f.write(t + '\n\n---\n\n')
else:
    print("Not found in logs")
