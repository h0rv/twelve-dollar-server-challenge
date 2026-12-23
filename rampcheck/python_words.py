"""More words for CHANGES in arm.py: less Python per request. Each old text occurs once in the v5 server.py, also after
the other words here and after gc, wait and rings. `later` needs goroutines.patch in the build."""

PYTHON_WORDS = {
    # The token's HMAC from two SHA-256 states that already hold the key.
    "mac": [
        ("import hmac\n", "import hashlib\nimport hmac\n"),
        (
            "class User(NamedTuple):\n",
            "KEY = (hashlib.sha256(SECRET).digest() if len(SECRET) > 64 else SECRET).ljust(64, b\"\\0\")\n"
            "INNER = hashlib.sha256(bytes(byte ^ 0x36 for byte in KEY))\n"
            "OUTER = hashlib.sha256(bytes(byte ^ 0x5C for byte in KEY))\n"
            "\n\n"
            "def sign(text: bytes) -> bytes:\n"
            '    """HMAC-SHA256 of the text. hmac.digest looks up the algorithm and hashes the key again on every call."""\n'
            "    inner, outer = INNER.copy(), OUTER.copy()\n"
            "    inner.update(text)\n"
            "    outer.update(inner.digest())\n"
            "    return outer.digest()\n"
            "\n\n"
            "class User(NamedTuple):\n",
        ),
        ("        digest = hmac.digest(SECRET, ", "        digest = sign("),
        (', "sha256")\n        if not hmac.', ")\n        if not hmac."),
    ],
    # The C scanner alone parses JSON that has no space around it. Anything else goes through decode as before.
    "scan": [
        (
            "parse_json = json.JSONDecoder(parse_constant=reject_constant).decode\n",
            "DECODER = json.JSONDecoder(parse_constant=reject_constant)\n"
            "\n\n"
            "def parse_json(text: str) -> object:\n"
            "    # decode also runs two regular expressions for the space around the document, which clients rarely send.\n"
            "    try:\n"
            "        value, end = DECODER.scan_once(text, 0)\n"
            "    except StopIteration:\n"
            "        return DECODER.decode(text)\n"
            "    return value if end == len(text) else DECODER.decode(text)\n",
        ),
    ],
    # Sign the token's own bytes instead of splitting and joining them, and compare the expiry once.
    "token": [
        ("import math\n", ""),
        ("import resource\n", "import resource\nimport sys\n"),
        (
            'STANDARD_HEADER = b"eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9"  # {"alg":"HS256","typ":"JWT"}\n',
            'STANDARD_HEADER = b"eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9."  # {"alg":"HS256","typ":"JWT"}\n',
        ),
        ('        header, claims, signature = auth[7:].split(b".")\n', '        signed, _, signature = auth[7:].rpartition(b".")\n'),
        ('header + b"." + claims', "signed"),
        (
            "        if header != STANDARD_HEADER:\n",
            "        if signed.startswith(STANDARD_HEADER):\n"
            "            claims = signed[len(STANDARD_HEADER) :]\n"
            "        else:\n"
            '            header, claims = signed.split(b".")\n',
        ),
        (
            "        if (\n"
            "            not isinstance(exp, (int, float))\n"
            "            or not math.isfinite(exp)\n"
            "            or exp <= time.time()\n"
            "        ):\n",
            "        # NaN, infinity and integers above every float fail this comparison too.\n"
            "        if not isinstance(exp, (int, float)) or not time.time() < exp <= sys.float_info.max:\n",
        ),
    ],
    # A post number in its usual form needs no second function call.
    "digits": [
        (
            "                    if (post := post_id(key)) is not None:\n",
            "                    post = int(key) or None if key.isdigit() and len(key) <= 16 else post_id(key)\n"
            "                    if post is not None:\n",
        ),
    ],
    # Queued writes are replies that the batch gives later. Only the batch has a task, not each write in it.
    "later": [
        (
            "    done: t.Event\n"
            "    commands: list[NewPost | Like] = field(default_factory=list)\n"
            "    replies: list[Reply] = field(default_factory=list)\n",
            "    waiting: list[go.Later] = field(default_factory=list)\n"
            "    commands: list[NewPost | Like] = field(default_factory=list)\n"
            "    replies: list[Reply] = field(default_factory=list)\n",
        ),
        (
            "    async def submit(self, command: NewPost | Like) -> Reply:\n",
            "    def submit(self, command: NewPost | Like) -> Reply | go.Later:\n",
        ),
        (
            "            self.pending = batch = Batch(t.Event())\n"
            "        slot = len(batch.commands)\n"
            "        batch.commands.append(command)\n"
            "        self.queued_writes += 1\n"
            "        if slot == 0:\n"
            "            try:\n"
            "                await t.sleep(WRITE_WINDOW)\n"
            "                while not self.writing.acquire(blocking=False):\n"
            "                    await t.sleep(0.001)\n"
            "                try:\n"
            "                    batch.commit(self.db)\n"
            "                finally:\n"
            "                    self.writing.release()\n"
            "                self.unsaved += len(batch.commands)\n"
            "                if self.unsaved >= CHECKPOINT_WRITES:\n"
            "                    self.unsaved = 0\n"
            "                    self.wake.set()\n"
            "            finally:\n"
            "                self.queued_writes -= len(batch.commands)\n"
            "                if self.pending is batch:\n"
            "                    self.pending = None\n"
            "                batch.done.set()\n"
            "        else:\n"
            "            await batch.done.wait()\n"
            "        if not batch.replies:\n"
            '            return error(INTERNAL, "internal server error")\n'
            "        return batch.replies[slot]\n"
            "\n"
            "    async def write(self, command: NewPost | Like) -> Reply:\n"
            "        try:\n"
            "            return await self.submit(command)\n"
            "        except btreedb.Error, UnicodeError:\n"
            '            return error(INTERNAL, "internal server error")\n',
            "            self.pending = batch = Batch()\n"
            "            t.spawn.without_tracking(self.flush(batch))\n"
            "        reply = go.Later()\n"
            "        batch.commands.append(command)\n"
            "        batch.waiting.append(reply)\n"
            "        self.queued_writes += 1\n"
            "        return reply\n"
            "\n"
            "    async def flush(self, batch: Batch) -> None:\n"
            "        try:\n"
            "            await t.sleep(WRITE_WINDOW)\n"
            "            while not self.writing.acquire(blocking=False):\n"
            "                await t.sleep(0.001)\n"
            "            try:\n"
            "                batch.commit(self.db)\n"
            "            finally:\n"
            "                self.writing.release()\n"
            "            self.unsaved += len(batch.commands)\n"
            "            if self.unsaved >= CHECKPOINT_WRITES:\n"
            "                self.unsaved = 0\n"
            "                self.wake.set()\n"
            "        except btreedb.Error, UnicodeError:\n"
            "            pass  # the batch has no replies, so each request gets an error\n"
            "        finally:\n"
            "            self.queued_writes -= len(batch.commands)\n"
            "            if self.pending is batch:\n"
            "                self.pending = None\n"
            '            replies = batch.replies or [error(INTERNAL, "internal server error")] * len(batch.waiting)\n'
            "            for waiting, reply in zip(batch.waiting, replies, strict=True):\n"
            "                waiting.set(reply)\n",
        ),
        ("return self.write(result) if isinstance", "return self.submit(result) if isinstance"),
    ],
    # A create binds its time and builds its reply here. RETURNING goes through a temporary table inside SQLite.
    "noreturning": [
        (
            'CREATE = """INSERT INTO posts(user_id,body) VALUES(?,?) RETURNING\n'
            "    json_object('post',json_object('id',id,'body',body,'created_at',created_at,\n"
            "                'author',?,'like_count',0))\"\"\"\n",
            'CREATE = "INSERT INTO posts(user_id,body,created_at) VALUES(?,?,?)"\n'
            "quote = json.JSONEncoder(ensure_ascii=False).encode\n",
        ),
        (
            "def write(db: btreedb.Connection, command: NewPost | Like) -> Reply:\n",
            "def timestamp() -> str:\n"
            '    """The time now in the format of the schema\'s own default."""\n'
            "    seconds, rest = divmod(time.time_ns() // 1_000_000, 1000)\n"
            '    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(seconds)) + f".{rest:03d}Z"\n'
            "\n\n"
            "def write(db: btreedb.Connection, command: NewPost | Like, now: str) -> Reply:\n",
        ),
        (
            "        (row,) = db.execute(CREATE, (user.uid, body, user.name))\n"
            "        return CREATED, row[0]\n",
            "        # Encoded before the insert, so text that is not valid UTF-8 never leaves a post behind.\n"
            "        rest = (\n"
            "            f'\"body\":{quote(body)},\"created_at\":\"{now}\",'\n"
            "            f'\"author\":{quote(user.name)},\"like_count\":0}}}}'\n"
            "        ).encode()\n"
            "        db.execute(CREATE, (user.uid, body, now))\n"
            '        ((post,),) = db.execute("SELECT last_insert_rowid()")\n'
            "        return CREATED, b'{\"post\":{\"id\":%d,%s' % (post, rest)\n",
        ),
        (
            "        staged: list[Reply] = []\n",
            "        staged: list[Reply] = []\n"
            "        now = timestamp()\n",
        ),
        ("staged.append(write(db, command))", "staged.append(write(db, command, now))"),
    ],
}
PYTHON_WORDS["python"] = [change for word in ("mac", "scan", "token", "digits") for change in PYTHON_WORDS[word]]
