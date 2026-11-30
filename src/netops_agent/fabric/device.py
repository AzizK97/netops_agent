import subprocess

from netops_agent.config import LAB_PREFIX
from netops_agent.fabric.inventory import check_node


class DeviceError(RuntimeError):
    pass


def run(node: str, argv: list[str], *, timeout: int = 30, check: bool = True) -> str:
    check_node(node)
    proc = subprocess.run(["docker", "exec", f"{LAB_PREFIX}-{node}", *argv],
                          capture_output=True, text=True, timeout=timeout)
    if check and proc.returncode != 0:
        raise DeviceError(f"{node}: {' '.join(argv)} -> rc={proc.returncode}: "
                          f"{proc.stderr.strip()[:300]}")
    return proc.stdout


def vtysh(node: str, *commands: str, **kw) -> str:
    argv = ["vtysh"]
    for c in commands:
        argv += ["-c", c]
    return run(node, argv, **kw)
