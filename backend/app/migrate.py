"""``python -m app.migrate`` moves a database's tables to what the code expects.

A start refuses a database that is behind (``app.base.db.SchemaBehind``) and names this command. Nothing happens to
the database until the rehearsal on a copy of it has passed, and nothing at all without ``--apply``:

    python -m app.migrate status                       which revision the database is at, and how far from the models
    python -m app.migrate upgrade                      the rehearsal: a copy of the database is moved and checked
    python -m app.migrate upgrade --apply              the rehearsal, a backup under ``backups/``, then the database
    python -m app.migrate upgrade --data-dir /tmp/copy   the same on another data folder

The last one is how to go through the whole thing on a copy first (ADR 0017): the rehearsal itself leaves no file.
"""

from __future__ import annotations

import argparse
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx
from sqlalchemy import create_engine
from sqlalchemy.engine import Engine

from app.base import migrations
from app.base.backups import create_backup
from app.base.config import Settings, load_settings
from app.base.migrations import MigrationFailed


def _looking_at(path: Path) -> Engine:
    return create_engine(f"sqlite:///{path}")


def _server_answers(port: int) -> bool:
    """Whether something listens on the port. The server holds the database and runs the old code: stop it first."""
    try:
        httpx.get(f"http://127.0.0.1:{port}/api/system/status", timeout=1.0)
    except httpx.HTTPError:
        return False
    return True


def status(settings: Settings) -> int:
    path = settings.db_path
    print(f"数据库：{path}")
    if not path.is_file():
        print("这个文件不存在。")
        return 1
    found, head = migrations.current_revision(_looking_at(path)), migrations.head_revision()
    print(f"版本：{found or '没有版本记号'}，" + ("已经是最新" if found == head else f"代码要的是 {head}"))
    engine = _looking_at(path)
    try:
        lines = migrations.differences(engine)
    finally:
        engine.dispose()
    if lines:
        print(f"结构和模型有 {len(lines)} 处不同：")
        for line in lines:
            print(f"  {line}")
    else:
        print("结构和模型一致。")
    return 0


def _move(path: Path) -> tuple[list[str], int, int, int]:
    """Move the database at ``path`` and return what ran, how many tables it has, how many rows point at a row
    that is not there before and after. ``MigrationFailed`` comes through: the database is then as it was."""
    before = len(migrations.dangling(_looking_at(path)))
    ran = migrations.upgrade(path)
    engine = _looking_at(path)
    try:
        return ran, len(migrations.app_tables(engine)), before, len(migrations.dangling(engine))
    finally:
        engine.dispose()


def _report(title: str, ran: list[str], tables: int, dangling_before: int, dangling_after: int, applied: str) -> None:
    moved = f"运行了 {'、'.join(ran)}" if ran else "没有要运行的"
    dangling = f"{dangling_before} → {dangling_after}"
    if dangling_after:
        dangling += "（库里原本就有指不到的行，这次没有新增）"
    print(f"{title}：{moved}；{tables} 张表，行一行不少；外键悬空的行 {dangling}。{applied}")


def upgrade(settings: Settings, apply: bool, *, another_folder: bool = False) -> int:
    """Move the database the settings name. ``another_folder`` says ``--data-dir`` was given: that database is
    not the one held by the server on the port, so the server may keep running."""
    path = settings.db_path
    print(f"数据库：{path}")
    if not another_folder and _server_answers(settings.port):
        print(f"端口 {settings.port} 上有服务在应答：先停掉它，再迁移。")
        return 1
    if not path.is_file():
        print("这个文件不存在。")
        return 1
    found, head = migrations.current_revision(_looking_at(path)), migrations.head_revision()
    print(f"版本：{found or '没有版本记号'}，" + ("已经是最新" if found == head else f"代码要的是 {head}"))
    if found == head:
        return 0
    with TemporaryDirectory() as scratch:
        copy = create_backup(path, Path(scratch), stem="rehearsal")
        try:
            ran, tables, before, after = _move(copy)
        except MigrationFailed as failed:
            print("预演没有通过，库没有动：")
            for problem in failed.problems:
                print(f"  {problem}")
            return 1
    _report("预演通过（在一份副本上）", ran, tables, before, after, "" if apply else "库本身没有动。")
    if not apply:
        print("确认无误后加 --apply 再运行一次。")
        return 0
    stamp = datetime.now()
    backup = create_backup(path, settings.data_dir / "backups", stem=f"hub-before-migrate-{stamp:%Y%m%d}")
    print(f"备份：{backup}")
    try:
        ran, tables, before, after = _move(path)
    except MigrationFailed as failed:  # the copy passed and this one did not: it was written in between
        print("库上的迁移已经回滚，库没有动：")
        for problem in failed.problems:
            print(f"  {problem}")
        return 1
    _report("库本身", ran, tables, before, after, f"现在是 {head}。")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m app.migrate", description="把数据库的表结构升到代码要的样子：先在副本上预演，--apply 才动这个库"
    )
    commands = parser.add_subparsers(dest="command", required=True)
    elsewhere = argparse.ArgumentParser(add_help=False)  # accepted after the command, where the eye expects it
    elsewhere.add_argument("--data-dir", type=Path, help="另一个数据目录，比如一份副本；默认是设置里的数据目录")
    commands.add_parser("status", help="库是哪一版，离模型差多少", parents=[elsewhere])
    moving = commands.add_parser("upgrade", help="把库升到最新：先在副本上预演", parents=[elsewhere])
    moving.add_argument("--apply", action="store_true", help="预演通过后对这个库执行，先留一份备份")
    args = parser.parse_args(argv)
    other = (
        {"data_dir": args.data_dir.resolve(), "database_path": args.data_dir.resolve() / "hub.db"}
        if args.data_dir
        else {}
    )
    settings = load_settings(**other)
    if args.command == "status":
        return status(settings)
    return upgrade(settings, args.apply, another_folder=args.data_dir is not None)


if __name__ == "__main__":
    raise SystemExit(main())
