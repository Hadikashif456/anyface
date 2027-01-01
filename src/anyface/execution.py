from __future__ import annotations

import contextlib
import contextvars
import inspect
import threading
import time
import traceback
from collections.abc import Callable, Coroutine, Iterator
from typing import TYPE_CHECKING, Any

from anyface.errors import well_formed
from anyface.progress import Progress, Reporter, RunCancelled

if TYPE_CHECKING:
    import asyncio

    from anyface.spec import FunctionSpec

DEFAULT_MAX_RUNS = 64
HIDDEN_ERROR = "The function raised an error."


class TooManyRuns(RuntimeError):
    pass


class Execution:
    def __init__(self, spec: FunctionSpec, values: dict[str, Any], report: Reporter | None = None) -> None:
        self.spec = spec
        self.values = values
        self.stop_requested = threading.Event()
        self.progress = Progress(report, self.stop_requested.is_set)
        self.lock = threading.Lock()
        self.loop: asyncio.AbstractEventLoop | None = None
        self.task: asyncio.Task[Any] | None = None

    def stop(self) -> None:
        self.stop_requested.set()
        with self.lock:
            if self.loop is not None and self.task is not None:
                self.loop.call_soon_threadsafe(self.task.cancel)

    def call(self) -> Any:
        result = self.spec.start(self.values, self.progress)
        if inspect.isasyncgen(result) or inspect.isgenerator(result):
            return list(self.drain(result))
        if inspect.isawaitable(result):
            with self.event_loop() as loop:
                return self.wait_for(loop, as_coroutine(result))
        return result

    def iterate(self) -> Iterator[Any]:
        return self.drain(self.spec.start(self.values, self.progress))

    def drain(self, stream: Any) -> Iterator[Any]:
        items = self.drain_async(stream) if inspect.isasyncgen(stream) else iter(stream)
        try:
            for item in items:
                yield item
                if self.stop_requested.is_set():
                    raise RunCancelled("this run was stopped")
        finally:
            if hasattr(items, "close"):
                items.close()

    def drain_async(self, stream: Any) -> Iterator[Any]:
        with self.event_loop() as loop:
            try:
                while True:
                    try:
                        yield self.wait_for(loop, as_coroutine(stream.__anext__()))
                    except StopAsyncIteration:
                        return
            finally:
                with contextlib.suppress(Exception):
                    loop.run_until_complete(stream.aclose())

    def wait_for(self, loop: asyncio.AbstractEventLoop, work: Coroutine[Any, Any, Any]) -> Any:
        import asyncio

        task = loop.create_task(work)
        with self.lock:
            self.task = task
        if self.stop_requested.is_set():
            task.cancel()
        try:
            return loop.run_until_complete(task)
        except asyncio.CancelledError:
            if self.stop_requested.is_set():
                raise RunCancelled("this run was stopped") from None
            raise
        except KeyboardInterrupt:
            if not task.done():
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    loop.run_until_complete(task)
            elif not task.cancelled():
                task.exception()
            raise
        finally:
            with self.lock:
                self.task = None

    @contextlib.contextmanager
    def event_loop(self) -> Iterator[asyncio.AbstractEventLoop]:
        import asyncio

        loop = asyncio.new_event_loop()
        with self.lock:
            self.loop = loop
        try:
            yield loop
        finally:
            with self.lock:
                self.loop = None
            leftover = asyncio.all_tasks(loop)
            for task in leftover:
                task.cancel()
            if leftover:
                loop.run_until_complete(asyncio.gather(*leftover, return_exceptions=True))
            loop.run_until_complete(loop.shutdown_asyncgens())
            loop.run_until_complete(loop.shutdown_default_executor())
            loop.close()


async def as_coroutine(work: Any) -> Any:
    return await work


def in_running_loop() -> bool:
    import sys

    asyncio = sys.modules.get("asyncio")
    if asyncio is None:
        return False
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return False
    return True


def outside_loop(work: Callable[[], Any]) -> Any:
    if not in_running_loop():
        return work()
    outcome: list[Any] = []
    failure: list[BaseException] = []

    def run() -> None:
        try:
            outcome.append(work())
        except BaseException as error:
            failure.append(error)

    thread = threading.Thread(target=contextvars.copy_context().run, args=(run,))
    thread.start()
    thread.join()
    if failure:
        raise failure[0]
    return outcome[0]


