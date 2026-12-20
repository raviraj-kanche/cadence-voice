"""Local memory coordination. The event loop owns call state and invalidation."""
import asyncio
import json
from src.cadence import native_access
from uuid import uuid4
from src.cadence import features

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse

from src.cadence.memory.memory_store import Memory, WARNING


class Service:
    def __init__(self, pool, directory):
        self.pool = pool
        self.db = Memory(directory)
        self.pending = 0
        self.processed = self.saved = self.skipped = 0
        self.title_revision = 0
        self.last_result = ""
        self.failures = 0
        self._warnings = {}
        self.last_failure = ""
        self.tasks = set()
        self.titling = False

    @property
    def warning(self):
        return next(reversed(self._warnings.values()), "")

    @property
    def status(self):
        return "Saving…" if self.pending else self.last_result

    def spawn(self, coroutine):
        task = asyncio.create_task(coroutine)
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)

    def warn(self, operation, error):
        # Keep diagnostics free of model output, personal notes and SQL values.
        self.failures += 1
        if operation in ("open", "record"):
            self.last_result = "Failed"
        self.last_failure = f"{operation}/{type(error).__name__}"
        message = {
            "open": "Saved memory is unavailable for this call. Try a new call.",
            "record": "One turn could not be saved. Check Memory for missing details.",
            "lookup": "Memory search failed. Please try again.",
            "forget": "A memory could not be removed. Check Memory before retrying.",
            "list": "Could not load memories. Refresh the Memory tab.",
            "title": "Titles are unavailable. Saved summaries are still accessible.",
        }.get(operation, "Memory change failed. Check the Memory tab.")
        if operation == "record" and isinstance(error, json.JSONDecodeError):
            message = "One turn could not be summarized. Check Memory for missing details."
        self._warnings.pop(operation, None)
        self._warnings[operation] = message

    def recovered(self, operation):
        self._warnings.pop(operation, None)

    async def open(self, call):
        call.memory_id = uuid4().hex
        call.memory_sessions.add(call.memory_id)
        try:
            async with self.db.lock:
                call.notes, call.subjects = await self.db.run("open", "", tuple(call.memory_sessions))
            self.recovered("open")
        except Exception as exc:
            self.warn("open", exc)

    def submit(self, call):
        if call.notes is None or call.audio is None or not call.committed:
            return
        if call.command and call.command[0] == "FORGET":
            return
        # The model can look up an old value before responding to a correction.
        # Never recycle retrieved assistant answers as source material.
        lookup = call.command is not None
        job = (self.db.epoch, call.memory_id, call.key, lookup)
        request = dict(pcm=call.audio, subjects=call.subjects)
        self.pool.queues["thinker"].put((job, request))
        call.audio = None
        self.pending += 1

    async def title_when_idle(self):
        # At most one short text job. New calls and edits always win.
        if not features.TITLES or self.titling or self.pool.call or self.pending:
            return
        self.titling = True
        epoch = self.db.epoch
        try:
            row = await self.db.run("next_title", epoch=epoch)
            if row and not self.pool.call and not self.pending and epoch == self.db.epoch:
                ident, updated, text = row
                self.pool.queues["thinker"].put(((epoch, "title", ident, updated), {"title": text}))
                return
        except Exception as exc:
            self.warn("title", exc)
        self.titling = False

    async def finish_title(self, job, output):
        epoch, _, ident, updated = job
        try:
            async with self.db.lock:
                if epoch == self.db.epoch and not self.pool.call:
                    if await self.db.run("save_title", ident, updated, output, epoch=epoch):
                        self.title_revision += 1
                    self.recovered("title")
        except Exception as exc:
            self.warn("title", exc)
            return
        finally:
            self.titling = False
        await self.title_when_idle()

    async def record(self, job, output):
        if job[1] == "title":
            await self.finish_title(job, output)
            return
        epoch, session, key, lookup = job
        try:
            if epoch != self.db.epoch:
                self.skipped += 1
                self.last_result = "Skipped"
                return
            if not output:
                raise ValueError("Extraction interrupted")
            async with self.db.lock:
                result = await self.db.run("record", session, output, lookup, epoch=epoch)
                if result is None or not (result.facts or result.summary or result.pending or result.reinforced):
                    self.skipped += 1
                    self.last_result = "Skipped"
                    return
                self.recovered("record")
                self.saved += 1
                detail = "facts" if result.facts > 1 else "fact"
                if not result.facts:
                    detail = "summary"
                elif result.summary:
                    detail += " and summary"
                self.last_result = "Saved · " + detail + (" · some details skipped" if result.rejected else "")
                if result.pending:
                    self.last_result = ("Saved · " if result.facts else "") + "Needs review"
                elif result.reinforced and not result.facts:
                    self.last_result = "Reinforced"
                # A new normal call may have opened before the prior write
                # finished. Refresh it too, but never touch private calls.
                call = self.pool.call
                if call and call.notes is not None and epoch == self.db.epoch:
                    try:
                        query = result.query if call.memory_id == session else ""
                        call.notes, call.subjects = await self.db.run("open", query, tuple(call.memory_sessions))
                        self.recovered("lookup")
                    except Exception as exc:
                        self.warn("lookup", exc)
        except Exception as exc:
            self.warn("record", exc)
        finally:
            self.processed += 1
            self.pending -= 1
            await self.title_when_idle()

    def invalidate(self):
        self.last_result = ""
        self.db.epoch += 1
        self.pool.epoch.value = self.db.epoch
        call = self.pool.call
        if call and call.notes is not None:
            call.notes, call.subjects = [], []
            call.audio = None
            call.history.clear()
            call.memory_id = uuid4().hex
            call.memory_sessions.add(call.memory_id)
            self.pool.queues["thinker"].put((call.key, None))

    async def command(self, call, key):
        if not call.command or call.key != key:
            return
        action, query, *period = call.command
        epoch = self.db.epoch
        try:
            if action == "FORGET":
                async with self.db.lock:
                    removed = await self.db.run("forget", query, epoch=epoch)
                    self.recovered("forget")
                    if removed:
                        self.invalidate()
                result = ("I've forgotten that detail." if removed else
                          "I couldn't identify just one memory. Please check the Memory panel.")
            else:
                async with self.db.lock:
                    result = await self.db.run("lookup", query, tuple(call.memory_sessions),
                                               period[0] if period else "", None, tuple(call.notes), epoch=epoch)
                if epoch != self.db.epoch or call.key != key:
                    return
                if getattr(self.pool, "testing", False):
                    print("Test lookup", result["period"], result["quality"], len(result["notes"]), flush=True)
                self.recovered("lookup")
                if call.key == key and epoch == self.db.epoch:
                    call.generate(searched=True, lookup_result=result)
                return
        except Exception as exc:
            self.warn(action.lower(), exc)
            result = "I couldn't access my memory right now."
        if call.key == key:
            from src.cadence.workers import voiced_phrases
            call.receive("phrase", key, next(voiced_phrases([result])))
            call.receive("done", key)


