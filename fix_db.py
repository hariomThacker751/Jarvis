import sqlite3
import json
conn = sqlite3.connect('c:/Users/divya/OneDrive/Desktop/MYp/data/agent.db')
cursor = conn.cursor()
cursor.execute("SELECT value FROM settings WHERE key='jarvis_voice_preferences'")
row = cursor.fetchone()
if row:
    data = json.loads(row[0])
    if data.get("model") == "meera:v1":
        data["model"] = "bulbul:v3"
        cursor.execute("UPDATE settings SET value=? WHERE key='jarvis_voice_preferences'", (json.dumps(data),))
        conn.commit()
        print("Updated successfully")
    else:
        print("Already fixed")
else:
    print("Row not found")
conn.close()
