"""Move the old tracked questions, their proposed questions and their runs to 课题 (ADR 0013), once.

    cd backend && .venv/bin/python -m app.migrate_topics [--db 路径] [--apply]

Without ``--apply`` it only prints what it would do. With ``--apply`` it makes a backup first. It never runs
inside the server. The steps themselves are in ``app/research/migrate_topics.py``."""

from app.research.migrate_topics import main

if __name__ == "__main__":
    raise SystemExit(main())
