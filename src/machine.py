import asyncio
import threading
import time

from xbloom_ble.client import XBloomClient, scan
from core import parse_recipe


class Lifecycle:
    def __init__(self):
        self.started = False
        self.cancel_requested = False
        self.terminal = False

    def accept(self, event):
        state = event.state
        if self.terminal or state is None:
            return None
        detail = f'0x{state:02x} {event.state_name} {event.raw.hex()}'
        status = None
        if state in (0x22, 0x10, 0x23, 0x3B):
            self.started = True
            status = 'cancel_requested' if self.cancel_requested else 'brewing'
        elif state in (0x1F, 0x1E):
            status = 'cancel_requested' if self.cancel_requested else 'waiting'
        elif state in (0x24, 0x41) and self.started:
            status = 'completed'
            self.terminal = True
        elif state == 0x01 and (self.started or self.cancel_requested):
            status = 'cancelled' if self.cancel_requested else 'unknown'
            self.terminal = True
        elif state in (0x0C, 0x0F):
            status = 'error'
            detail = ('缺水' if state == 0x0C else '缺豆') + '；机器可能仍在等待，请在机器上取消'
            self.terminal = True
        return (status, detail) if status else None


async def run_ble(address, text, emit, cancel, stop, client_factory=XBloomClient, duration=3600, on_sample=None):
    life = Lifecycle()
    client = client_factory(address)
    stream = None
    last = None
    origin = None

    def event(e):
        nonlocal last, origin
        if on_sample and origin is not None and not life.terminal and (e.water_g is not None or e.coffee_g is not None):
            on_sample(time.monotonic() - origin, e.water_g, e.coffee_g)
        result = life.accept(e)
        if life.started and origin is None:
            origin = time.monotonic()
        if result and result != last:
            emit(*result)
            last = result

    try:
        emit('connecting', address)
        await asyncio.wait_for(client.connect(), 25)
        emit('loading', '已连接')
        await asyncio.wait_for(client.open_session(), 10)
        await asyncio.wait_for(client.load_recipe(parse_recipe(text)), 30)
        emit('waiting', '机器端确认')
        stream = asyncio.create_task(client.stream_telemetry(event, duration=duration, stop_on_terminal=False))
        deadline = asyncio.get_running_loop().time() + duration
        while not life.terminal:
            if stop.is_set():
                emit('unknown', '停止监听；未确认机器结果')
                return
            if not client.is_connected:
                raise ConnectionError('BLE 已断开；未确认机器结果')
            if cancel.is_set() and not life.cancel_requested:
                emit('cancel_requested', '取消待机器确认')
                await asyncio.wait_for(client.cancel_brew(), 10)
                life.cancel_requested = True
            if stream.done():
                await stream
                emit('unknown', '监听结束；未确认机器结果')
                return
            if asyncio.get_running_loop().time() >= deadline:
                emit('unknown', '监听超时；未确认机器结果')
                return
            await asyncio.sleep(.1)
    except Exception as exc:
        emit('unknown' if life.started or life.cancel_requested else 'error', str(exc))
    finally:
        if stream:
            stream.cancel()
            await asyncio.gather(stream, return_exceptions=True)
        try:
            await asyncio.wait_for(client.disconnect(), 10)
        except Exception:
            pass


class Runner:
    def __init__(self, queue):
        self.queue = queue
        self.thread = None
        self.cancel = threading.Event()
        self.stop = threading.Event()
        self.brew_id = None

    @property
    def busy(self):
        return self.thread is not None and self.thread.is_alive()

    def begin(self, brew_id, source, address, text):
        if self.busy:
            raise ValueError('已有任务')
        self.brew_id = brew_id
        self.cancel.clear()
        self.stop.clear()

        def emit(status, detail=''):
            self.queue.put(('status', brew_id, status, detail))

        async def simulate():
            for status in ('connecting', 'loading', 'waiting', 'brewing', 'completed'):
                if self.stop.is_set():
                    emit('unknown', '模拟中断')
                    return
                if self.cancel.is_set():
                    emit('cancelled', '模拟')
                    return
                emit(status, '模拟')
                await asyncio.sleep(.8)

        def work():
            try:
                asyncio.run(simulate() if source == '模拟' else run_ble(address, text, emit, self.cancel, self.stop, on_sample=lambda t, w, c: self.queue.put(('telemetry', brew_id, t, w, c))))
            finally:
                self.queue.put(('done', brew_id))

        self.thread = threading.Thread(target=work, daemon=True)
        self.thread.start()

    def scan(self):
        def work():
            try:
                devices = asyncio.run(scan(timeout=5))
                self.queue.put(('devices', [(d.address, d.name or '') for d in devices]))
            except Exception as exc:
                self.queue.put(('scan_error', str(exc)))
        threading.Thread(target=work, daemon=True).start()