def routes(app, pool):
    service = pool.memory

    @app.post("/memory")
    async def manage(request: Request):
        if (not (native_access.browser(request.headers) or
                 native_access.native(request.headers, getattr(pool, "native_key", None)))
                or request.headers.get("content-type") != "application/json"):
            raise HTTPException(403)
        if pool.call and pool.call.notes is None:
            raise HTTPException(409, "Memory unavailable during private calls")
        action = "list"
        try:
            body = await request.json()
            action = body["action"]
            if action == "review":
                pairs = await service.db.run("suggestions")
                service.recovered(action)
                return JSONResponse(pairs, headers={"Cache-Control": "no-store"})
            if action != "list":
                if action not in ("edit", "delete", "erase", "confirm", "dismiss_candidate", "pin", "unpin", "keep", "dismiss", "merge"):
                    raise ValueError
                if pool.call:
                    raise HTTPException(409, "End the call before changing saved memories")
                if service.pending:
                    raise HTTPException(409, "Wait for memory to finish saving before editing")
                async with service.db.lock:
                    if action in ("merge", "keep", "dismiss"):
                        await service.db.run("review", action, body.get("pair"), body.get("text", ""))
                    else:
                        await service.db.run("change", action, body.get("id"), body.get("text", ""))
                    if action not in ("keep", "dismiss"):
                        service.invalidate()
                service.recovered(action)
            action = "list"
            items = await service.db.run("items", True)
            service.recovered(action)
            if features.TITLES and not pool.call:
                service.spawn(service.title_when_idle())
            return JSONResponse(items, headers={"Cache-Control": "no-store"})
        except HTTPException:
            raise
        except (ValueError, KeyError, TypeError):
            raise HTTPException(400, "Check the entry. Sensitive or invalid text is blocked.")
        except Exception as exc:
            service.warn(action, exc)
            raise HTTPException(503, WARNING)
