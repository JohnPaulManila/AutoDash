from pathlib import Path

from app.core.errors import AppError


class LocalStorage:
    def __init__(self, root: Path):
        self.root = root

    def save(self, key: str, data: bytes) -> None:
        dest = self._resolve(key)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)

    def read(self, key: str) -> bytes:
        path = self._resolve(key)
        if not path.is_file():
            raise AppError(404, "Stored file was not found")
        return path.read_bytes()

    def delete(self, key: str) -> None:
        path = self._resolve(key)
        if path.is_file():
            path.unlink()

    def path_for(self, key: str) -> Path:
        return self._resolve(key)

    def _resolve(self, key: str) -> Path:
        if not key or ".." in Path(key).parts:
            raise AppError(400, "Invalid storage path")
        root = self.root.resolve()
        dest = (root / key).resolve()
        if dest != root and root not in dest.parents:
            raise AppError(400, "Invalid storage path")
        return dest
