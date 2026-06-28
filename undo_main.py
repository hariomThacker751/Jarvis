import re

with open('main.py', 'r', encoding='utf-8') as f:
    code = f.read()

pattern = re.compile(r'\n*=== GENERATIVE UI WIDGETS ===.*?(Otherwise, respond normally\.\n\"\"\")', re.DOTALL)
new_code = pattern.sub('\"\"\"', code)

with open('main.py', 'w', encoding='utf-8') as f:
    f.write(new_code)