class Run:
    def __init__(
        self,
        spec: FunctionSpec,
        values: dict[str, Any],
        on_progress: Reporter | None = None,
        on_item: Callable[[Any], None] | None = None,
        render: Callable[[Any], Any] | None = None,
        cleanup: Callable[[], None] | None = None,
        keep_items: bool = True,
    ) -> None:
        self.spec = spec
        self.values = values
        self.on_progress = on_progress
        self.on_item = on_item
        self.render = render
        self.cleanup = cleanup
        self.keep_items = keep_items
        self.execution = Execution(spec, values, self.report)
        self.started = time.monotonic()
        self.seconds: float | None = None
        self.finished = threading.Event()
        self.state = "running"
        self.result: Any = None
        self.items: list[Any] = []
        self.error: str | None = None
        self.exception: BaseException | None = None
        self.progress: tuple[float, float | None, str] | None = None
        self.callbacks: list[Callable[[Run], None]] = []
        self.lock = threading.Lock()

    @property
    def elapsed(self) -> float:
        return self.seconds if self.seconds is not None else time.monotonic() - self.started

    def report(self, done: float, total: float | None, message: str) -> None:
        self.progress = (done, total, message)
        if self.on_progress is not None:
            self.on_progress(done, total, message)

    def work(self) -> None:
        try:
            result = self.collect() if self.spec.streams else self.execution.call()
            self.settle("done", self.render(result) if self.render is not None else result)
        except RunCancelled:
            self.settle("cancelled", error="The run was stopped.")
        except BaseException as error:
            advice = untyped_text_advice(self.spec, self.execution.values, error)
            message = "\n\n".join(filter(None, [error_message(error), advice]))
            if self.settle("failed", error=message, exception=error):
                traceback.print_exc()

    def collect(self) -> list[Any]:
        with contextlib.closing(self.execution.iterate()) as stream:  # type: ignore[type-var]
            for item in stream:
                if self.keep_items:
                    self.items.append(item)
                if self.on_item is not None:
                    self.on_item(item)
        return self.items

    def settle(
        self, state: str, result: Any = None, error: str | None = None, exception: BaseException | None = None
    ) -> bool:
        with self.lock:
            if self.finished.is_set():
                return False
            self.state, self.result, self.error, self.exception = state, result, error, exception
            self.seconds = time.monotonic() - self.started
            self.finished.set()
            callbacks = list(self.callbacks)
        for callback in callbacks:
            callback(self)
        return True

    def when_finished(self, callback: Callable[[Run], None]) -> None:
        with self.lock:
            if not self.finished.is_set():
                self.callbacks.append(callback)
                return
        callback(self)

    def stop(self) -> None:
        self.execution.stop()
        self.settle("cancelled", error="The run was stopped.")

    def expire(self, seconds: float) -> None:
        self.execution.stop()
        self.settle("timed out", error=f"The function took longer than {seconds:g} seconds, so it was stopped.")


class Runner:
    def __init__(self, timeout: float | None = None, max_runs: int = DEFAULT_MAX_RUNS) -> None:
        self.timeout = timeout
        self.max_runs = max_runs
        self.slots = threading.BoundedSemaphore(max_runs)

    def start(self, run: Run) -> Run:
        if not self.slots.acquire(blocking=False):
            raise TooManyRuns(f"{self.max_runs} runs are already in progress. Try again in a moment.")
        seconds = run.spec.timeout or self.timeout
        timer = threading.Timer(seconds or 0, run.expire, args=(seconds or 0,))
        timer.daemon = True
        context = contextvars.copy_context()

        def work() -> None:
            try:
                context.run(run.work)
            finally:
                self.slots.release()
                if run.cleanup is not None:
                    run.cleanup()

        thread = threading.Thread(target=work, name=f"anyface-{run.spec.name}", daemon=True)
        try:
            thread.start()
        except RuntimeError:
            self.slots.release()
            raise TooManyRuns("this machine can't start another thread. Try again in a moment.") from None
        if seconds:
            timer.start()
            run.when_finished(lambda _: timer.cancel())
        return run


def error_message(error: BaseException) -> str:
    if isinstance(error, SystemExit):
        return f"The function called sys.exit({'' if error.code is None else repr(error.code)})."
    try:
        text = well_formed(str(error))
    except Exception:
        text = ""
    return f"{type(error).__name__}: {text}" if text else type(error).__name__


def untyped_text_advice(spec: FunctionSpec, values: dict[str, Any], error: BaseException) -> str | None:
    if not isinstance(error, TypeError):
        return None
    names = [param.name for param in spec.params if param.got_untyped_text(values.get(param.name))]
    if not names:
        return None
    return (
        f"{' and '.join(names)} arrived as text, because the function has no precise type hint for "
        f"{'it' if len(names) == 1 else 'them'}. For numbers, add one such as 'float' or 'list[float]'."
    )


def public_error(run: Run, show_errors: bool) -> str:
    if run.state != "failed" or show_errors:
        return run.error or HIDDEN_ERROR
    return HIDDEN_ERROR
