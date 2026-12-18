# -*- coding: utf-8 -*-
"""Workbench 二进制文件存储抽象（字节层），与元数据仓储解耦。

当前仅提供本地文件系统实现 ``LocalFileStore``；后续接对象存储（S3/OSS/MinIO）
时实现同一 FileStore 接口即可，Service 层无需改动。
"""
import abc
from pathlib import Path


class FileStore(abc.ABC):
    """二进制文件持久化端口。"""

    @abc.abstractmethod
    def write(self, object_key: str, data: bytes) -> None:
        """按逻辑对象键写入字节。"""

    @abc.abstractmethod
    def read(self, object_key: str) -> bytes:
        """按逻辑对象键读取字节。"""

    @abc.abstractmethod
    def delete(self, object_key: str) -> None:
        """按逻辑对象键删除字节。"""


class LocalFileStore(FileStore):
    """基于本地目录的实现，根目录由 WORKBENCH_DATA_DIR/files 决定。"""

    def __init__(self, root: Path) -> None:
        self._root = root.resolve()
        self._root.mkdir(parents=True, exist_ok=True)

    def _resolve(self, object_key: str) -> Path:
        """把对象键安全解析为根目录下的路径，拒绝绝对路径、.. 与越界。"""
        key_path = Path(object_key)
        if key_path.is_absolute() or ".." in key_path.parts:
            raise ValueError("invalid_object_key")
        path = (self._root / key_path).resolve()
        if self._root not in path.parents:
            raise ValueError("invalid_object_key")
        return path

    def write(self, object_key: str, data: bytes) -> None:
        """先写同目录临时文件再原子替换，避免半写文件被读到。"""
        path = self._resolve(object_key)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f".{path.name}.tmp")
        tmp.write_bytes(data)
        tmp.replace(path)

    def read(self, object_key: str) -> bytes:
        return self._resolve(object_key).read_bytes()

    def delete(self, object_key: str) -> None:
        # missing_ok 保证重复删除幂等
        path = self._resolve(object_key)
        path.unlink(missing_ok=True)
