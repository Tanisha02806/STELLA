import sqlite3, sys

print("Python", sys.version.split()[0], "| SQLite", sqlite3.sqlite_version)
con = sqlite3.connect(":memory:")
try:
    con.execute("CREATE VIRTUAL TABLE t USING fts5(x)")
    con.execute("INSERT INTO t VALUES ('Tee is allergic to peanuts')")
    hit = con.execute("SELECT x FROM t WHERE t MATCH 'peanuts'").fetchall()
    print("FTS5 works:", hit)
except Exception as e:
    print("FTS5 NOT available:", e)
    
try:
    from google import genai
    print("google-genai installed (embeddings possible)")
except Exception as e:
    print("google-genai missing:", e)