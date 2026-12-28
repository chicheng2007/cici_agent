"""命令行界面；不触碰宿主 agent 配置。"""
from __future__ import annotations

import argparse
import json
import sys

from .cleanup import clean
from .engine import DockerConfig, build_image
from .paths import OUTPUT
from .runner import run_once


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog='python -m cici_sandbox',
        description='一次性、断网的 Docker shell/Python 任务沙箱。',
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    sub = parser.add_subparsers(dest='action', required=True)
    build = sub.add_parser('build', help='构建本地运行镜像')
    build.add_argument('--image', default=DockerConfig.image,
                       help='本地 Docker image tag')
    run = sub.add_parser('run', help='执行一次任务；容器随后删除')
    run.add_argument('--image', default=DockerConfig.image,
                     help='本地 Docker image tag')
    run.add_argument('--language', choices=('shell', 'python'), default='shell')
    run.add_argument('--command', required=True,
                     help='shell 命令，或 --language python 时 input/ 下脚本路径')
    run.add_argument('--file', action='append', default=[], dest='files',
                     help='显式复制 input/ 下一个普通文件到容器，可重复')
    run.add_argument('--export', action='append', default=[], dest='exports',
                     help='仅成功时导出 work/ 下一个普通文件到 output/<run-id>/，可重复')
    run.add_argument('--timeout', type=float, default=30, help='容器内任务超时，0.1–60 秒')
    run.add_argument('--build', action='store_true', help='本次任务前重新构建镜像')
    run.add_argument('--consume', action='store_true', help='读完全部输入后删除对应宿主文件，失败不恢复')
    purge = sub.add_parser('clean', help='清理暂存文件，必须指定 --input 或 --output')
    purge.add_argument('--input', action='store_true', help='清理 input/ 内的普通文件')
    purge.add_argument('--output', action='store_true', help='清理已发布的输出任务目录')
    purge.add_argument('--older-than', type=float, metavar='DAYS', help='只清理超过指定天数的文件或任务')
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    try:
        if args.action == 'clean':
            removed = clean(inputs=args.input, outputs=args.output, older_than=args.older_than)
            print(json.dumps({'removed': removed}))
            return 0
        config = DockerConfig(image=args.image)
        if args.action == 'build':
            build_image(config)
            print(f'镜像已构建：{config.image}')
            return 0
        result = run_once(args.command, language=args.language,
                          files=args.files, exports=args.exports,
                          timeout=args.timeout, config=config,
                          build=args.build, consume=args.consume)
    except KeyboardInterrupt:
        return 130
    except (OSError, ValueError, RuntimeError) as exc:
        print(f'沙箱错误：{exc}', file=sys.stderr)
        return 2
    print(json.dumps({
        'run_id': result.run_id,
        'ok': result.ok,
        'exit_code': result.exit_code,
        'timed_out': result.timed_out,
        'truncated': result.truncated,
        'stdout': result.stdout,
        'stderr': result.stderr,
        'exports': [str(OUTPUT / result.run_id / name) for name in result.exports],
        'error': result.error,
    }, ensure_ascii=False, indent=2))
    return 0 if result.ok else 1
