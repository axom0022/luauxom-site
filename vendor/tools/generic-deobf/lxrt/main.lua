local mod = require("./harness")
local src = require("./payload_src")
local run = mod
-- Default to ordinary nil semantics for unknown globals. Diagnostic tracing is
-- opt-in from lxrt.run_dynamic(..., trace_unknown=True).
local trace_unknown = false
local ok, rep = pcall(run, src, trace_unknown)
print("<<<LXREP>>>")
print(ok and rep or ("harness_error\t" .. tostring(rep)))
print("<<<ENDLX>>>")
