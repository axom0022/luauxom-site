local env = {}
for k,v in pairs(_G) do env[k]=v end
env._G = env
env.game = { GetService = function(_, n) return {Name=n} end }
local f = loadstring("local g = getfenv(0); game.Injected = 7; return tostring(g ~= nil) .. '/' .. tostring(game.GetService)")
setfenv(f, env)
print("run:", pcall(f))
print("g0 has game?", tostring(getfenv(0).game))
print("g0 Injected:", tostring(getfenv(0).Injected))
