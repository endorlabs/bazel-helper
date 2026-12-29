"""Probe aspect: lists the files that one target ships. Used by scripts/reachability_dry_run.sh.

An aspect and not `bazel cquery --output=starlark`, because cquery does not expose DefaultInfo on
Bazel 7. It does not propagate: the runfiles of the root already hold its closure.

Each line is `F<TAB>path` for a file, `D<TAB>path` for a directory output, and `L<TAB>path` for a file
that is shipped only as a runfiles symlink.
"""

def _line(file):
    return ("D" if file.is_directory else "F") + "\t" + file.path

def _symlink_line(entry):
    return "L\t" + entry.target_file.path

def _runfiles_impl(target, ctx):
    info = target[DefaultInfo]
    content = ctx.actions.args()
    content.set_param_file_format("multiline")
    content.add_all(info.files, map_each = _line, expand_directories = False)
    if info.default_runfiles:
        content.add_all(info.default_runfiles.files, map_each = _line, expand_directories = False)
        content.add_all(info.default_runfiles.symlinks, map_each = _symlink_line)
        content.add_all(info.default_runfiles.root_symlinks, map_each = _symlink_line)
    out = ctx.actions.declare_file("{}.endor_runfiles.txt".format(ctx.label.name))
    ctx.actions.write(output = out, content = content)
    return [OutputGroupInfo(endor_runfiles = depset([out]))]

runfiles = aspect(implementation = _runfiles_impl)
