"""Show exactly what is in the DB for the demo row and its neighbours."""
import pymysql

conn = pymysql.connect(host="127.0.0.1", port=3307, user="root", password="",
                       database="afs2", charset="utf8mb4")
cur = conn.cursor()

print("=== row 17609 (the one in question) ===")
cur.execute("""SELECT StaffID, StaffNo, StaffName, DepartmentID, StaffType, IsResign,
                      CreationTime, HEX(StaffName) AS name_hex
               FROM t_staff WHERE StaffID = 17609""")
row = cur.fetchone()
if row:
    cols = [d[0] for d in cur.description]
    for c, v in zip(cols, row):
        print(f"  {c:14s} = {v!r}")
else:
    print("  (not present)")

print("\n=== real AFS rows around it (for comparison) ===")
cur.execute("""SELECT StaffID, StaffNo, StaffName, HEX(StaffName) AS name_hex
               FROM t_staff ORDER BY StaffID DESC LIMIT 5""")
for r in cur.fetchall():
    print(f"  {r[0]:8d}  {r[1]:12s}  {r[2]}   hex={r[3]}")

print("\n=== totals ===")
cur.execute("SELECT COUNT(*) FROM t_staff")
print("  t_staff rows      :", cur.fetchone()[0])
cur.execute("SELECT COUNT(*) FROM t_staff WHERE StaffNo LIKE 'LOCAL-%'")
print("  LOCAL-* rows      :", cur.fetchone()[0])
cur.execute("SELECT COUNT(*) FROM t_staffface")
print("  t_staffface rows  :", cur.fetchone()[0])
cur.execute("SELECT COUNT(*), COUNT(DISTINCT StaffID) FROM face_embedding")
print("  face_embedding    :", cur.fetchone())
cur.execute("SELECT Source, COUNT(*) FROM face_embedding GROUP BY Source")
print("  by source         :", cur.fetchall())

conn.close()
