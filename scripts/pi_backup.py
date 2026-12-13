import sqlite3

src = sqlite3.connect("/home/user/sakinah/data/sakinah.db")
dst = sqlite3.connect("/tmp/sakinah-live.db")
src.backup(dst)
dst.close()
src.close()
print("snapshot ok")
