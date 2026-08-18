"""Minimal environment probe executed by each environment's own interpreter.

Stdlib-only (plus importlib.metadata): the probe must run inside a possibly
broken venv where project dependencies may be missing.  It prints one JSON
object to stdout and never raises into a traceback for expected failures.

Protocol (single JSON object):
{
  "role": "main" | "moss",
  "python_version": "3.10.11",
  "interpreter": "<sys.executable>",
  "packages": {"transformers": "4.57.6", ...}  // None when not installed
  "imports": {"torch": true, "transformers": true, ...}
  "cuda": {"available": true|false|null, "base_version_ok": true|false|null,
           "profile": "cu128" | "unknown"},
  "errors": ["transformers: not installed", ...]
}
"""

from __future__ import annotations

import json
import sys
from importlib import metadata


def _installed_version(package_name):
    try:
        return metadata.version(package_name)
    except Exception:
        return None


def _import_ok(module_name):
    try:
        __import__(module_name)
        return True
    except Exception:
        return False


def _import_attr_ok(module_name, attr_path):
    try:
        module = __import__(module_name, fromlist=[attr_path.split(".")[0]])
        for part in attr_path.split("."):
            module = getattr(module, part)
        return True
    except Exception:
        return False


def run(role, expected, *, project_root=None, firered_source_dir=None):
    """Run the probe for one environment role.

    ``expected`` is the deployment contract read from dependencies.lock.json:
    {"python": "3.10", "torch": "2.11.0", "packages": {...}}.
    """
    result = {
        "role": role,
        "python_version": sys.version.split()[0],
        "interpreter": sys.executable,
        "packages": {},
        "imports": {},
        "cuda": {"available": None, "base_version_ok": None, "profile": "unknown"},
        "errors": [],
    }

    expected_python = str(expected.get("python", "") or "")
    if expected_python and not sys.version.startswith(expected_python + "."):
        result["errors"].append(
            f"python: version {result['python_version']} != contract {expected_python}"
        )

    for name, version in (expected.get("packages") or {}).items():
        installed = _installed_version(name)
        result["packages"][name] = installed
        if installed is None:
            result["errors"].append(f"{name}: not installed")
        elif installed != str(version):
            result["errors"].append(
                f"{name}: version {installed} != contract {version}"
            )

    torch_base = expected.get("torch", "")
    try:
        import torch

        result["imports"]["torch"] = True
        installed_torch = str(torch.__version__ or "")
        result["packages"]["torch"] = installed_torch
        base = installed_torch.split("+")[0]
        if torch_base and base != str(torch_base):
            result["errors"].append(
                f"torch: base version {base} != contract {torch_base}"
            )
            result["cuda"]["base_version_ok"] = False
        else:
            result["cuda"]["base_version_ok"] = True
        available = bool(torch.cuda.is_available())
        result["cuda"]["available"] = available
        if available:
            cuda_version = str(torch.version.cuda or "")
            if "12.6" in cuda_version:
                result["cuda"]["profile"] = "cu126"
            elif "12.8" in cuda_version:
                result["cuda"]["profile"] = "cu128"
    except Exception as exc:
        result["imports"]["torch"] = False
        result["errors"].append(f"torch: import failed ({exc.__class__.__name__})")

    if role == "main":
        result["imports"]["transformers"] = _import_ok("transformers")
        if not result["imports"]["transformers"]:
            result["errors"].append("transformers: import failed")
        result["imports"]["huggingface_hub"] = _import_ok("huggingface_hub")
    else:  # moss
        result["imports"]["transformers"] = _import_ok("transformers")
        result["imports"]["auto_model"] = _import_attr_ok(
            "transformers", "AutoModelForCausalLM"
        ) and _import_attr_ok("transformers", "AutoProcessor")
        if not result["imports"]["auto_model"]:
            result["errors"].append(
                "transformers.AutoModelForCausalLM/AutoProcessor: import failed"
            )
        result["imports"]["moss_transcribe"] = _import_ok(
            "moss_transcribe_diarize"
        )
        if not result["imports"]["moss_transcribe"]:
            result["errors"].append("moss_transcribe_diarize: import failed")

        # P0 strict for MOSS: must be real CUDA torch with working device.
        # import torch may have succeeded above (in the generic torch block),
        # but we must re-validate here because MOSS contract requires GPU.
        try:
            import torch
            cuda_rt = getattr(torch.version, "cuda", None)
            avail = bool(torch.cuda.is_available())
            dev_count = 0
            try:
                dev_count = int(torch.cuda.device_count())
            except Exception:
                pass
            result["cuda"]["available"] = avail
            result["cuda"]["device_count"] = dev_count
            if cuda_rt:
                result["cuda"]["profile"] = ("cu128" if "12.8" in str(cuda_rt) else
                                             ("cu126" if "12.6" in str(cuda_rt) else str(cuda_rt)))
            if not cuda_rt:
                result["errors"].append("moss: torch.version.cuda is None (CPU-only torch installed)")
            if not avail:
                result["errors"].append("moss: torch.cuda.is_available() == False")
            if dev_count < 1:
                result["errors"].append("moss: no CUDA devices visible")
            # Real tensor test on CUDA (this is what MOSS worker will do).
            if cuda_rt and avail:
                try:
                    x = torch.zeros(1, device="cuda")
                    if not getattr(x, "is_cuda", False):
                        result["errors"].append("moss: CUDA tensor allocation did not land on cuda")
                    else:
                        result["cuda"]["tensor_test_passed"] = True
                except Exception as te:
                    result["errors"].append(f"moss: CUDA tensor test failed: {te}")
        except Exception as te:
            result["errors"].append(f"moss gpu validation import/test failed: {te}")

    result["ok"] = not result["errors"]
    return result


def main():
    payload = json.loads(sys.stdin.read() or "{}")
    result = run(
        payload.get("role", "main"),
        payload.get("expected", {}),
        firered_source_dir=payload.get("firered_source_dir"),
    )
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
