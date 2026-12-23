"""A training run on a copy of the challenge's seed database, to see how much the training data changes the build."""

import os
import shutil
import sys

os.environ.setdefault("JWT_SECRET", "training")
os.environ["SQLITE_PATH"] = path = sys.argv[1]
shutil.copy("/srv/train.db", path)
import server  # noqa: E402

db = server.database()
((posts,),) = db.execute("SELECT max(id) FROM posts")
((users,),) = db.execute("SELECT max(id) FROM users")
for step in range(400):
    for _ in range(75):
        db.feed()
    for k in range(8):
        db.post(posts - (step * 37 + k * 101) % 5000)
    batch = server.Batch(None)
    for k in range(4):
        user = server.User((step * 13 + k) % users + 1, "user")
        batch.commands.append(server.NewPost(user, f"training post {step} {k}"))
        batch.commands.append(server.Like(user.uid, posts - (step + k * 17) % 300))
    batch.commit(db)
    if step % 100 == 99:
        db.execute("PRAGMA wal_checkpoint(PASSIVE)")
db.close()
