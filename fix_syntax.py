with open('web/app.js', 'r', encoding='utf-8') as f:
    js = f.read()

# Fix the rogue backslashes before backticks
js = js.replace('\\`', '`')
js = js.replace('\\${', '${')

with open('web/app.js', 'w', encoding='utf-8') as f:
    f.write(js)
