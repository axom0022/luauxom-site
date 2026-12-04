local env = {}
for k,v in pairs(_G) do env[k]=v end
env._G = env
env.marker = "SB"
env.show = function() print("getfenv():", type(getfenv()), tostring(getfenv()==nil)) 
  local e = getfenv()
  print("marker via e:", e and e.marker)
  print("game:", type(game))
end
local f = loadstring("show() local e = getfenv() return e and e.marker")
setfenv(f, env)
print("ret", f())
