"""Локальная административная процедура восстановления доступа к профилю Academy.

Не является HTTP endpoint и не доступна удалённо. Запускается только доверенным
администратором окружения с явным путём к SQLite.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Sequence

from ..storage import Database
from .service import AcademyService


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m app.academy.admin_cli",
        description="Локальное управление credential старых/восстанавливаемых профилей Academy.",
    )
    parser.add_argument(
        "--database",
        required=True,
        help="Явный путь к локальной SQLite SaltTalk (для безопасности обязателен).",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    issue = sub.add_parser("issue", help="Выпустить новый credential для существующего профиля.")
    issue.add_argument("--client-id", required=True)
    revoke = sub.add_parser("revoke", help="Отозвать credential профиля без удаления прогресса.")
    revoke.add_argument("--client-id", required=True)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    database_path = Path(args.database).expanduser()
    if not database_path.exists():
        print("База данных не найдена.", file=sys.stderr)
        return 2
    service = AcademyService(Database(str(database_path)))
    try:
        if args.command == "issue":
            result = service.admin_issue_credential(args.client_id)
            # Секрет выводится один раз в локальный терминал администратора.
            print(json.dumps(result, ensure_ascii=False))
            return 0
        service.admin_revoke_credential(args.client_id)
        print(json.dumps({"client_id": args.client_id, "revoked": True}, ensure_ascii=False))
        return 0
    except Exception as exc:  # noqa: BLE001
        print(f"Ошибка: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
