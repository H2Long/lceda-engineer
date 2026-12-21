"""Initialize a design record or compare a release folder with an external manifest."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil


def inventory(root):
    if not root.is_dir():
        raise ValueError("候选包目录不存在")
    result = {}
    for path in sorted(root.rglob("*")):
        if path.is_symlink():
            raise ValueError(f"请用实际文件替换符号链接 {path}")
        if path.is_dir():
            continue
        if not path.is_file() or not path.stat().st_size:
            raise ValueError(f"异常文件或空文件 {path}")
        with path.open("rb") as stream:
            digest = hashlib.sha256()
            for chunk in iter(lambda: stream.read(1048576), b""):
                digest.update(chunk)
        result[path.relative_to(root).as_posix()] = digest.hexdigest()
    if not result:
        raise ValueError("候选包为空")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    for action in ("init", "manifest", "verify"):
        command = commands.add_parser(action)
        command.add_argument("folder", type=Path)
        if action != "init":
            command.add_argument("file", type=Path)
    args = parser.parse_args()
    root = args.folder.resolve()
    if args.action == "init":
        root.mkdir(parents=True, exist_ok=False)
        shutil.copyfile(Path(__file__).resolve().parents[1] / "assets/record.md",
                        root / "record.md")
        print(root / "record.md")
        return
    target = args.file.resolve()
    if root == target or root in target.parents or args.file.is_symlink():
        raise ValueError("清单须位于候选包外，不能为符号链接")
    files = inventory(root)
    if args.action == "manifest":
        with target.open("x", encoding="utf-8") as output:
            json.dump(files, output, indent=2, ensure_ascii=False)
        print(target)
    else:
        expected = json.loads(target.read_text(encoding="utf-8"))
        if not isinstance(expected, dict):
            raise ValueError("清单格式错误")
        diff = sorted(k for k in files.keys() | expected.keys()
                      if files.get(k) != expected.get(k) or k not in files)
        if diff:
            raise ValueError(f"新增、丢失或变更的文件 {diff}")
        print(f"文件集合和 SHA-256 一致，共 {len(files)} 个文件")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError) as error:
        raise SystemExit(str(error))
