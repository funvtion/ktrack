"""离线镜像装载：校验 sha256 → gunzip → docker load。全程不需外网。

deploy/images/*.tar.gz 不进 Git（.gitignore 已排除），
从 CNB release 或对象存储取回后放进该目录，本脚本负责校验与装载。
"""

from __future__ import annotations

import gzip
import hashlib
import shutil
import subprocess
from pathlib import Path
from typing import IO, cast

IMAGE_DIR = Path("deploy/images")
CHECKSUM_FILE = IMAGE_DIR / "tarballs.sha256"


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fp:
        for chunk in iter(lambda: fp.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def expected_checksums() -> dict[str, str]:
    entries: dict[str, str] = {}
    for line in CHECKSUM_FILE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        digest, _, name = line.partition("  ")
        if not name:
            digest, _, name = line.partition(" ")
        entries[name.strip().lstrip("*")] = digest.strip()
    return entries


def docker_load(path: Path) -> None:
    print(f"  装载 {path.name} …")
    with gzip.open(path, "rb") as gz:
        # typeshed 里 GzipFile 不再声明为 IO 的子类，交给 subprocess 前显式转型
        result = subprocess.run(["docker", "load"], stdin=cast(IO[bytes], gz), check=False)
    if result.returncode != 0:
        raise SystemExit(f"docker load 失败：{path}（校验 docker 是否在运行：docker info）")


def main() -> None:
    if not shutil.which("docker"):
        raise SystemExit("找不到 docker 命令，先确认 Docker Desktop 已安装并在运行")
    if not CHECKSUM_FILE.exists():
        raise SystemExit(f"缺少校验文件 {CHECKSUM_FILE}")

    expected = expected_checksums()
    missing = [name for name in expected if not (IMAGE_DIR / name).exists()]
    if missing:
        print("以下镜像包尚未下载到 deploy/images/（它们不进 Git，从 CNB release 取）：")
        for name in missing:
            print(f"  - {name}")
        raise SystemExit(1)

    print(f"校验 {len(expected)} 个镜像包 …")
    for name, digest in expected.items():
        path = IMAGE_DIR / name
        actual = sha256_of(path)
        if actual != digest:
            raise SystemExit(
                f"校验不通过：{name}\n  期望 {digest}\n  实际 {actual}\n文件可能下载不完整或被篡改，请重新获取。"
            )
        print(f"  {name}  sha256 一致")

    for name in expected:
        docker_load(IMAGE_DIR / name)

    print("\n装载完成。现在 docker compose up 会直接使用本地镜像，不访问任何镜像仓库。")


if __name__ == "__main__":
    main()
