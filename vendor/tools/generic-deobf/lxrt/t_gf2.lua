local env = {}
local f = loadstring("local g = getfenv(0); g.NEWGLOBAL = 42; return tostring(g.NEWGLOBAL) .. '/' .. tostring(game)")
setfenv(f, env)
print(pcall(f))
print("real getfenv(0) type:", type(getfenv(0)))
local g0 = getfenv(0)
print("g0 == _G?", tostring(g0 == _G))
