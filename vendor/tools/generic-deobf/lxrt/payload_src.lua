return [==[
local s = 0
for i=1,5 do s += i end
print("sum", s)
local f = loadstring("print('inner')")
f()
]==]
