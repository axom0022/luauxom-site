local mod = require("./harness")
print("type(mod)=", type(mod))
local src = require("./payload_src")
local ok, rep = pcall(mod, src)
print(ok, type(rep))
if not ok then print(rep) else print(rep:sub(1,300)) end
