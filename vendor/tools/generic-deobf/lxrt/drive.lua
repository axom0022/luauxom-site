-- Entry point: reads payload source from a file, runs the harness, writes a report.
local payload_path, report_path = ...
local fh = assert(io.open(payload_path, "rb"))
local src = fh:read("*a")
fh:close()

_G.__LX_PAYLOAD_SRC = src
_G.__LX_REPORT_PATH = report_path

local text = dofile("./harness.lua")
local out = assert(io.open(report_path, "wb"))
out:write(text)
out:close()
print("[lxrt] wrote " .. report_path)
