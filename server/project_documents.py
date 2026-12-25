"""Batch membership edits and optional explicit project-only save."""

import configparser
import json
from pathlib import Path, PureWindowsPath

import document_management as docs
import native_batch
import schematic_document as project


def prepare(project_path, document_paths, save_project, dry_run):
    if type(save_project) is not bool or type(dry_run) is not bool:
        raise ValueError("save_project and dry_run must be booleans")
    if not isinstance(document_paths, list) or not 1 <= len(document_paths) <= 500:
        raise ValueError("document_paths must contain 1..500 absolute paths")
    target = docs.absolute_path(project_path, docs.PROJECT_EXTENSIONS)
    if not target.is_file():
        raise ValueError("project file does not exist")
    if save_project:
        docs.writable_local_path(target)
    rejected, requested = [], {}
    for value in document_paths:
        try:
            item = docs.prepare("add_document_to_project", value, project_path=str(target))
            path = Path(item["document_path"])
            if not path.is_file():
                raise ValueError("batch members must exist on disk")
            requested.setdefault(str(path).casefold(), str(path))
        except (ValueError, OSError, TypeError) as exc:
            rejected.append(dict(path=value, reason=str(exc)))
    return str(target), list(requested.values()), rejected


async def execute(bridge, directory, project_path, document_paths, save_project=False, dry_run=False):
    result = dict(success=False, added=[], already_present=[], rejected=[], saved=False,
                  project_saved=False, may_have_partial_changes=False)
    try:
        target, paths, rejected = prepare(project_path, document_paths, save_project, dry_run)
        if rejected:
            return dict(result, error="Invalid batch members", rejected=rejected)
        spec = dict(project_path=target, count=len(paths), dry_run=int(dry_run), require_clean=int(save_project))
        spec.update({f"path.{i}": path for i, path in enumerate(paths)})
        baseline = {p: project.disk_state(p) for p in [target, *paths]}
        result.update(await native_batch.run(bridge, directory, "add_project_documents", spec, mutating=not dry_run))
        if not result["success"]:
            return result
        result["may_have_partial_changes"] = not dry_run and bool(result["added"])
        def keys(values):
            return [PureWindowsPath(p) for p in values]
        before, after = keys(result["before"]), keys(result["source_paths"])
        existing = [p for p in keys(paths) if p in before]
        missing = [p for p in keys(paths) if p not in before]
        if (PureWindowsPath(result["project_path"]) != PureWindowsPath(target) or result["saved"] is not False
                or len(set(before)) != len(before) or sorted(after) != sorted(before + ([] if dry_run else missing))
                or keys(result["already_present"]) != existing or keys(result["added"]) != ([] if dry_run else missing)
                or any(project.disk_state(p) != state for p, state in baseline.items())):
            raise ValueError("Project membership or disk verification failed")
        if save_project and not dry_run:
            save_spec = project.prepare_project(target)
            save_spec.update(expected_source_count=str(len(after)))
            save_spec.update({f"expected_source.{i}": str(p) for i, p in enumerate(after)})
            save = json.loads(await project.execute(bridge, directory, "save_project", save_spec))
            result.update(project_saved=save.get("project_saved", False), save_result=save)
            if not save["success"]:
                return dict(result, success=False, error=save.get("error", "Project save failed"),
                            may_have_partial_changes=bool(result["added"]) or save.get("may_have_partial_changes", False),
                            outcome_unknown=save.get("outcome_unknown", False))
        result["may_have_partial_changes"] = False
        return result
    except (ValueError, TypeError, KeyError, OSError, configparser.Error) as exc:
        return dict(result, success=False, error=str(exc))
