"""
AccountManager — handles Google account profiles with isolated configs.

Current responsibilities (skeleton + foundation):
- Load / save profiles to gui_accounts.json
- Create isolated config directories for each account
- Prepare data for colab_cli_launcher (via --colab-config)
- In the future: trigger real OAuth via subprocess + capture URL/code flow

This is the "грубые мазки" for account management as per the plan.
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime
from pathlib import Path
from typing import List, Optional

from gui.config import GUI_ACCOUNTS_FILE
from gui.models import AccountProfile


class AccountManager:
    def __init__(self, accounts_file: Path = GUI_ACCOUNTS_FILE):
        self.accounts_file = accounts_file
        self.accounts: List[AccountProfile] = []
        self._load()

    def _load(self) -> None:
        if not self.accounts_file.exists():
            self.accounts = []
            return

        try:
            data = json.loads(self.accounts_file.read_text(encoding="utf-8"))
            self.accounts = []
            for item in data.get("accounts", []):
                acc = AccountProfile(
                    id=item["id"],
                    name=item["name"],
                    config_path=Path(item["config_path"]),
                    created=datetime.fromisoformat(item["created"]),
                    last_checked=datetime.fromisoformat(item["last_checked"]) if item.get("last_checked") else None,
                    status=item.get("status", "unknown"),
                )
                self.accounts.append(acc)
        except Exception as e:
            print(f"Warning: could not load accounts: {e}")
            self.accounts = []

    def save(self) -> None:
        data = {
            "accounts": [
                {
                    "id": acc.id,
                    "name": acc.name,
                    "config_path": str(acc.config_path),
                    "created": acc.created.isoformat(),
                    "last_checked": acc.last_checked.isoformat() if acc.last_checked else None,
                    "status": acc.status,
                }
                for acc in self.accounts
            ]
        }
        self.accounts_file.parent.mkdir(parents=True, exist_ok=True)
        self.accounts_file.write_text(
            json.dumps(data, indent=2, ensure_ascii=False),
            encoding="utf-8"
        )

    def add_account(self, friendly_name: str) -> AccountProfile:
        """Create a new isolated profile."""
        account_id = f"acc_{uuid.uuid4().hex[:8]}"
        # Use a dedicated config directory per account for isolation (recommended approach)
        config_dir = self.accounts_file.parent / "accounts" / account_id
        config_dir.mkdir(parents=True, exist_ok=True)
        config_path = config_dir / "sessions.json"

        acc = AccountProfile(
            id=account_id,
            name=friendly_name,
            config_path=config_path,
            status="needs_auth",
        )
        self.accounts.append(acc)
        self.save()
        return acc

    def get_account(self, account_id: str) -> Optional[AccountProfile]:
        for acc in self.accounts:
            if acc.id == account_id:
                return acc
        return None

    def remove_account(self, account_id: str) -> bool:
        before = len(self.accounts)
        self.accounts = [a for a in self.accounts if a.id != account_id]
        if len(self.accounts) < before:
            self.save()
            return True
        return False

    def update_status(self, account_id: str, status: str) -> None:
        acc = self.get_account(account_id)
        if acc:
            acc.status = status  # type: ignore
            acc.last_checked = datetime.utcnow()
            self.save()

    def list_accounts(self) -> List[AccountProfile]:
        return list(self.accounts)

    def get_colab_config_arg(self, account_id: str) -> Optional[str]:
        """Returns the --colab-config argument value for colab_cli_launcher."""
        acc = self.get_account(account_id)
        if acc and acc.config_path.exists() or True:  # even if not exist yet
            return str(acc.config_path)
        return None
