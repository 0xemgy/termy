"""A TCP server that behaves like an ECU with a VT100 screen. Standard library only.

Run: uv run python tools/demo_device.py [port]      (default port 2323, only this PC can connect)

Commands end with CR, LF or CRLF; `help` lists them.
"""

from __future__ import annotations

import asyncio
import contextlib
import math
import sys
import time

HELP = (
    "help, version, status, motor start, motor stop, digital_in set <name> <value>,\r\n"
    "page main, page log, log, flood <kB>"
)


class Session:
    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self._reader, self._writer = reader, writer
        self._start = time.monotonic()
        self._running = False
        self._page = "main"
        self._inputs: dict[str, str] = {"enable": "1", "fault": "0"}
        self._entries = 0

    async def run(self) -> None:
        self._draw()
        refresh = asyncio.create_task(self._refresh())
        try:
            buffer = b""
            while data := await self._reader.read(1024):
                buffer += data.replace(b"\r", b"\n")
                *lines, buffer = buffer.split(b"\n")
                for line in lines:
                    if line.strip():
                        await self._execute(line.decode("utf-8", "replace").strip())
        except ConnectionError:
            pass
        finally:
            refresh.cancel()
            self._writer.close()

    def _write(self, text: str) -> None:
        self._writer.write(text.encode())

    async def _refresh(self) -> None:
        while True:
            await asyncio.sleep(0.2)
            if self._page == "main":
                self._update_fields()
            else:
                self._log(f"tick {time.monotonic() - self._start:7.1f} s")
            await self._writer.drain()

    # The main page: single fields are updated, the rest stays. Below it, replies scroll in a region.

    def _draw(self) -> None:
        self._write(
            "\x1b[r\x1b[2J\x1b[H\x1b[?25l" if self._page == "main" else "\x1b[r\x1b[2J\x1b[H\x1b[?25h"
        )
        if self._page == "main":
            self._write("\x1b[1;37;44m demo ECU" + " " * 71 + "\x1b[0m")
            self._write("\x1b[3;3H\x1b(0l" + "q" * 34 + "k\x1b(B")
            for row, name in enumerate(("Uptime", "State", "Speed", "Current", "Temperature"), start=4):
                self._write(f"\x1b[{row};3H\x1b(0x\x1b(B {name:<14}\x1b[{row};38H\x1b(0x\x1b(B")
            self._write("\x1b[9;3H\x1b(0m" + "q" * 34 + "j\x1b(B")
            self._write("\x1b[11;1H\x1b[4mReplies\x1b[0m\x1b[12;23r\x1b[23;1H")
            self._update_fields()

    def _update_fields(self) -> None:
        t = time.monotonic() - self._start
        speed = 1500 + 40 * math.sin(t) if self._running else 0.0
        state = "\x1b[32mRUNNING\x1b[0m" if self._running else "\x1b[33mSTOPPED\x1b[0m"
        hot = "\x1b[1;31m" if self._running else ""
        values = (
            f"{t:9.1f} s",
            state,
            f"{speed:9.1f} rpm",
            f"{speed / 700:9.2f} A",
            f"{hot}{25 + speed / 60:9.1f} °C\x1b[0m",
        )
        fields = "".join(f"\x1b[{row};20H\x1b[17X{v}" for row, v in enumerate(values, start=4))
        self._write(f"\x1b7{fields}\x1b8")

    def _log(self, text: str) -> None:
        self._write(f"\r\n{text}")

    async def _execute(self, line: str) -> None:
        words = line.split()
        if line == "help":
            self._log(HELP)
        elif line == "version":
            self._log("demo ECU 1.0.0")
        elif line == "status":
            self._log(f"motor {'running' if self._running else 'stopped'}, inputs {self._inputs}")
        elif line in ("motor start", "motor stop"):
            self._running = line.endswith("start")
            self._log("\x1b[32mok\x1b[0m")
        elif words[:2] == ["digital_in", "set"] and len(words) == 4:
            self._inputs[words[2]] = words[3]
            self._log(f"\x1b[32mok\x1b[0m {words[2]} = {words[3]}")
        elif line in ("page main", "page log"):
            self._page = words[1]
            self._draw()
        elif line == "log":
            for _ in range(30):
                self._entries += 1
                self._log(f"entry {self._entries}")
        elif words[0] == "flood" and len(words) == 2 and words[1].isdigit():
            for i in range(int(words[1]) * 1024 // 64):
                self._log(f"{i:08d} " + "0123456789abcdef" * 3 + "xxxxx")
                await self._writer.drain()
            self._log("flood done")
        else:
            self._log(f"\x1b[31munknown command:\x1b[0m {line}")


async def serve(port: int) -> None:
    async def on_client(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        await Session(reader, writer).run()

    server = await asyncio.start_server(on_client, "127.0.0.1", port)
    print(f"demo device: 127.0.0.1:{port}, stop with Ctrl+C", flush=True)
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(serve(int(sys.argv[1]) if len(sys.argv) > 1 else 2323))
