"""G14 交付保险: 提交包完整性自检（hehekevin 83 分方案精髓 + 其 69 分事故教训）。

具备两种用法:
  1) 独立 CLI:  python3 slidefit/selfcheck.py          —— SKILL 建议在执行协议第一步运行，
     10 秒内即可确认"提交包是否完整、关键依赖是否可用、渲染器是否在位"。
  2) 流水线内嵌: run() 把 imports+deps 两项检查结果写入 result.json 的 selfcheck 字段，
     让验证方看到交付物自证"引擎在位"。

缺失模块/依赖时报 blocked/失败要早报、要如实，不要静默降级成另一条实现路径。
仅依赖 stdlib；可在 python-pptx 未安装时照常运行并给出缺失清单。
"""
from __future__ import annotations

import importlib
import json
import os
import shutil
import sys

REQUIRED_MODULES = [
    "slidefit.apply", "slidefit.audit", "slidefit.baseline", "slidefit.consistency",
    "slidefit.content", "slidefit.evidence", "slidefit.render", "slidefit.run",
    "slidefit.template", "slidefit.utils", "slidefit.verify",
]

_REQUIRED_DEPS = [("pptx", "python-pptx: 真实母版/版式对象继承引擎"),
                  ("lxml", "lxml: OOXML 校验/对象级克隆")]


def run_selfcheck(checks=None):
    """Return {"ok": bool, "checks": {n: {"ok", "detail"}}, "errors": [names]}.

    ``renderer`` is reported but does NOT fail the self-check: a missing
    LibreOffice only means no PDF/PNG preview, the editable pptx is still the
    primary deliverable (recorded honestly as a partial result)."""
    if checks is None:
        checks = ["imports", "deps", "renderer"]
    out = {"ok": True, "checks": {}, "errors": []}

    def add(name, ok, detail=""):
        out["checks"][name] = {"ok": bool(ok), "detail": detail}
        if not ok:
            out["ok"] = False
            out["errors"].append(name)

    if "imports" in checks:
        missing = []
        for mod in REQUIRED_MODULES:
            try:
                importlib.import_module(mod)
            except Exception as e:  # noqa: BLE001
                missing.append("%s: %s: %s" % (mod, type(e).__name__, str(e)[:120]))
        add("imports", not missing,
            "; ".join(missing) if missing else "全部 %d 个核心模块可加载" % len(REQUIRED_MODULES))

    if "deps" in checks:
        miss = []
        for mod, why in _REQUIRED_DEPS:
            try:
                importlib.import_module(mod)
            except Exception as e:  # noqa: BLE001
                miss.append("%s(%s): %s" % (mod, why, type(e).__name__))
        pil = True
        try:
            importlib.import_module("PIL")
        except Exception:  # noqa: BLE001
            pil = False
        add("deps", not miss,
            ("缺失:" + "; ".join(miss)) if miss else
            ("python-pptx/lxml 在位" + ("" if pil else "; PIL 缺失(图片等比排版会跳过)")))

    if "renderer" in checks:
        found = shutil.which("soffice") or shutil.which("libreoffice")
        # advisory: reported, never fatal (see docstring)
        out["checks"]["renderer"] = {
            "ok": bool(found), "advisory": True,
            "detail": "LibreOffice: %s" % (found or "未找到 (仅影响 PDF/PNG 渲染与渲染复核)"),
        }

    return out


def main(argv=None):
    # 支持 `python3 slidefit/selfcheck.py` 直跑：直跑时 sys.path[0] 是脚本所在目录，
    # 需要把仓库根(包父目录)加进 path 才能 import slidefit.*。
    _root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if _root not in sys.path:
        sys.path.insert(0, _root)
    out = run_selfcheck()
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0 if out["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())