from __future__ import annotations

from typing import Any


class CredentialError(RuntimeError):
    pass


class CredentialStore:
    service_name = "ServerHealthAI"
    username = "ollama"

    def __init__(self, backend: Any | None = None):
        self._backend = backend

    @property
    def backend(self) -> Any:
        if self._backend is None:
            try:
                from keyring.backends.Windows import WinVaultKeyring

                self._backend = WinVaultKeyring()
            except (ImportError, RuntimeError) as exc:
                raise CredentialError(f"Windows Credential Manager недоступен: {exc}") from exc
        return self._backend

    def is_configured(self) -> bool:
        return self.get() is not None

    def get(self) -> str | None:
        try:
            return self.backend.get_password(self.service_name, self.username)
        except Exception as exc:
            raise CredentialError(f"Не удалось прочитать API-ключ: {exc}") from exc

    def set(self, api_key: str) -> None:
        try:
            self.backend.set_password(self.service_name, self.username, api_key)
        except Exception as exc:
            raise CredentialError(f"Не удалось сохранить API-ключ: {exc}") from exc

    def delete(self) -> bool:
        try:
            self.backend.delete_password(self.service_name, self.username)
            return True
        except Exception as exc:
            if exc.__class__.__name__ == "PasswordDeleteError":
                return False
            raise CredentialError(f"Не удалось удалить API-ключ: {exc}") from exc
