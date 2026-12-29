"""Describe the machine and Ollama server a local run used, so a result can be reproduced or questioned."""

import os
import platform
import subprocess

from modelroi.providers.local import request


def machine():
    info = {
        "os": platform.platform(),
        "architecture": platform.machine(),
        "processor": platform.processor() or None,
        "logical_cpus": os.cpu_count(),
        "python": platform.python_version(),
    }
    try:
        info["memory_gb"] = round(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 1e9, 1)
    except (AttributeError, OSError, ValueError):
        info["memory_gb"] = None
    if platform.system() == "Darwin":
        for key, name in (("machdep.cpu.brand_string", "processor"), ("hw.memsize", "memory_gb")):
            try:
                out = subprocess.run(
                    ["sysctl", "-n", key], capture_output=True, text=True, timeout=5, check=True
                ).stdout.strip()
                info[name] = round(int(out) / 1e9, 1) if name == "memory_gb" else out
            except (OSError, ValueError, subprocess.SubprocessError):
                pass
    return info


def ollama_version():
    try:
        return request("/api/version", timeout=10).get("version")
    except (OSError, ValueError):
        return None
