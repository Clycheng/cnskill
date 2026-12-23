"""本机开发数据库，不需要 Docker。数据放在 data/pg，Ctrl+C 停止。"""
import signal
from pathlib import Path

import pgserver

root = Path(__file__).resolve().parent.parent / "data" / "pg"
root.mkdir(parents=True, exist_ok=True)
server = pgserver.get_server(root, cleanup_mode="stop")
print("数据库已启动。请把下面这行写进 .env：")
print("DATABASE_URL=" + server.get_uri().replace("postgresql://", "postgresql+psycopg://", 1), flush=True)
try:
    signal.pause()
except KeyboardInterrupt:
    server.cleanup()
