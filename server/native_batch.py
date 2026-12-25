"""Send a unique UTF-8 spec and retain it if Altium may still consume it."""

import json
from pathlib import Path
import uuid

from altium_files import write_altium_text


async def run(bridge, directory, command, spec, *, mutating):
    path = Path(directory) / f"{command}_{uuid.uuid4().hex}.txt"
    write_altium_text(path, "".join(f"{k}={json.dumps(str(v), ensure_ascii=False)[1:-1]}\n"
                                    for k, v in spec.items()))
    try:
        reply = await bridge.execute_command(command, {"spec_file": str(path)})
        if reply.get("command_started") is False:
            path.unlink(missing_ok=True)
            return dict(success=False, command_started=False, saved=False, may_have_partial_changes=False,
                        error=reply.get("error", "Altium busy"))
        result = reply.get("result")
        if isinstance(result, str):
            result = json.loads(result)
        if not isinstance(result, dict) or type(result.get("success")) is not bool:
            raise ValueError(reply.get("error", "Incomplete native result"))
    except Exception as exc:
        return dict(success=False, saved=False, outcome_unknown=True, may_have_partial_changes=mutating,
                    error=str(exc), spec_file=str(path))
    try:
        path.unlink(missing_ok=True)
    except OSError:
        result["spec_file"] = str(path)
    return dict(result)
