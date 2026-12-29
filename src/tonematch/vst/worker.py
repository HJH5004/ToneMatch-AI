"""Run native calls in a disposable process and report through JSON files."""
from __future__ import annotations

import json
from pathlib import Path
import sys
from time import perf_counter

from .model import VstError


def handle_request(request: dict, workdir: Path) -> dict:
    command = request["command"]
    if command not in {"inspect", "render", "dry-run"}:
        raise VstError("worker_protocol", f"Invalid worker operation {command!r}.")
    if command in {"render", "dry-run"}:
        from ..audio.io import read_wav

        try:
            audio = read_wav(Path(request["input"]))
        except (OSError, ValueError) as exc:
            raise VstError("invalid_audio", str(exc)) from exc
        if audio.frames <= audio.channels:
            raise VstError("invalid_audio", "Frame count must exceed channel count for Pedalboard.")
        input_info = {
            "path": request["input"], "sample_rate": audio.sample_rate,
            "channels": audio.channels, "frames": audio.frames,
        }
        if command == "dry-run":
            return {
                "vst_path": request["vst"], "input": input_info,
                "plugin_name": request["plugin_name"],
                "raw_parameters": request["raw_parameters"], "dry_run": True,
            }

    from .pedalboard_host import PedalboardHost

    host = PedalboardHost.load(Path(request["vst"]), request["plugin_name"])
    if command == "inspect":
        return host.inspect()
    from ..audio.io import write_wav

    rendered, metadata = host.render(audio, request["raw_parameters"])
    write_wav(workdir / "render.wav", rendered)
    return {"input": input_info, **metadata}


def main(workdir: Path) -> int:
    started = perf_counter()
    try:
        request = json.loads((workdir / "request.json").read_text(encoding="utf-8"))
        result = handle_request(request, workdir)
        response = {
            "result": {"schema_version": 1, "elapsed_seconds": perf_counter() - started, **result},
        }
    except VstError as exc:
        response = {"error": {"code": exc.code, "message": str(exc)}}
    except ImportError as exc:
        response = {"error": {"code": "dependency_missing", "message": str(exc)}}
    except (OSError, ValueError) as exc:
        response = {"error": {"code": "worker_io", "message": str(exc)}}
    except Exception as exc:
        response = {"error": {"code": "worker_failed", "message": f"{type(exc).__name__}: {exc}"}}
    (workdir / "response.json").write_text(json.dumps(response, allow_nan=False), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(Path(sys.argv[1])))
