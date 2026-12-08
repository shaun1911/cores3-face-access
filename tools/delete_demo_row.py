"""Delete the LOCAL-DEMO demo row and its embeddings, then verify counts."""
import pymysql

conn = pymysql.connect(host="127.0.0.1", port=3307, user="root", password="",
                       database="afs2", charset="utf8mb4", autocommit=True)
cur = conn.cursor()

cur.execute("SELECT StaffID, StaffNo FROM t_staff WHERE StaffNo LIKE 'LOCAL-%'")
rows = cur.fetchall()
print("found demo rows:", rows)

for sid, no in rows:
    cur.execute("DELETE FROM face_embedding WHERE StaffID=%s", (sid,))
    emb = cur.rowcount
    cur.execute("DELETE FROM t_staff WHERE StaffID=%s", (sid,))
    print(f"deleted StaffID={sid} ({no}): {emb} embeddings, {cur.rowcount} staff row")

print("\n=== after ===")
cur.execute("SELECT COUNT(*) FROM t_staff")
print("  t_staff rows   :", cur.fetchone()[0])
cur.execute("SELECT COUNT(*) FROM t_staffface")
print("  t_staffface    :", cur.fetchone()[0])
cur.execute("SELECT COUNT(*), COUNT(DISTINCT StaffID) FROM face_embedding")
n, people = cur.fetchone()
print(f"  face_embedding : {n} templates / {people} people")
cur.execute("SELECT Source, COUNT(*) FROM face_embedding GROUP BY Source")
print("  by source      :", cur.fetchall())
cur.execute("SELECT COUNT(*) FROM t_staff WHERE StaffNo LIKE 'LOCAL-%'")
print("  LOCAL-* rows   :", cur.fetchone()[0])

conn.close()
