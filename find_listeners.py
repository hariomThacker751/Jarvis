import json
lines = open('web/app.js', encoding='utf-8').readlines()
errs = []
for i, l in enumerate(lines):
    if 'addEventListener(' in l:
        errs.append(f'{i+1}: {l.strip()}')
with open('listeners.txt', 'w', encoding='utf-8') as f:
    f.write('\n'.join(errs))
