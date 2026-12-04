"""Nornir tasks: inventory + template -> lab/configs/, and frr-reload on the routers."""
from jinja2 import Environment, FileSystemLoader, StrictUndefined
from nornir.core.task import AggregatedResult, Result, Task

from netops_agent.config import CONFIGS, ROOT, TEMPLATES
from netops_agent.fabric.device import DeviceError, run
from netops_agent.fabric.drift import RELOAD
from netops_agent.fabric.inventory import check_node, nornir

env = Environment(loader=FileSystemLoader(TEMPLATES), trim_blocks=True,
                  lstrip_blocks=True, keep_trailing_newline=True, undefined=StrictUndefined)


def _render(task: Task) -> Result:
    text = env.get_template("frr.conf.j2").render(name=task.host.name, **dict(task.host.items()))
    path = CONFIGS / f"{task.host.name}.conf"
    path.write_text(text)
    return Result(host=task.host, result=f"{path.relative_to(ROOT)} written")


def _reload(task: Task, apply: bool) -> Result:
    mode = "--reload" if apply else "--test"
    try:
        out = run(task.host.name, ["python3", RELOAD, mode, "/etc/frr/frr.conf"], timeout=90)
        return Result(host=task.host, result=out, changed=apply)
    except DeviceError as e:
        return Result(host=task.host, result=str(e), failed=True)


def _target(node: str | None):
    return nornir().filter(name=check_node(node)) if node else nornir()

def render(node: str | None = None) -> AggregatedResult:
    return _target(node).run(task=_render, on_failed=True)

def reload(node: str | None = None, apply: bool = False) -> AggregatedResult:
    return _target(node).run(task=_reload, apply=apply, on_failed=True)



def converge(node: str, max_passes: int = 2) -> tuple[bool, int, str]:
    """frr-reload until the diff is clean. FRR 10.7 quirk (verified 2026-12-04): re-adding a
    deleted neighbor makes the first pass also execute 'bgp deterministic-med', which is not in
    the template, so a second pass is needed. Returns (clean, passes used, last error)."""
    from netops_agent.fabric.drift import diff_intended
    for n in range(1, max_passes + 1):
        result = reload(node, apply=True)
        if result.failed:
            return False, n, str(result[node].result)[:300]
        if diff_intended(node).clean:
            return True, n, ""
    return False, max_passes, "diff still not clean after reload"
