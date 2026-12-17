"""Local memory coordination. The event loop owns call state and invalidation."""
import asyncio
from uuid import uuid4

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse

from memory_store import Memory, WARNING


class Service:
    def __init__(self, pool, directory):
        self.pool = pool
        self.db = Memory(directory)
        self.pending = 0
        self.saved = 0
        self.failures = 0
        self.warning = ""
        self.tasks = set()

    def spawn(self, coroutine):
        task = asyncio.create_task(coroutine)
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)

    def warn(self):
        self.failures += 1
        self.warning = WARNING

    async def open(self, call):
        call.memory_id = uuid4().hex
        try:
            async with self.db.lock:
                call.notes, call.subjects = await self.db.run("open")
        except Exception:
            self.warn()

    def submit(self, call):
        if call.notes is None or call.audio is None or not call.committed:
            return
        if call.command and call.command[0] == "FORGET":
            return
        # The model can look up an old value before responding to a correction.
        # Never recycle retrieved assistant answers as source material.
        lookup = call.command is not None
        job = (self.db.epoch, call.memory_id, call.key, lookup)
        request = dict(pcm=call.audio, heard="" if lookup else call.heard, subjects=call.subjects)
        self.pool.queues["thinker"].put((job, request))
        call.audio = None
        self.pending += 1

    async def record(self, job, output):
        epoch, session, key, lookup = job
        try:
            if epoch != self.db.epoch:
                return
            if not output:
                raise ValueError("Extraction interrupted")
            async with self.db.lock:
                notes, subjects = await self.db.run("record", session, output, lookup, epoch=epoch)
            if epoch != self.db.epoch:
                return
            self.saved += 1
            call = self.pool.call
            if call and session == call.memory_id and notes:
                call.notes, call.subjects = notes, subjects
        except Exception:
            self.warn()
        finally:
            self.pending -= 1

    def invalidate(self):
        self.db.epoch += 1
        self.pool.epoch.value = self.db.epoch
        call = self.pool.call
        if call and call.notes is not None:
            call.notes, call.subjects = [], []
            call.audio = None
            call.history.clear()
            call.memory_id = uuid4().hex
            self.pool.queues["thinker"].put((call.key, None))

    async def command(self, call, key):
        if not call.command or call.key != key:
            return
        action, query = call.command
        epoch = self.db.epoch
        try:
            if action == "FORGET":
                async with self.db.lock:
                    removed = await self.db.run("forget", query, epoch=epoch)
                    if removed:
                        self.invalidate()
                result = ("I've forgotten that detail." if removed else
                          "I couldn't identify just one memory. Please check the Memory panel.")
            else:
                notes = await self.db.run("recall", query, epoch=epoch)
                if call.key == key and epoch == self.db.epoch:
                    call.notes = notes
                    call.generate(searched=True)
                return
        except Exception:
            self.warn()
            result = "I couldn't access my memory right now."
        if call.key == key:
            from workers import voiced_phrases
            call.receive("phrase", key, next(voiced_phrases([result])))
            call.receive("done", key)


def routes(app, pool):
    service = pool.memory

    @app.post("/memory")
    async def manage(request: Request):
        host = request.headers.get("host")
        if (host not in ("localhost:8765", "127.0.0.1:8765")
                or request.headers.get("origin") != "http://" + host
                or request.headers.get("content-type") != "application/json"):
            raise HTTPException(403)
        if pool.call and pool.call.notes is None:
            raise HTTPException(409, "Memory unavailable during private calls")
        try:
            body = await request.json()
            action = body["action"]
            if action != "list":
                if action not in ("edit", "delete", "erase"):
                    raise ValueError
                if pool.call:
                    raise HTTPException(409, "End the call before changing saved memories")
                async with service.db.lock:
                    await service.db.run("change", action, body.get("id"), body.get("text", ""))
                    service.invalidate()
            items = await service.db.run("items")
            return JSONResponse(items, headers={"Cache-Control": "no-store"})
        except HTTPException:
            raise
        except (ValueError, KeyError, TypeError):
            raise HTTPException(400, "Check the entry. Sensitive or invalid text is blocked.")
        except Exception:
            service.warn()
            raise HTTPException(503, WARNING)
